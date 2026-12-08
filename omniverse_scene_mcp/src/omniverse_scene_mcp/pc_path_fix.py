"""pc_path_fix: after moving the workspace to another folder or PC, point the absolute paths at the new place.

pc_migration_check (2026-12-08) found 79 files with absolute paths such as C:/Users/krngr/Omniverse/... (bridge reload
scripts, SDG yaml files, run_usd.ps1, recorded dataset manifests). On the RTX 5070 Ti PC the folder may live
elsewhere (another user name or drive). This rewrites old_root -> new_root:

- scripts and configs (.ps1 .bat .cmd .py .json .toml .kit .yaml .yml): plain text, every spelling of the old root
  (C:\\a\\b, C:/a/b, any letter case) keeps its own slash style,
- USD files (.usda .usd .usdc): only real asset paths, through USD's own UsdUtils.ModifyAssetPaths (works on
  binary crate files too), so nothing else in the scene is touched.

Preview first (dry_run=True, the default); dry_run=False copies each file to <name>.bak (or .bak2, ... when a .bak
exists) BEFORE writing it. Never touches .git, venvs, the Isaac/Kit installs, .env files or files over 5 MB of text.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from .pc_migration import _SKIP_DIRS, _workspace

_TEXT = (".ps1", ".bat", ".cmd", ".py", ".json", ".toml", ".kit", ".yaml", ".yml")
_USD = (".usda", ".usd", ".usdc")
MAX_TEXT_BYTES = 5_000_000
MAX_FILES = 4000


def _root_pattern(old_root: str) -> re.Pattern[str]:
    """The old root in any slash style and letter case, not followed by more name characters."""
    parts = [p for p in re.split(r"[\\/]+", old_root.strip().rstrip("\\/")) if p]
    body = r"[\\/]+".join(re.escape(p) for p in parts)
    return re.compile(body + r"(?![A-Za-z0-9_\-])", re.I)


def _replace_keep_style(match: re.Match[str], new_root: str) -> str:
    found = match.group(0)
    backslash = "\\" in found and "/" not in found
    doubled = "\\\\" in found
    parts = [p for p in re.split(r"[\\/]+", new_root.strip().rstrip("\\/")) if p]
    sep = "\\\\" if doubled else ("\\" if backslash else "/")
    return sep.join(parts)


def _backup(path: Path) -> Path:
    candidate = path.with_name(path.name + ".bak")
    index = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.bak{index}")
        index += 1
    shutil.copy2(path, candidate)
    return candidate


def _walk(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".git")]
        for name in filenames:
            lower = name.lower()
            if lower == ".env" or re.search(r"\.bak\d*$", lower):
                continue
            if lower.endswith(_TEXT + _USD):
                found.append(Path(dirpath) / name)
                if len(found) >= MAX_FILES:
                    return found
    return found


def pc_path_fix(old_root: str, new_root: Any = None, workspace: Any = None, dry_run: Any = True,
                include_usd: Any = True, limit: int = 40) -> dict[str, Any]:
    """Rewrite absolute paths that start with old_root (e.g. 'C:/Users/krngr/Omniverse') to new_root (default: this
    workspace's folder, the usual case right after copying it to the new PC). Scripts/configs as text, USD files
    through USD's asset-path API. Preview by default; dry_run=False makes a .bak of each file first."""
    if not isinstance(old_root, str) or not re.match(r"^[A-Za-z]:[\\/]|^/", old_root.strip()):
        return {"ok": False, "error": "old_root must be an absolute folder, e.g. 'C:/Users/krngr/Omniverse'"}
    root = Path(workspace) if workspace else _workspace()
    target = str(new_root).strip() if new_root else str(root)
    pattern = _root_pattern(old_root)
    if pattern.fullmatch(target.rstrip("\\/")) or pattern.fullmatch(target.replace("\\", "/").rstrip("/")):
        return {"ok": True, "dry_run": dry_run is not False, "written": False, "files_to_change": 0,
                "plain": f"old_root and new_root are the same folder ({target}): nothing to fix here."}
    text_changes, usd_changes, errors, backups = [], [], [], []
    for path in _walk(root):
        rel = str(path.relative_to(root))
        lower = path.name.lower()
        try:
            if lower.endswith(_TEXT):
                if path.stat().st_size > MAX_TEXT_BYTES:
                    continue
                raw = path.read_bytes()
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                new_text, count = pattern.subn(lambda m: _replace_keep_style(m, target), text)
                if not count:
                    continue
                example = next((line.strip() for line in new_text.splitlines() if target.replace("\\", "/").lower()
                                in line.replace("\\\\", "/").replace("\\", "/").lower()), "")[:200]
                text_changes.append({"file": rel, "replacements": count, "example_after": example})
                if dry_run is False:
                    backups.append(str(_backup(path).relative_to(root)))
                    path.write_bytes(new_text.encode("utf-8"))
            elif lower.endswith(_USD) and include_usd is not False:
                change = _fix_usd(path, pattern, target, dry_run is False, backups, root)
                if change:
                    usd_changes.append({"file": rel, **change})
        except Exception as exc:  # noqa: BLE001 - one unreadable file must not stop the rest
            errors.append({"file": rel, "error": f"{type(exc).__name__}: {exc}"[:200]})
    total = len(text_changes) + len(usd_changes)
    written = dry_run is False and total > 0
    plain = (f"{total} file(s) point at {old_root}: {len(text_changes)} script/config file(s) "
             f"({sum(c['replacements'] for c in text_changes)} path(s)) and {len(usd_changes)} USD file(s). "
             + ("Fixed; each file has a .bak copy." if written else
                f"Preview only: dry_run=False rewrites them to {target} (a .bak of each first).")
             if total else f"No file points at {old_root}: nothing to fix.")
    return {"ok": True, "dry_run": dry_run is not False, "written": written, "old_root": old_root,
            "new_root": target, "files_to_change": total, "text_files": text_changes[:limit],
            "usd_files": usd_changes[:limit], "more": max(0, total - 2 * limit), "backups": backups[:limit],
            "errors": errors[:10], "plain": plain,
            "after": "Then run pc_migration_check again: the absolute-path lists should be empty or point here."}


def _fix_usd(path: Path, pattern: re.Pattern[str], target: str, write: bool, backups: list[str],
             root: Path) -> dict[str, Any] | None:
    from pxr import Sdf, UsdUtils

    layer = Sdf.Layer.OpenAsAnonymous(str(path)) if not write else Sdf.Layer.FindOrOpen(str(path))
    if layer is None:
        return None
    seen: list[str] = []

    def remap(asset_path: str) -> str:
        if not asset_path or not pattern.match(asset_path):
            return asset_path
        new = pattern.sub(lambda m: _replace_keep_style(m, target), asset_path, count=1)
        seen.append(asset_path)
        return new

    UsdUtils.ModifyAssetPaths(layer, remap)
    if not seen:
        return None
    if write:
        backups.append(str(_backup(path).relative_to(root)))
        layer.Save()
    return {"asset_paths": len(seen), "examples": sorted(set(seen))[:3]}
