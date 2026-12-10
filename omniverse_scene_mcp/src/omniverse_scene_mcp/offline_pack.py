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
# NVIDIA's content bucket gets a short folder name: its 56-character host name pushed deep texture paths past
# Windows' 260-character limit (seen 2026-12-10 in the course Factory: dirt_slight4.jpg could not be written).
NV_FOLDER = "nv"
NV_HOST = "omniverse-content-production.s3.us-west-2.amazonaws.com"
_NV_HOSTS = {NV_HOST, "omniverse-content-production.s3-us-west-2.amazonaws.com"}
# NVIDIA's SimReady assets on Hugging Face: "huggingface.co/datasets/nvidia/simready-assets/resolve/<40-char rev>"
# is 95 characters before the asset's own path; it becomes "hf/<rev>" (seen 2026-12-10: the course playroom).
HF_FOLDER = "hf"
HF_HOST = "huggingface.co"
_HF_PREFIX = ["datasets", "nvidia", "simready-assets", "resolve"]
_SKIP_DEPS = ("/.thumbs/",)  # MDL thumbnail annotations: browser pictures, never rendered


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
    if clean[0] == HF_HOST and clean[1:5] == _HF_PREFIX and len(clean) > 5:
        clean = [HF_FOLDER, *clean[5:]]
    return clean


def local_copy_path(url: str, pack_root: Path) -> Path | None:
    """Where a URL's copy lives: <pack>/<host folder>/<URL path>. An older copy under the full host name is reused."""
    parts = _safe_parts(url)
    if not parts:
        return None
    legacy = pack_root.joinpath(*parts)
    if parts[0] in _NV_HOSTS:
        short = pack_root.joinpath(NV_FOLDER, *parts[1:])
        return legacy if legacy.is_file() and not short.is_file() else short
    return legacy


def _url_of(local: Path, pack_root: Path) -> str | None:
    """Back from a file in the pack to its URL (the folder under the pack is the host, 'nv' = NVIDIA's bucket)."""
    try:
        parts = local.relative_to(pack_root).parts
    except ValueError:
        return None
    if len(parts) < 2:
        return None
    host = NV_HOST if parts[0] == NV_FOLDER else parts[0]
    rest = list(parts[1:])
    if parts[0] == HF_FOLDER:
        host, rest = HF_HOST, [*_HF_PREFIX, *rest]
    return "https://" + host + "/" + "/".join(urllib.parse.quote(p) for p in rest)


def _dep_dest(parent_url: str, parent_dest: Path, dep_url: str, pack_root: Path) -> Path | None:
    """A dependency goes into the SAME folder tree as the file that needs it, so its relative path keeps working."""
    parent, dep = _safe_parts(parent_url), _safe_parts(dep_url)
    if not parent or not dep:
        return None
    if parent[0] == dep[0] or {parent[0], dep[0]} <= _NV_HOSTS:
        tree = parent_dest.parents[len(parent) - 2]
        return tree.joinpath(*dep[1:])
    return local_copy_path(dep_url, pack_root)


def _long(path: Path) -> str:
    """Windows long-path form for writing (a safety net past 260 characters)."""
    text = str(path.resolve())
    return "\\\\?\\" + text if os.name == "nt" and len(text) > 240 and not text.startswith("\\\\?\\") else text


def _fetch(url: str, dest: Path, max_bytes: int) -> int:
    """Download one https file to dest (via a .part file). Returns its size. Tests replace this function."""
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("only http(s) can be downloaded")
    os.makedirs(_long(dest.parent), exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "omniverse-scene-mcp offline_pack"})
    with urllib.request.urlopen(request, timeout=60) as response, open(_long(part), "wb") as out:  # noqa: S310
        while True:
            block = response.read(1 << 16)
            if not block:
                break
            size += len(block)
            if size > max_bytes:
                raise ValueError(f"larger than the size left in the budget ({max_bytes // (1 << 20)} MB)")
            out.write(block)
    os.replace(_long(part), _long(dest))
    return size


def _incomplete(pack_root: Path) -> list[tuple[str, Path]]:
    """Files already in the pack whose own dependencies are missing (an earlier run stopped or failed)."""
    out: list[tuple[str, Path]] = []
    if not pack_root.is_dir():
        return out
    for folder, _dirs, files in os.walk(pack_root):
        for name in files:
            local = Path(folder) / name
            if local.suffix.lower() not in (".mdl", ".usda", ".usd", ".usdc"):
                continue
            url = _url_of(local, pack_root)
            if not url:
                continue
            for dep in _dependencies_of(local, url):
                dest = _dep_dest(url, local, dep, pack_root)
                if dest is not None and not dest.is_file() and (dep, dest) not in out:
                    out.append((dep, dest))
    return out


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
    return [u for u in dict.fromkeys(out) if u.lower().startswith(("http://", "https://"))
            and not any(skip in u for skip in _SKIP_DEPS)]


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
    incomplete = _incomplete(pack_root)
    if not uses and not incomplete:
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
    if incomplete:
        result["pack_incomplete"] = [u for u, _ in incomplete[:20]]
        result["pack_incomplete_note"] = (f"{len(incomplete)} file(s) needed by copies already in the pack are not "
                                          "there yet (an earlier run failed or stopped); dry_run=False fetches them.")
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
        need = sum(1 for r in rows if not r["have"]) + len(incomplete)
        result["next_step"] = (
            f"Preview only, no network used. {need} file(s) to download (plus whatever those files need, e.g. an "
            f"MDL's textures), {len(edit_layers)} layer(s) to rewrite. Apply with dry_run=False while online "
            "(downloads from the URLs above only). Afterwards open the scene with Wi-Fi off to confirm.")
        return result

    # ---- apply: download (with dependencies), then rewrite
    downloaded, failed, total = [], [], 0
    queue = [(r["url"], r["local"]) for r in rows] + incomplete
    done: dict[str, Path] = {}
    while queue and len(done) < MAX_FILES:
        url, dest = queue.pop(0)
        if url in done or dest is None:
            continue
        done[url] = dest
        try:
            if not dest.is_file():
                total += _fetch(url, dest, budget - total)
                downloaded.append(str(dest.relative_to(path.parent)).replace("\\", "/"))
            for dep in _dependencies_of(dest, url):
                if dep not in done:
                    queue.append((dep, _dep_dest(url, dest, dep, pack_root)))
        except Exception as error:  # noqa: BLE001 - report each failed file, keep the others
            failed.append({"url": url, "error": f"{type(error).__name__}: {error}"[:200]})
    # downloaded USD files that themselves name https files: point them at their local copies too
    for url, dest in done.items():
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
        from .missing_files import backup_file

        changed = _rewrite(layer, pack_root, Path(layer_path).parent, only=have)
        if changed:
            backups.append(os.path.basename(backup_file(layer_path)))  # the file on disk is still the old version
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
