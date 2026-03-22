from __future__ import annotations

import zipfile
from pathlib import Path


SUPPORTED_SUFFIXES = {".fit", ".tcx"}
IGNORED_PARTS = {"__MACOSX"}
IGNORED_FILENAMES = {".DS_Store"}


def is_supported_filename(name: str) -> bool:
    return Path(name).suffix.lower() in SUPPORTED_SUFFIXES


def should_ignore_zip_member(name: str) -> bool:
    p = Path(name)

    if not name or name.endswith("/"):
        return True
    if any(part in IGNORED_PARTS for part in p.parts):
        return True
    if p.name in IGNORED_FILENAMES:
        return True
    if p.name.startswith("."):
        return True

    return False


def extract_supported_members(zip_path: Path, dst_dir: Path) -> list[Path]:
    extracted: list[Path] = []
    dst_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in zf.namelist():
            if should_ignore_zip_member(name):
                continue
            if not is_supported_filename(name):
                continue

            target = dst_dir / Path(name).name
            with zf.open(name) as src, target.open("wb") as out:
                out.write(src.read())
            extracted.append(target)

    return extracted