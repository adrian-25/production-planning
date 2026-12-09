"""Input workbooks: list, check, upload. Paths are always re-resolved through the same allow-list the assistant uses."""
import pathlib
import re
import shutil
import tempfile
import zipfile

import openpyxl

from moz_planner import audit, config
from moz_planner.agent.session import safe_path
from moz_planner.tools import inspect_input as ii
from moz_planner.tools import validate_input as vi

from ..core.settings import get_settings

UPLOAD_DIR_NAME = "uploads"


class UploadRefused(Exception):
    pass


def rel(p: pathlib.Path) -> str:
    """Project-relative path for display; an absolute path when the file lives outside the project (tests, mounted storage)."""
    p = p.resolve()
    try:
        return p.relative_to(config.ROOT.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def list_inputs() -> list[dict]:
    out = []
    for d in (config.ROOT / "fixtures" / "inputs", config.INPUTS_DIR, config.INPUTS_DIR / UPLOAD_DIR_NAME):
        if d.exists():
            for p in sorted(d.glob("*.xlsx")):
                origin = "fixture" if "fixtures" in p.parts else ("upload" if UPLOAD_DIR_NAME in p.parts else "versioned")
                out.append({"path": rel(p), "name": p.name, "size_kb": round(p.stat().st_size / 1024), "modified": p.stat().st_mtime, "origin": origin})
    return out


def resolve(path: str) -> pathlib.Path:
    return safe_path(path)


def inspect(path: str) -> dict:
    return ii.inspect_input(resolve(path))


def validate(path: str) -> dict:
    return vi.validate_input(resolve(path))


def _looks_like_input(path: pathlib.Path) -> bool:
    with path.open("rb") as fh:                      # our own handle, so a file that is not a workbook cannot leave one open (Windows then cannot delete the temp folder)
        wb = openpyxl.load_workbook(fh, read_only=True)
        try:
            return all(s in wb.sheetnames for s in config.INPUT_SHEETS)
        finally:
            wb.close()


def save_upload(data: bytes, filename: str, user: str) -> dict:
    """Store a planner's workbook under runs/inputs/uploads and check it. A file that is not an input workbook is refused."""
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise UploadRefused(f"file larger than {get_settings().max_upload_mb} MB")
    if not (filename or "").lower().endswith(".xlsx"):
        raise UploadRefused("only .xlsx files")
    stem = re.sub(r"[^A-Za-z0-9_.\-]+", "_", pathlib.Path(filename).stem).strip("._") or "input"
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td) / "u.xlsx"
        tmp.write_bytes(data)
        if not zipfile.is_zipfile(tmp):
            raise UploadRefused("not an Excel workbook")
        with zipfile.ZipFile(tmp) as z:
            if sum(i.file_size for i in z.infolist()) > 40 * len(data) + 50_000_000:
                raise UploadRefused("workbook expands to an unreasonable size")
        try:
            is_input = _looks_like_input(tmp)
        except Exception as e:                                        # openpyxl errors on a corrupt file
            raise UploadRefused(f"cannot read the workbook: {type(e).__name__}") from e
        if not is_input:
            raise UploadRefused("this is not a MOZ/RSA input workbook (expected sheets are missing)")
        dest_dir = config.INPUTS_DIR / UPLOAD_DIR_NAME
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest, n = dest_dir / f"{stem}.xlsx", 1
        while dest.exists():
            n += 1
            dest = dest_dir / f"{stem}_{n}.xlsx"
        shutil.copyfile(tmp, dest)
    audit.log("upload_input", user, input=rel(dest), sha256=config.sha256_file(dest), size=len(data))
    return {"path": rel(dest), "validation": validate(rel(dest))}
