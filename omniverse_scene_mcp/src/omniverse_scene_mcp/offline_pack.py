"""offline_pack: make a saved scene open with NO internet (a demo at BMW, an interview, a train).

Seen 2026-12-09: nova_opt.usda took 229 s to open while the laptop was offline, because nova_mat.usda loads
Carpaint_02.mdl from NVIDIA's S3 (https://omniverse-content-production.s3...). Nothing on disk had a copy.

What it does:
- finds every internet asset path (https / http / omniverse://) in every layer the scene uses: sublayers,
  references, payloads, MDL sourceAsset, textures (UsdUtils.ModifyAssetPaths reads them all, binary files too);
- dry_run=True (default): a plan only, NO network: which files would be downloaded, where they go
  (<scene folder>/offline_assets/<host>/<same path as the URL>), which layers would be rewritten;
- dry_run=False: downloads them (https only, size cap), then follows the downloaded files' own dependencies
  (an MDL's textures written next to it, a USD file's references) so relative paths keep working because the
  folder structure of the URL is kept, then rewrites the scene's own layers to the local copies (a .bak of each
  changed layer first). Binary .usd/.usdc layers are only rewritten with allow_binary=True.

omniverse:// (Nucleus) paths cannot be downloaded without the app: they are listed for a manual copy.
"""
from __future__ import annotations

import os
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_REMOTE = re.compile(r"^(https?|omniverse)://", re.I)
_USD_EXT = (".usd", ".usda", ".usdc", ".usdz")
_TEXTURE_IN_MDL = re.compile(r'"([^"\n]+\.(?:png|jpe?g|exr|hdr|tga|tiff?|dds|ktx|bmp))"', re.I)
_MDL_IMPORT = re.compile(r"^\s*(?:import|using)\s+(\.{1,2}::[\w:]+)", re.M)
PACK_DIR = "offline_assets"
MAX_FILES = 300


def _safe_parts(url: str) -> list[str] | None:
    """URL -> [host, path parts] safe to use as folders (no '..', no drive letters, no empty names)."""
    split = urllib.parse.urlsplit(url)
    parts = [urllib.parse.unquote(p) for p in split.path.split("/") if p]
    if not split.netloc or not parts:
        return None
    clean = [split.netloc.split("@")[-1].replace(":", "_")]
    for part in parts:
        if part in (".", "..") or ":" in part or "\\" in part or part.strip(" .") == "":
            return None
        clean.append(part)
    return clean


def local_copy_path(url: str, pack_root: Path) -> Path | None:
    parts = _safe_parts(url)
    return pack_root.joinpath(*parts) if parts else None


def _fetch(url: str, dest: Path, max_bytes: int) -> int:
    """Download one https file to dest (via a .part file). Returns its size. Tests replace this function."""
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("only http(s) can be downloaded")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "omniverse-scene-mcp offline_pack"})
    with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:  # noqa: S310 - http(s) only
        while True:
            block = response.read(1 << 16)
            if not block:
                break
            size += len(block)
            if size > max_bytes:
                raise ValueError(f"larger than the size left in the budget ({max_bytes // (1 << 20)} MB)")
            out.write(block)
    os.replace(part, dest)
    return size


def _asset_paths(layer: Any) -> list[str]:
    from pxr import UsdUtils

    found: list[str] = []

    def record(path: str) -> str:
        found.append(path)
        return path

    UsdUtils.ModifyAssetPaths(layer, record)
    return found


_LIVE_ITEMS = ("explicitItems", "prependedItems", "appendedItems", "addedItems", "orderedItems")


def _deleted_only(layer: Any) -> set[str]:
    """Remote arcs that sit only in a 'delete' list of this layer (left over after a repoint: Composer writes
    `delete payload = @https://...@` next to the new local one). Not loaded, so never downloaded or rewritten.
    Seen 2026-12-10 in the user's FactoryProps.usd (Pallet_C1)."""
    deleted: set[str] = set()
    live: set[str] = set()

    def visit(path: Any) -> None:
        if not path.IsPrimPath() and not path.IsPrimVariantSelectionPath():
            return
        spec = layer.GetObjectAtPath(path)
        if spec is None or not hasattr(spec, "referenceList"):
            return
        for list_op in (spec.referenceList, spec.payloadList):
            deleted.update(i.assetPath for i in list_op.deletedItems if _REMOTE.match(i.assetPath or ""))
            for name in _LIVE_ITEMS:
                live.update(i.assetPath for i in getattr(list_op, name) if i.assetPath)

    layer.Traverse(layer.pseudoRoot.path, visit)
    return deleted - live


