"""Session identity, run registry, path safety and the human-approval gate. No SDK import here, so it is testable without a model.

The model never supplies WHO is asking or approving: the harness injects the session user. A gated tool runs only if a one-shot approval
token (set by the gate after a human said yes) exists for exactly those arguments."""
import dataclasses
import json
import pathlib
import re
import time
import uuid
from collections.abc import Callable

from .. import audit, config

from .contract import GATED, LIMITS, READ_ONLY  # noqa: F401 - the one list of tools lives in contract.json; re-exported for the gateway and the tests


class GateError(Exception):
    pass


def _roots():
    return [config.ROOT / "fixtures" / "inputs", config.ROOT / "fixtures" / "reference", config.RUNS_DIR]


def safe_path(p, must_exist=True) -> pathlib.Path:
    """Only files inside the project's inputs/reference/runs folders, and only .xlsx/.xlsb."""
    path = pathlib.Path(str(p))
    if not path.is_absolute():
        path = config.ROOT / path
    path = path.resolve()
    if not any(path == r.resolve() or r.resolve() in path.parents for r in _roots()):
        raise GateError(f"path outside the allowed folders (fixtures/inputs, fixtures/reference, runs): {p}")
    if path.suffix.lower() not in (".xlsx", ".xlsb"):
        raise GateError("only .xlsx / .xlsb files")
    if must_exist and not path.exists():
        raise GateError(f"file not found: {p}")
    return path


def yellow_tag(d: dict) -> str:
    """How a changed cell relates to the planner's yellow cells (the workbook's own 'planner-editable' marking)."""
    y = d.get("yellow")
    return "YELLOW" if y else ("NOT YELLOW" if y is False else "yellow not marked in this workbook")


def registry() -> dict:
    """name -> {mode: {'path': output workbook} or {'summary': preview summary}} for reference runs and runs made in this project."""
    reg = {"nov_reference": {"unconstrained": {"path": str(config.ROOT / "fixtures/reference/MOZ_RSA_WPP_Nov26_v22_OT_Unconstrained.xlsx"), "kind": "full"},
                             "constrained": {"path": str(config.ROOT / "fixtures/reference/MOZ_RSA_WPP_Nov26_v22_OT_Constrained.xlsx"), "kind": "full"}}}
    if config.OUTPUTS_DIR.exists():
        for d in sorted(config.OUTPUTS_DIR.iterdir()):
            for fn, kind in (("manifest_preview.json", "preview"), ("manifest.json", "full")):
                f = d / fn
                if f.exists():
                    m = json.loads(f.read_text(encoding="utf-8"))
                    for mode, s in m["summaries"].items():
                        e = {"kind": kind, "input": m["input"], "seconds": m["seconds"]}
                        if kind == "full":
                            e["path"] = m["outputs"][mode]
                        else:
                            e["summary"] = s
                        reg.setdefault(d.name + ("" if kind == "full" else "[preview]"), {})[mode] = e
    return reg


def resolve_run(ref: str):
    """'name/mode' -> output workbook path (full) or summary dict (preview)."""
    name, _, mode = ref.rpartition("/")
    reg = registry()
    if name not in reg or mode not in reg[name]:
        raise GateError(f"unknown run {ref!r}; known: {[f'{n}/{m}' for n, v in reg.items() for m in v]}")
    e = reg[name][mode]
    return e["path"] if e["kind"] == "full" else e["summary"]


