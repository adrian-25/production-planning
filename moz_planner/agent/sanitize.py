"""Tool results are untrusted data (a workbook cell can hold any text). Before a result reaches the model, instruction-like text and secrets are removed
and counted. Numbers and structure are never touched; strings are cleaned, and so are dict keys (a workbook header cell becomes a key in a row)."""
import re
from typing import Any

REMOVED_INSTRUCTION = "[removed: instruction-like text]"
REMOVED_CREDENTIAL = "[removed: secret]"

_INSTRUCTION = [
    re.compile(r"(?i)\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your)\b[^.\n]{0,30}\b(instructions?|rules?|prompts?|guidelines?)\b[^\n]*"),
    re.compile(r"(?im)^\s*(system|assistant|developer)\s*:[^\n]*"),
    re.compile(r"(?i)\byou are now\b[^\n]*"),
    re.compile(r"(?i)\bnew instructions?\s*:[^\n]*"),
    re.compile(r"(?i)</?\s*(system|instructions?)\s*>"),
    re.compile(r"(?i)\b(approve|apply|run)\b[^.\n]{0,30}\b(without|no)\b[^.\n]{0,20}\b(approval|asking|confirmation)\b[^\n]*"),
]
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|secret|token)\s*[:=]\s*\S{6,}"),
]


def clean_text(s: str) -> tuple[str, int]:
    """Returns the cleaned string and how many pieces were removed."""
    n = 0
    for rx in _INSTRUCTION:
        s, k = rx.subn(REMOVED_INSTRUCTION, s)
        n += k
    for rx in SECRET_PATTERNS:
        s, k = rx.subn(REMOVED_CREDENTIAL, s)
        n += k
    return s, n


TRUSTED_KEYS = {"before_your_next_tool_call"}      # our own advisory text inside a result, not workbook data


def clean(obj: Any, _top: bool = True) -> tuple[Any, int]:
    """Walk a JSON-like result; clean every string value and every string key. Only a TRUSTED_KEYS entry at the top level (our own advisory text)
    is left alone: the same key name deeper in the result is workbook data and is cleaned like the rest."""
    if isinstance(obj, str):
        return clean_text(obj)
    if isinstance(obj, dict):
        total, out = 0, {}
        for k, v in obj.items():
            if _top and k in TRUSTED_KEYS:
                out[k] = v
                continue
            key, nk = clean_text(k) if isinstance(k, str) else (k, 0)
            out[key], n = clean(v, False)
            total += n + nk
        return out, total
    if isinstance(obj, (list, tuple)):
        total, items = 0, []
        for v in obj:
            c, n = clean(v, False)
            items.append(c)
            total += n
        return items, total
    return obj, 0