def _dependencies_of(local: Path, url: str) -> list[str]:
    """Files a downloaded file needs, as absolute URLs (relative paths joined to its URL)."""
    out: list[str] = []
    suffix = local.suffix.lower()
    if suffix == ".mdl":
        text = local.read_text(encoding="utf-8", errors="replace")
        for name in _TEXTURE_IN_MDL.findall(text):
            if not name.startswith("/"):  # "/nvidia/..." = the app's MDL search path
                out.append(urllib.parse.urljoin(url, name))
        for module in _MDL_IMPORT.findall(text):  # import .::Other::* -> Other.mdl next to it
            rel = module.replace("..::", "../").replace(".::", "./").split("::")
            path = "/".join(p for p in rel if p and p != "*")
            if path.endswith(("/.", "/..")) or not path:
                continue
            out.append(urllib.parse.urljoin(url, path + ".mdl"))
    elif suffix in _USD_EXT and suffix != ".usdz":
        from pxr import Sdf

        layer = Sdf.Layer.FindOrOpen(str(local))
        if layer is not None:
            for asset in _asset_paths(layer):
                if _REMOTE.match(asset):
                    out.append(asset)
                elif asset and not os.path.isabs(asset) and not re.match(r"^[A-Za-z]:", asset) and (
                        asset.startswith(".") or "/" in asset):
                    out.append(urllib.parse.urljoin(url, asset))
    return [u for u in dict.fromkeys(out) if u.lower().startswith(("http://", "https://"))]


def _rel(target: Path, layer_dir: Path) -> str:
    rel = os.path.relpath(target, layer_dir).replace("\\", "/")
    return rel if rel.startswith(".") else "./" + rel


