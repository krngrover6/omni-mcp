"""Rewrite out-of-date .pyc files before a bridge reload imports the package again.

Seen live 2026-12-09 in USD Composer: Kit puts its own import finder (FastFinder) first on sys.meta_path, and after a
source file changed, a fresh import (module NOT in sys.modules) still ran the OLD code from
__pycache__/<name>.cpython-312.pyc, whose header recorded the old source size and mtime. Plain Python rejects such a
.pyc; under Kit it was accepted through four reloads. Recompiling every .pyc whose header does not match its source
fixes it (nothing is deleted: py_compile writes the cache file again from the source).

The reload scripts carry a copy of refresh_stale_bytecode (they must work before this package is imported); this
module is the tested original.
"""
from __future__ import annotations

import importlib.util
import os
import py_compile
import struct
from pathlib import Path
from typing import Any


def stale_bytecode(package_dir: str | os.PathLike[str]) -> list[tuple[Path, Path]]:
    """(source, pyc) pairs whose .pyc header (source mtime + size) no longer matches the source file."""
    stale = []
    for source in sorted(Path(package_dir).glob("*.py")):
        cached = Path(importlib.util.cache_from_source(str(source)))
        if not cached.is_file():
            continue
        try:
            header = cached.read_bytes()[:16]
            stat = source.stat()
        except OSError:
            continue
        if len(header) < 16:
            stale.append((source, cached))
            continue
        flags = struct.unpack("<I", header[4:8])[0]
        if flags != 0:  # hash-based .pyc: Python checks it its own way
            continue
        mtime, size = struct.unpack("<II", header[8:16])
        if mtime != (int(stat.st_mtime) & 0xFFFFFFFF) or size != (stat.st_size & 0xFFFFFFFF):
            stale.append((source, cached))
    return stale


def refresh_stale_bytecode(package_dir: str | os.PathLike[str]) -> dict[str, Any]:
    """Recompile every out-of-date .pyc in package_dir. Returns which ones and any that failed."""
    refreshed, failed = [], []
    for source, cached in stale_bytecode(package_dir):
        try:
            py_compile.compile(str(source), cfile=str(cached), doraise=True)
            refreshed.append(source.stem)
        except (OSError, py_compile.PyCompileError) as exc:
            failed.append(f"{source.name}: {type(exc).__name__}")
    return {"refreshed": refreshed, "failed": failed}
