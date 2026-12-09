"""MOZ/RSA Planning Assistant API. The planning tool layer lives in ../moz_planner and is reused unchanged."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
