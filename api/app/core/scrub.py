"""Anything stored as an error, logged or returned to a client goes through here: secret-shaped text removed, the project folder replaced
by a label (no absolute server paths leave the API), and the length capped."""
import re

from moz_planner import config
from moz_planner.agent.sanitize import REMOVED_CREDENTIAL, SECRET_PATTERNS

MAX_LEN = 600


def _roots() -> list[str]:
    root = str(config.ROOT.resolve())
    return sorted({root, root.replace("\\", "/"), str(config.ROOT), str(config.ROOT).replace("\\", "/")}, key=len, reverse=True)


def scrub(text: object, limit: int = MAX_LEN) -> str:
    s = str(text)
    for r in _roots():
        s = s.replace(r, "<project>")
    s = re.sub(r"(?i)\b[A-Z]:[\\/](?:Users|Documents and Settings)[\\/][^\\/\s]+", "<home>", s)          # any other user-profile path
    for rx in SECRET_PATTERNS:
        s = rx.sub(REMOVED_CREDENTIAL, s)
    return s if len(s) <= limit else s[:limit] + "..."
