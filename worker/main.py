"""Solver worker process:  python worker/main.py   (run from the project root).
Takes queued jobs one at a time. The API never runs the solver itself."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from app import worker_loop  # noqa: E402
from app.main import migrate  # noqa: E402

if __name__ == "__main__":
    migrate()
    print("worker: waiting for jobs", flush=True)
    worker_loop.run_forever()