def offline_pack(scene: str, dry_run: Any = True, max_mb: Any = 500, allow_binary: Any = False) -> dict[str, Any]:
    """Make a saved scene open without internet: find every https/omniverse:// asset (MDL, textures, references,
    sublayers) in all its layers; preview (no network) or download them into <scene folder>/offline_assets/ keeping
    the URL's folders, fetch their own dependencies, and rewrite the scene's layers to the local copies (.bak first).
    dry_run=True is read-only and offline."""
    from pxr import Sdf, UsdUtils

    from .file_stage import SceneFileError, resolve_scene_file

    try:
        path = Path(resolve_scene_file(scene))
    except SceneFileError as error:
        return {"ok": False, "error": str(error)}
    try:
        budget = int(float(max_mb) * (1 << 20))
    except (TypeError, ValueError):
        return {"ok": False, "error": "max_mb must be a number"}
    if budget <= 0:
        return {"ok": False, "error": "max_mb must be above 0"}
    pack_root = path.parent / PACK_DIR
    layers, _, _ = UsdUtils.ComputeAllDependencies(Sdf.AssetPath(str(path)))
    uses: dict[str, list[Any]] = {}
    leftovers: set[str] = set()
    for layer in layers:
        if not layer.realPath:
            continue
        stale = _deleted_only(layer)
        leftovers |= stale
        for asset in _asset_paths(layer):
            if _REMOTE.match(asset) and asset not in stale:
                users = uses.setdefault(asset, [])
                if layer not in users:
                    users.append(layer)
    leftovers -= set(uses)
    leftover_note = ({"leftover_deleted_arcs": sorted(leftovers)[:10],
                      "leftover_note": "Written only as 'delete' items (left over after a repoint): not loaded, "
                                       "harmless, not downloaded."} if leftovers else {})
    if not uses:
        return {"ok": True, "dry_run": dry_run is not False, "offline_ready": True, "layers": len(layers),
                "remote": [], **leftover_note,
                "next_step": "Nothing in this scene loads from the internet: it opens offline as is "
                             "(MDL names like OmniPBR.mdl come with the app)."}

    rows, nucleus, unsafe = [], [], []
    for url, users in uses.items():
        if url.lower().startswith("omniverse://"):
            nucleus.append(url)
            continue
        dest = local_copy_path(url, pack_root)
        if dest is None:
            unsafe.append(url)
            continue
        rows.append({"url": url, "local": dest, "have": dest.is_file(), "layers": users})

    blocked = []
    for row in rows:
        for layer in row["layers"]:
            binary = not layer.realPath.lower().endswith(".usda")
            if binary and allow_binary is not True and layer.realPath not in blocked:
                blocked.append(layer.realPath)
    edit_layers = sorted({l.realPath for r in rows for l in r["layers"] if l.realPath not in blocked})

    def shown(row: dict[str, Any]) -> dict[str, Any]:
        return {"url": row["url"], "to": str(row["local"].relative_to(path.parent)).replace("\\", "/"),
                "already_local": row["have"], "used_in": sorted({os.path.basename(l.realPath) for l in row["layers"]})}

    result: dict[str, Any] = {
        "ok": True, "dry_run": dry_run is not False, "offline_ready": False, "layers": len(layers),
        "remote": [shown(r) for r in rows[:40]], "more_remote": max(0, len(rows) - 40),
        "layers_to_rewrite": [os.path.basename(p) for p in edit_layers],
        "pack_folder": str(pack_root), **leftover_note}
    if nucleus:
        result["nucleus_paths"] = nucleus[:20]
        result["nucleus_note"] = ("omniverse:// paths live on a Nucleus server; this tool cannot download them. Copy "
                                  "them with the app (Collect / asset_collect) while online.")
    if unsafe:
        result["skipped_odd_urls"] = unsafe[:10]
    if blocked:
        result["binary_layers_left_alone"] = [os.path.basename(p) for p in blocked]
        result["binary_note"] = ("These binary layers also load internet files. They are left untouched unless you "
                                 "pass allow_binary=True (a .bak is made first). Never use it on a master/converter "
                                 "file you must not change (e.g. nova_master.usd): repoint from a stronger layer.")
    if dry_run is not False:
        need = sum(1 for r in rows if not r["have"])
        result["next_step"] = (
            f"Preview only, no network used. {need} file(s) to download (plus whatever those files need, e.g. an "
            f"MDL's textures), {len(edit_layers)} layer(s) to rewrite. Apply with dry_run=False while online "
            "(downloads from the URLs above only). Afterwards open the scene with Wi-Fi off to confirm.")
        return result

    # ---- apply: download (with dependencies), then rewrite
    downloaded, failed, total = [], [], 0
    queue = [(r["url"], r["local"]) for r in rows]
    done: set[str] = set()
    while queue and len(done) < MAX_FILES:
        url, dest = queue.pop(0)
        if url in done or dest is None:
            continue
        done.add(url)
        try:
            if not dest.is_file():
                total += _fetch(url, dest, budget - total)
                downloaded.append(str(dest.relative_to(path.parent)).replace("\\", "/"))
            for dep in _dependencies_of(dest, url):
                if dep not in done:
                    queue.append((dep, local_copy_path(dep, pack_root)))
        except Exception as error:  # noqa: BLE001 - report each failed file, keep the others
            failed.append({"url": url, "error": f"{type(error).__name__}: {error}"[:200]})
    # downloaded USD files that themselves name https files: point them at their local copies too
    for url in done:
        dest = local_copy_path(url, pack_root)
        if dest and dest.is_file() and dest.suffix.lower() in (".usda", ".usd", ".usdc"):
            layer = Sdf.Layer.FindOrOpen(str(dest))
            if layer is not None and any(_REMOTE.match(a) for a in _asset_paths(layer)):
                _rewrite(layer, pack_root, dest.parent)
                layer.Save()

    have = {r["url"] for r in rows if r["local"].is_file()}
    written, backups = [], []
    for layer_path in edit_layers:
        layer = Sdf.Layer.FindOrOpen(layer_path)
        if layer is None or not layer.permissionToSave:
            continue
        # Always a fresh backup of THIS version: an older .bak (seen 2026-12-10: nova_mat.usda.bak from 29 Nov) is
        # kept, and this one gets a dated name beside it.
        backup = layer_path + ".bak"
        if os.path.exists(backup):
            backup = f"{layer_path}.{time.strftime('%Y%m%d_%H%M%S')}.bak"
        shutil.copy2(layer_path, backup)
        backups.append(os.path.basename(backup))
        changed = _rewrite(layer, pack_root, Path(layer_path).parent, only=have)
        if changed:
            layer.Save()
            written.append({"layer": os.path.basename(layer_path), "paths_changed": changed})
    still = sorted(set(r["url"] for r in rows) - have)
    result.update({
        "dry_run": False, "downloaded": downloaded[:60], "downloaded_count": len(downloaded),
        "downloaded_mb": round(total / (1 << 20), 1), "failed": failed[:20], "rewritten": written, "backups": backups,
        "offline_ready": not still and not nucleus and not blocked and not failed,
        "still_online": still[:20],
        "next_step": ("Done: close and reopen the scene with Wi-Fi off to confirm it opens fast."
                      if not still and not failed else
                      "Some files could not be fetched (see failed / still_online); the scene still needs internet "
                      "for those.")})
    return result


def _rewrite(layer: Any, pack_root: Path, layer_dir: Path, only: set[str] | None = None) -> int:
    from pxr import UsdUtils

    count = 0

    def swap(asset: str) -> str:
        nonlocal count
        if not _REMOTE.match(asset) or (only is not None and asset not in only):
            return asset
        local = local_copy_path(asset, pack_root)
        if local is None or not local.is_file():
            return asset
        count += 1
        return _rel(local, layer_dir)

    UsdUtils.ModifyAssetPaths(layer, swap)
    return count
