"""run_solver: runs the vendored, hash-pinned solver in a fresh subprocess. Needs an approver (a run is a step the human must approve).

full run   : python -I moz_rsa_solver_lines.py <input> <out>.xlsx --mode=<mode>   (the official command; writes the workbooks)
preview run: solver_runner.py -- same LP, no workbook, about 15 s, no cause buckets. For what-if screening; confirm with a full run.
Refuses to run when the input has validation ERRORs or when the solver file's hash differs from solver/SHA256SUMS.
"""
import datetime
import json
import pathlib
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

from .. import audit, config, summary
from .validate_input import validate_input


class RunRefused(Exception):
    pass


def stage_for(line: str, mode: str) -> str | None:
    """Plain-language stage from a line the solver itself prints (the only progress it reports). None for lines that mark no stage."""
    both = mode == "both"
    if line.startswith("[ELIGIBILITY]"):
        return "Input read and checked. Solving the " + ("Unconstrained" if mode in ("both", "unconstrained") else "Constrained") + " plan"
    if line.startswith("[UNCONSTRAINED] components"):
        return "Unconstrained plan solved. Writing its workbook" + (", then solving the Constrained plan" if both else "")
    if line.startswith("[CONSTRAINED] components") or line.startswith("[CONSTRAINED] production dropped"):
        return "Constrained plan solved. Writing its workbook"
    return None


def _run_streaming(cmd: list[str], cwd: str, timeout_s: int, mode: str, on_progress: Callable[[str], None] | None) -> subprocess.CompletedProcess:
    """Run the solver and report each stage as the solver prints it. Same command, same arguments; only the output is read as it arrives."""
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", errors="replace", cwd=cwd)  # noqa: S603 - fixed argv list, no shell, paths validated by safe_path
        stopped = threading.Event()

        def _stop() -> None:
            stopped.set()
            proc.kill()

        timer = threading.Timer(timeout_s, _stop)
        timer.start()
        lines: list[str] = []
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line)
                stage = stage_for(line.strip(), mode)
                if stage and on_progress:
                    on_progress(stage)
            proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
        err.seek(0)
        stderr = err.read()
    if stopped.is_set():
        stderr = f"the solver was stopped after {timeout_s} s (time limit): " + stderr
    return subprocess.CompletedProcess(cmd, proc.returncode, "".join(lines), stderr)


def run_solver(input_path, mode: str, name: str, approved_by: str, preview: bool = False, timeout_s: int = 1800, on_progress: Callable[[str], None] | None = None) -> dict:
    input_path = str(pathlib.Path(input_path).resolve())          # the solver runs with cwd = the run folder
    if mode not in ("both", "constrained", "unconstrained"):
        raise RunRefused(f"mode must be both|constrained|unconstrained, got {mode!r}")
    if not config.RUN_NAME.fullmatch(name):
        raise RunRefused("name must start with a letter or digit and may only contain letters, digits, _ . -")
    if not config.can(approved_by, "run_solver"):
        audit.log("refuse", approved_by, tool="run_solver", why="role", input=str(input_path))
        raise RunRefused(f"{approved_by!r} (role {config.role_of(approved_by)}) may not approve a solver run")
    ok, got = config.solver_pinned_ok()
    if not ok:
        audit.log("refuse", approved_by, tool="run_solver", why="solver hash mismatch", got=got)
        raise RunRefused("solver file does not match solver/SHA256SUMS; refusing to run a modified solver")
    val = validate_input(input_path)
    if not val["ok"]:
        audit.log("refuse", approved_by, tool="run_solver", why="validation errors", input=str(input_path),
                  errors=[f["message"] for f in val["findings"] if f["severity"] == "ERROR"])
        raise RunRefused("input has validation errors; fix them first: " + " | ".join(f["message"] for f in val["findings"] if f["severity"] == "ERROR"))

    run_dir = config.OUTPUTS_DIR / name
    run_dir.mkdir(parents=True, exist_ok=True)
    in_sha = config.sha256_file(input_path)
    t0 = time.perf_counter()
    manifest: dict[str, Any] = {"name": name, "kind": "preview" if preview else "full", "mode": mode, "input": str(input_path), "input_sha256": in_sha,
                "solver_sha256": got, "approved_by": approved_by, "started": datetime.datetime.now().isoformat(timespec="seconds"),
                "validation_warnings": [f["message"] for f in val["findings"] if f["severity"] == "WARN"]}
    audit.log("run_start", approved_by, **{k: manifest[k] for k in ("name", "kind", "mode", "input", "input_sha256", "solver_sha256")})
    if on_progress:
        on_progress("Reading and checking the input")
    if preview:
        if on_progress:
            on_progress("Preview: solving (about 15 seconds, no workbook)")
        out_json = run_dir / "preview_summary.json"
        cmd = [config.PYTHON, "-I", "-X", "utf8", str(config.ROOT / "moz_planner" / "solver_runner.py"), str(input_path), mode, str(out_json)]
        cp = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s, cwd=str(run_dir))  # noqa: S603 - fixed argv list, no shell, paths validated by safe_path
        if cp.returncode != 0:
            audit.log("run_failed", approved_by, name=name, stderr=cp.stderr[-1500:])
            raise RunRefused("preview run failed:\n" + cp.stderr[-1500:])
        summaries = json.loads(out_json.read_text(encoding="utf-8"))
        outputs: dict[str, str] = {}
        stdout = cp.stdout
    else:
        base = run_dir / f"{name}.xlsx"
        cmd = [config.PYTHON, "-I", "-u", "-X", "utf8", str(config.SOLVER_FILE), str(input_path), str(base), f"--mode={mode}"]      # -u: unbuffered, so the stages can be shown as they happen
        cp = _run_streaming(cmd, str(run_dir), timeout_s, mode, on_progress)
        if cp.returncode != 0:
            audit.log("run_failed", approved_by, name=name, stderr=cp.stderr[-1500:])
            raise RunRefused("solver failed:\n" + cp.stderr[-1500:])
        outputs = {}
        summaries = {}
        if on_progress:
            on_progress("Reading the finished workbooks to build the summary")
        for m in ("unconstrained", "constrained"):
            if mode in ("both", m):
                pth = run_dir / f"{name}_{m.capitalize()}.xlsx"
                outputs[m] = str(pth)
                summaries[m] = summary.summarize_output(pth)
        stdout = cp.stdout
        # cross-check the exact totals the solver printed against the parsed workbook
        for m, s in summaries.items():
            mm = re.search(rf"\[{m.upper()}\] SKUs (\d+) \| demand ([\d,]+) \| production ([\d,]+) \| shortfall ([\d,]+) \| fill ([\d.]+)%", stdout)
            if mm:
                s["solver_printed"] = {"skus": int(mm.group(1)), "demand": int(mm.group(2).replace(",", "")), "production": int(mm.group(3).replace(",", "")),
                                       "shortfall": int(mm.group(4).replace(",", "")), "fill_pct": float(mm.group(5))}
    manifest.update(seconds=round(time.perf_counter() - t0, 1), outputs=outputs, summaries=summaries, stdout_tail=stdout[-1500:],
                    finished=datetime.datetime.now().isoformat(timespec="seconds"))
    (run_dir / ("manifest_preview.json" if preview else "manifest.json")).write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    audit.log("run_done", approved_by, name=name, kind=manifest["kind"], seconds=manifest["seconds"], outputs=outputs,
              fill={m: s.get("fill_pct") for m, s in summaries.items()})
    return manifest
