"""missing_file_finder: a texture / MDL / USD file the scene asks for is "missing", but a file with the same name is
somewhere in the project. Find it and point the path at it.

Seen 2026-12-10 in NVIDIA's digital-twin course: Factory/Assets/MetalFencing_A2.usd (and the ramps, the yellow beam)
ask for ./textures/T_MetalFencing_A_Albedo.png next to themselves, but the course ships those textures in
Assets/Material/textures/. Result: 20 "missing" textures, plain grey fences, red UsdToMdl errors.

dry_run=True (default): read-only. Lists every missing path that the composed scene really uses (USD's own
unresolved list, so old leftovers are skipped) with the same-named files found under search_root and the relative path
that would replace it. dry_run=False rewrites ONLY the files named in `layers` (file names from the preview, or
"all"), each with a fresh backup first. NVIDIA's original course files are yours to protect: prefer working copies.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

MAX_INDEX = 60000
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}


def backup_file(path: str) -> str:
    """Copy path to path.bak, or to a dated .bak when an older one exists (never overwrite an older backup)."""
    backup = path + ".bak"
    if os.path.exists(backup):
        backup = f"{path}.{time.strftime('%Y%m%d_%H%M%S')}.bak"
    shutil.copy2(path, backup)
    return backup


def _index(root: Path) -> tuple[dict[str, list[Path]], bool]:
    names: dict[str, list[Path]] = {}
    count = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith("_claude")]
        for name in files:
            if name.endswith((".bak", ".part")):
                continue
            names.setdefault(name.lower(), []).append(Path(folder) / name)
            count += 1
            if count >= MAX_INDEX:
                return names, True
    return names, False


def _score(candidate: Path, written: str, layer_dir: Path) -> tuple[int, int]:
    """More matching trailing folders first, then the nearest to the layer."""
    want = [p.lower() for p in written.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    have = [p.lower() for p in candidate.parts]
    same = 0
    while same < min(len(want), len(have)) and want[-1 - same] == have[-1 - same]:
        same += 1
    try:
        distance = len(Path(os.path.relpath(candidate, layer_dir)).parts)
    except ValueError:  # other drive
        distance = 99
    return (-same, distance)


def _rel(target: Path, layer_dir: Path) -> str:
    rel = os.path.relpath(target, layer_dir).replace("\\", "/")
    return rel if rel.startswith(".") else "./" + rel


def missing_file_finder(scene: str, search_root: str = "", layers: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """Missing textures/MDL/USD files a saved scene uses + same-named files found under search_root (default: two
    folders above the scene) + the relative path that fixes each. dry_run=False rewrites only the files named in
    `layers` ("all" = every file in the preview), backup first. Read-only by default."""
    from pxr import Sdf, UsdUtils

    from .file_stage import SceneFileError, default_workspace_root, resolve_scene_file
    from .offline_pack import _deleted_only
    from .show_deliver import _all_asset_paths, _kind_of

    try:
        path = Path(resolve_scene_file(scene))
    except SceneFileError as error:
        return {"ok": False, "error": str(error)}
    root = Path(search_root) if search_root else path.parent.parent
    if not root.is_absolute():
        root = default_workspace_root() / root
    root = root.resolve()
    workspace = default_workspace_root().resolve()
    if not root.is_dir():
        return {"ok": False, "error": f"search_root is not a folder: {root}"}
    if os.path.commonpath([str(root), str(workspace)]) != str(workspace):
        return {"ok": False, "error": f"search_root must be inside the workspace {workspace}"}

    all_layers, _, unresolved = UsdUtils.ComputeAllDependencies(Sdf.AssetPath(str(path)))
    used_missing = {os.path.normcase(os.path.normpath(str(u))) for u in unresolved}
    index, cut = _index(root)
    rows: list[dict[str, Any]] = []
    for layer in all_layers:
        if not layer.realPath:
            continue
        layer_dir = Path(layer.realPath).parent
        leftovers = _deleted_only(layer)
        for asset in sorted(set(_all_asset_paths(layer))):
            if asset in leftovers or asset.endswith(".metricsAssembler") or "<UDIM>" in asset.upper():
                continue
            kind, target = _kind_of(asset, layer_dir)
            if target is None or target.exists():
                continue
            if os.path.normcase(os.path.normpath(str(target.resolve()))) not in used_missing and \
                    os.path.normcase(os.path.normpath(str(target))) not in used_missing:
                continue  # written but not used by the composed scene (old list item)
            found = sorted(index.get(target.name.lower(), []), key=lambda c: _score(c, asset, layer_dir))
            rows.append({"layer": layer, "written": asset, "candidates": found[:3],
                         "fix": _rel(found[0], layer_dir) if found else None})

    def shown(row: dict[str, Any]) -> dict[str, Any]:
        return {"file": os.path.basename(row["layer"].realPath), "written": row["written"],
                "fix": row["fix"], "other_matches": [str(c.relative_to(root)).replace("\\", "/")
                                                     for c in row["candidates"][1:]]}

    fixable = [r for r in rows if r["fix"]]
    files = sorted({os.path.basename(r["layer"].realPath) for r in fixable})
    result: dict[str, Any] = {
        "ok": True, "dry_run": dry_run is not False, "search_root": str(root), "index_cut_short": cut,
        "missing": len(rows), "fixable": len(fixable),
        "fixes": [shown(r) for r in fixable[:40]],
        "not_found_anywhere": [{"file": os.path.basename(r["layer"].realPath), "written": r["written"]}
                               for r in rows if not r["fix"]][:20],
        "files_to_change": files}
    if not rows:
        result["next_step"] = "Nothing the scene uses is missing."
        return result
    if dry_run is not False:
        result["next_step"] = (
            f"Preview only. {len(fixable)} of {len(rows)} missing path(s) have a same-named file under the search "
            f"folder. Apply with dry_run=False and layers=[file names] (or 'all'); each file gets a backup first. "
            "These may be NVIDIA's original course files: fix a working copy if you want the originals untouched.")
        return result
    wanted = files if layers == "all" else [layers] if isinstance(layers, str) else list(layers or [])
    unknown = [name for name in wanted if name not in files]
    if not wanted or unknown:
        return {"ok": False, "error": ("Name the files to change in layers (or 'all'). "
                                       + (f"Not in this preview: {unknown}. " if unknown else "") + f"Choices: {files}")}
    changed, backups = [], []
    for layer in {r["layer"] for r in fixable if os.path.basename(r["layer"].realPath) in wanted}:
        mapping = {r["written"]: r["fix"] for r in fixable if r["layer"] is layer}
        if not layer.permissionToSave:
            continue
        backups.append(os.path.basename(backup_file(layer.realPath)))
        UsdUtils.ModifyAssetPaths(layer, lambda asset, m=mapping: m.get(asset, asset))
        layer.Save()
        changed.append({"file": os.path.basename(layer.realPath), "paths_changed": len(mapping)})
    result.update({"dry_run": False, "changed": sorted(changed, key=lambda c: c["file"]), "backups": sorted(backups),
                   "next_step": "Reopen the scene in the app (or reload the layers) and look at the parts."})
    return result