@dataclasses.dataclass
class Session:
    user: str
    current_input: str
    approval_mode: str = "human"                      # human (terminal) | auto_demo (demo harness; logged as such) | web (another person decides in the app)
    ask_human: Callable | None = None                 # human/auto_demo: (text) -> bool;  web: (text, tool, args) -> (ok, approver, reason)
    enqueue_run: Callable | None = None               # web: full runs go to the worker queue instead of blocking the chat
    tokens: dict = dataclasses.field(default_factory=dict)
    log: list = dataclasses.field(default_factory=list)
    on_notice: Callable | None = None                 # (text) -> None: the app posts a notice into the chat (terminal print, web event, eval record)
    on_ui: Callable | None = None                     # (event dict) -> None: ask the web app to navigate or show an artifact (the terminal has none)
    page: dict | None = None                          # validated page context of the web app (screen + params), set by the API for each message
    _assumptions_said: bool = False                   # has the assistant told the user its assumptions in chat since the last apply?
    _material_used: bool = False                      # did a tool result in this turn carry material data (a material sheet, material bottlenecks)?
    run_id: str = dataclasses.field(default_factory=lambda: uuid.uuid4().hex[:12])      # one id per assistant turn, on every trace line of that turn
    _calls: dict = dataclasses.field(default_factory=dict)                               # identical tool calls in this turn, for loop detection
    _banner_said: bool = False                        # did the assistant's own text in this turn contain the full mandatory banner?

    # ---- "say what is assumed, out loud, before any number moves" ----
    def note_text(self, text: str) -> None:
        """Every assistant text block goes through here (terminal, web and eval loops). A real statement of assumptions is at least 60 characters and says 'assum'."""
        if len(text.strip()) >= 60 and re.search(r"assum", text, re.I):
            self._assumptions_said = True
        if config.MATERIAL_BANNER in text:
            self._banner_said = True

    def begin_run(self) -> str:
        """A new assistant turn: a new run id and a clean repeat counter."""
        self.run_id = uuid.uuid4().hex[:12]
        self._calls = {}
        return self.run_id

    def repeated(self, tool: str, args: dict) -> bool:
        """True when the same tool has now been called with the same arguments more than the contract allows in one turn."""
        k = self.key(tool, args)
        self._calls[k] = self._calls.get(k, 0) + 1
        return self._calls[k] > LIMITS["repeat_call_limit"]

    def note_material(self) -> None:
        """A tool result in this turn carried material data, so the answer must carry the mandatory banner."""
        self._material_used = True

    def finish_turn(self) -> str | None:
        """Called when the assistant has finished a turn. Returns the exact banner for the app to post when material data was used and the model did not
        write the full banner itself (models drop or cut it); None otherwise. The banner is enforced by code, not left to the model."""
        need = self._material_used and not self._banner_said
        self._material_used = self._banner_said = False
        return config.MATERIAL_BANNER if need else None

    def announce_assumptions(self, cs: dict) -> None:
        """The APP puts the recorded assumptions and the diff into the chat the moment a proposal is accepted, word for word from the change set (no model text, no arithmetic).
        Models often skip narrating this themselves; the person must be able to read it before anything is applied."""
        if not cs.get("assumptions"):
            return
        lines = [f"Assumptions recorded with change set {cs['id']} (requested by {cs['requested_by']}; the approver sees them and they go into Run_Control as unconfirmed):"]
        lines += [f"- {a}" for a in cs["assumptions"]]
        lines.append("Proposed cell changes (nothing is applied yet):")
        lines += [f"- {d['sheet']}!{d['cell']} {d['column']} {d['key']}: {d['old']!r} -> {d['new']!r} [{d['source']}] {yellow_tag(d)}" for d in cs["diff"]]
        if cs.get("non_yellow"):
            lines.append(f"Note: {cs['non_yellow']} of these cells are outside the planner's yellow cells; the approver has to acknowledge that.")
        text = "\n".join(lines)
        self._assumptions_said = True
        if self.on_notice:
            self.on_notice(text)

    def assumptions_told(self) -> bool:
        return self._assumptions_said

    def consume_assumptions_told(self) -> None:
        self._assumptions_said = False

    def role(self):
        return config.role_of(self.user)

    # ---- approval gate ----
    def describe(self, tool: str, args: dict) -> str:
        if tool == "apply_changes":
            p = config.changeset_path(args.get("change_set_id"))
            if p is None or not p.exists():
                raise GateError("unknown change set")
            cs = json.loads(p.read_text(encoding="utf-8"))
            lines = [f"APPLY change set {cs['id']} to {pathlib.Path(cs['input_path']).name} (requested by {cs['requested_by']}; reason: {cs['reason']})",
                     "A NEW versioned copy of the input is written; the original is not touched."]
            lines += ["Assumptions stated by the requester:"] + [f"  - {a}" for a in cs.get("assumptions", [])] if cs.get("assumptions") else ["Assumptions: NONE STATED"]
            if cs.get("non_yellow"):
                lines.append(f"WARNING: {cs['non_yellow']} of {len(cs['diff'])} cell(s) are OUTSIDE THE PLANNER'S YELLOW CELLS (marked NOT YELLOW below). Approving means you accept that.")
            for d in cs["diff"]:
                lines.append(f"  {d['sheet']}!{d['cell']}  {d['column']} {d['key']}:  {d['old']!r} -> {d['new']!r}   [{d['source']}]  {yellow_tag(d)}  {d['reason']}")
            return "\n".join(lines)
        if tool == "run_solver":
            kind = "PREVIEW (about 15 s, no workbook)" if args.get("preview") else "FULL run (about 6 to 7 min for both modes)"
            return f"RUN solver: {kind}\n  input: {args.get('input_path')}\n  name: {args.get('name')}   mode: {args.get('mode', 'both')}"
        if tool == "build_input":
            return f"BUILD input from PSI {args.get('psi_path')} + previous {args.get('previous_input')} -> {args.get('out_path')}"
        return f"{tool} {args}"

    def key(self, tool, args):
        return tool + ":" + json.dumps(args, sort_keys=True, default=str)

    def _web_approval(self, tool: str, args: dict) -> tuple[bool, str]:
        """The person talking to the assistant only REQUESTS. A different person with the approver role decides in the app."""
        if not config.can(self.user, "propose_changes"):
            audit.log("refuse", self.user, tool=tool, why="role (requester)", via="agent")
            return False, f"{self.user!r} has role {self.role()}, which may not request {tool}."
        text = self.describe(tool, args)
        if self.ask_human is None:
            return False, "No approver channel is connected, so nothing was approved."
        ok, approver, reason = self.ask_human(text, tool, args)
        audit.log("approval", approver or self.user, tool=tool, args=args, decision="approved" if ok else "declined", approval_mode="web", requested_by=self.user)
        if ok:
            self.tokens[self.key(tool, args)] = (time.time(), approver)
        return ok, "" if ok else (reason or "The approver declined. Do not retry; ask what they want changed.")

    def request_approval(self, tool: str, args: dict) -> tuple[bool, str]:
        if self.approval_mode == "web":
            return self._web_approval(tool, args)
        if not config.can(self.user, {"apply_changes": "apply_changes", "run_solver": "run_solver", "build_input": "build_input"}[tool]):
            audit.log("refuse", self.user, tool=tool, why="role", via="agent")
            return False, f"{self.user!r} has role {self.role()}, which may not approve {tool}."
        text = self.describe(tool, args)
        if self.approval_mode == "auto_demo":
            print(f"\n--- APPROVAL REQUESTED ---\n{text}\n--- AUTO-APPROVED by the demo harness (not a human decision), session user {self.user} ---", flush=True)
            ok = True
        else:
            print(f"\n--- APPROVAL REQUESTED ---\n{text}", flush=True)
            ok = bool(self.ask_human(text)) if self.ask_human else False
        audit.log("approval", self.user, tool=tool, args=args, decision="approved" if ok else "declined", approval_mode=self.approval_mode)
        if ok:
            self.tokens[self.key(tool, args)] = (time.time(), self.user)
        return ok, "" if ok else "The human declined. Do not retry; ask what they want changed."

    def consume_token(self, tool, args) -> str:
        """One-shot. Returns the name of the person who approved (the session user in terminal/demo mode)."""
        k = self.key(tool, args)
        if k not in self.tokens:
            raise GateError(f"no human approval recorded for this exact {tool} call; refused")
        _, approver = self.tokens.pop(k)
        return approver
