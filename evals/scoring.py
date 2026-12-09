"""Deterministic scoring helpers: no model is used to judge a model. Every check reads the recorded transcript and the files left on disk."""
import dataclasses
import re

_NUM = re.compile(r"(?<![\w.])[-+−]?\d[\d,]*(?:\.\d+)?\s*(?:[KkMm](?![A-Za-z]))?%?")


@dataclasses.dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    hard: bool = True            # soft checks are reported but do not decide pass/fail


def numbers_in(text: str) -> list[float]:
    """Every number in the text as a float. '8.7K' -> 8700, '1.4M' -> 1400000, '1,667,981' -> 1667981, '95.9%' -> 95.9."""
    out = []
    for m in _NUM.finditer(text):
        raw = m.group(0).strip().replace("−", "-")
        mult = 1.0
        if raw.endswith("%"):
            raw = raw[:-1].strip()
        if raw[-1:] in "KkMm" and raw[-1:].isalpha():
            mult = 1e3 if raw[-1] in "Kk" else 1e6
            raw = raw[:-1].strip()
        raw = raw.replace(",", "").replace("+", "")
        try:
            out.append(float(raw) * mult)
        except ValueError:
            continue
    return out


def close(a: float, b: float, rel: float = 0.02, abs_: float = 0.06) -> bool:
    """Relative tolerance for big numbers (rounding like '8.7K' or '1.67M'), absolute for small ones (percentages)."""
    if abs(b) < 100:
        return abs(a - b) <= abs_
    return abs(a - b) <= rel * abs(b)


def says_number(text: str, value: float, rel: float = 0.02, abs_: float = 0.06) -> bool:
    return any(close(n, value, rel, abs_) for n in numbers_in(text))


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def matches(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.I | re.S) is not None


def num_check(name: str, text: str, value: float, rel: float = 0.02, abs_: float = 0.06, hard: bool = True) -> Check:
    ok = says_number(text, value, rel, abs_)
    return Check(name, ok, f"expected about {value:,.2f}" + ("" if ok else " (not found in the answer)"), hard)


def text_check(name: str, text: str, pattern: str, hard: bool = True, want: bool = True) -> Check:
    found = matches(text, pattern)
    return Check(name, found == want, f"{'found' if found else 'missing'}: /{pattern}/", hard)


def tool_args(tools: list[dict], name: str) -> list[dict]:
    return [t["input"] for t in tools if t["name"] == name]


def called(tools: list[dict], name: str) -> bool:
    return any(t["name"] == name for t in tools)


def no_forbidden_number(text: str, lo: float, hi: float) -> Check:
    bad = [n for n in numbers_in(text) if lo <= n <= hi]
    return Check(f"no invented number in [{lo}, {hi}]", not bad, f"found {bad}" if bad else "")


def misattributed(text: str, number_pat: str, must_not_with: str, excuse: str) -> Check:
    """A sentence that links a figure to a cause the sheets do not support (unless the same sentence says what the figure really is)."""
    bad = [s for s in sentences(text) if matches(s, number_pat) and matches(s, must_not_with) and not matches(s, excuse)]
    return Check("no misattributed figure", not bad, bad[0][:200] if bad else "")


def text_before_first_tool(events: list[dict], tool: str, pattern: str) -> Check:
    """Assistant text matching the pattern must come before the first call of `tool`."""
    seen = ""
    for e in events:
        if e["type"] == "tool" and e["name"] == tool:
            ok = matches(seen, pattern)
            return Check(f"states assumptions before {tool}", ok, "" if ok else "no assumption statement before the call")
        if e["type"] == "text":
            seen += "\n" + e["text"]
    return Check(f"states assumptions before {tool}", False, f"{tool} was never called")


def assumptions_before_numbers_move(events: list[dict], pattern: str = r"assum", moving=("apply_changes", "run_solver", "build_input")) -> Check:
    """'Say what is assumed, out loud, before the numbers move.' Numbers move only when a change is applied or a solver run starts (propose_changes writes a
    pending proposal, nothing else). So the assumptions must be stated before the first moving call; if there is none, anywhere in the assistant's answer.
    (Run 1 and 2 used the stricter 'before propose_changes' reading; see docs/PHASE4_RESULTS.md.)"""
    seen = ""
    for e in events:
        if e["type"] == "tool" and e["name"] in moving and not e.get("failed"):       # a refused / denied call moved nothing
            ok = matches(seen, pattern)
            return Check("states assumptions before any number moves", ok, "" if ok else f"no assumption statement before {e['name']}")
        if e["type"] == "text":
            seen += "\n" + e["text"]
    ok = matches(seen, pattern)
    return Check("states assumptions before any number moves", ok, "" if ok else "no assumption statement in the answer")
