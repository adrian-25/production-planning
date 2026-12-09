"""Append-only audit log (JSON lines) with a hash chain so edits to history are detectable."""
import contextlib
import datetime
import hashlib
import json
import os
import time

from . import config


def _line_hash(prev: str, body: str) -> str:
    return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()


def _last_hash() -> str:
    if not config.AUDIT_FILE.exists():
        return "0" * 64
    last = ""
    with open(config.AUDIT_FILE, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                last = line
    return json.loads(last)["hash"] if last else "0" * 64


@contextlib.contextmanager
def _lock(timeout_s: float = 15.0):
    """The API and the worker both append: serialise them with a lock file so the hash chain cannot fork."""
    lock = config.AUDIT_FILE.with_suffix(".lock")
    t0 = time.monotonic()
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            if time.monotonic() - t0 > timeout_s:
                if time.time() - lock.stat().st_mtime > timeout_s:      # stale lock from a crashed writer
                    lock.unlink(missing_ok=True)
                    continue
                raise TimeoutError("audit log is locked") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def log(event_name: str, actor: str, **fields) -> dict:
    """event_name: propose | approve | apply | refuse | run | build | ... ; actor: who asked / approved."""
    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    event = {"ts": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
             "event": event_name, "actor": actor, **fields}
    body = json.dumps(event, sort_keys=True, default=str)
    with _lock():
        prev = _last_hash()
        event_out = {**event, "prev": prev, "hash": _line_hash(prev, body)}
        with open(config.AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(event_out, default=str) + "\n")
    return event_out


def read(last: int | None = None, event: str | None = None) -> list[dict]:
    if not config.AUDIT_FILE.exists():
        return []
    with open(config.AUDIT_FILE, encoding="utf-8") as f:
        rows = [json.loads(x) for x in f if x.strip()]
    if event:
        rows = [r for r in rows if r["event"] == event]
    return rows[-last:] if last else rows


def verify() -> tuple[bool, str]:
    prev = "0" * 64
    for i, r in enumerate(read(), 1):
        body = json.dumps({k: v for k, v in r.items() if k not in ("prev", "hash")}, sort_keys=True, default=str)
        if r["prev"] != prev or r["hash"] != _line_hash(prev, body):
            return False, f"chain broken at line {i}"
        prev = r["hash"]
    return True, "ok"
