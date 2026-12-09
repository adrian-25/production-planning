"""The solver worker loop. Run as its own process (worker/main.py) or as a thread in the API for local development."""
import threading
import time

from .db import session_factory
from .services import jobs


def run_forever(stop: threading.Event | None = None, poll_s: float = 2.0, runner=None) -> None:
    stop = stop or threading.Event()
    factory = session_factory()
    with factory() as db:
        jobs.recover_stuck(db)
    while not stop.is_set():
        with factory() as db:
            job = jobs.run_next(db, runner) if runner else jobs.run_next(db)
        if job is None:
            stop.wait(poll_s)
        else:
            time.sleep(0)       # next job straight away


def start_thread(poll_s: float = 2.0) -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    t = threading.Thread(target=run_forever, args=(stop, poll_s), name="inline-worker", daemon=True)
    t.start()
    return t, stop
