"""Two review tools for USD Composer work (BMW: reviewing a colleague's version, checking a showroom's lights).

scene_compare(file_a, file_b): what changed between two versions of a scene AFTER composition (what you see in
Composer), not line by line in one layer: prims added / removed / moved or renamed, values that changed,
material bindings, variant selections, visibility / active, and how far things moved in the world (metres), plus
stage-level changes (upAxis, metersPerUnit, defaultPrim, sublayers). file_diff_explain compares ONE layer's text;
this compares the composed scenes, so a change made in any sublayer or referenced file shows up too.

light_check(stage): every light in the scene with its effective brightness (intensity x 2^exposure), size in
metres, colour temperature and plain findings: no lights at all, lights switched off (intensity 0, invisible or
inactive), a scene with no dome (no environment reflections on car paint), the same light twice, brightness
spread over 1000x, non-uniform scale on a light, a distant light with a huge angle, lights scaled by
metersPerUnit (a cm scene with a 1-unit sphere light = a 1 cm bulb). Read-only.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

MAX_PRIMS = 60000
MAX_LINES = 40
TOL = 1e-5
SKIP_ATTRS = ("extent",)          # derived from points; changes with any geometry edit and says nothing new


USD_EXT = (".usd", ".usda", ".usdc", ".usdz")


def _open(path: str):
    """Open a scene. A backup with another extension (Factory.usd.bak) is read into memory with its relative
    paths made absolute against its own folder, so its references and sublayers still resolve. Nothing is written
    next to the user's files (one temporary copy in %TEMP%, removed at once)."""
    import tempfile
    from pxr import Sdf, Usd, UsdUtils
    p = Path(os.path.expanduser(path))
    if not p.is_file():
        raise FileNotFoundError(str(p))
    if p.suffix.lower() in USD_EXT:
        return Usd.Stage.Open(str(p), Usd.Stage.LoadAll)
    head = p.read_bytes()[:16]
    ext = ".usdc" if head.startswith(b"PXR-USDC") else ".usda"
    if not head.startswith((b"PXR-USDC", b"#usda")):
        raise ValueError(f"{p.name} is not a USD file (no #usda or PXR-USDC header)")
    fd, tmp = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(p.read_bytes())
        copy = Sdf.Layer.OpenAsAnonymous(tmp)
        layer = Sdf.Layer.CreateAnonymous(p.name + ".usda")
        layer.TransferContent(copy)
    finally:
        os.remove(tmp)
    folder = p.parent

    def absolute(asset: str) -> str:
        if not asset or "://" in asset or os.path.isabs(asset) or not asset.startswith("."):
            return asset
        return str((folder / asset).resolve()).replace("\\", "/")
    UsdUtils.ModifyAssetPaths(layer, absolute)
    return Usd.Stage.Open(layer, Usd.Stage.LoadAll)


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    try:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) <= TOL * max(1.0, abs(a), abs(b))
        if hasattr(a, "__len__") and hasattr(b, "__len__") and not isinstance(a, str):
            if len(a) != len(b):
                return False
            if len(a) > 2000:                       # big arrays (points): compare a fingerprint
                return str(a[:50]) == str(b[:50]) and str(a[-50:]) == str(b[-50:])
            return all(_same(x, y) for x, y in zip(a, b))
    except TypeError:
        pass
    return a == b


def _short(v: Any, n: int = 60) -> str:
    s = str(v)
    if hasattr(v, "__len__") and not isinstance(v, str) and len(v) > 6:
        s = f"[{len(v)} values]"
    return s if len(s) <= n else s[:n - 3] + "..."


def _snapshot(stage, root: str | None) -> dict[str, dict]:
    from pxr import Usd, UsdGeom, UsdShade
    start = stage.GetPrimAtPath(root) if root else stage.GetPseudoRoot()
    if not start or not start.IsValid():
        raise ValueError(f"no prim {root}")
    cache = UsdGeom.XformCache()
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 0.01
    out: dict[str, dict] = {}
    for prim in Usd.PrimRange(start, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)):
        if prim.IsPseudoRoot():
            continue
        if len(out) >= MAX_PRIMS:
            break
        info: dict[str, Any] = {"type": prim.GetTypeName(), "active": prim.IsActive(), "name": prim.GetName(),
                                "instanceable": prim.IsInstance()}
        if prim.IsActive():
            attrs = {}
            for attr in prim.GetAttributes():
                if attr.GetName() in SKIP_ATTRS or not attr.HasAuthoredValue():
                    continue
                if attr.GetNumTimeSamples() > 0:
                    attrs[attr.GetName()] = ("animated", attr.GetNumTimeSamples())
                else:
                    try:
                        attrs[attr.GetName()] = attr.Get()
                    except (UnicodeDecodeError, RuntimeError):
                        attrs[attr.GetName()] = "(unreadable)"
            info["attrs"] = attrs
            binding = UsdShade.MaterialBindingAPI(prim).GetDirectBindingRel()
            if binding and binding.GetTargets():
                info["material"] = str(binding.GetTargets()[0])
            vsets = prim.GetVariantSets()
            info["variants"] = {n: vsets.GetVariantSelection(n) for n in vsets.GetNames()}
            if prim.IsA(UsdGeom.Xformable):
                t = cache.GetLocalToWorldTransform(prim).ExtractTranslation()
                info["world_m"] = tuple(round(c * mpu, 4) for c in t)
        out[str(prim.GetPath())] = info
    return out


def _stage_facts(stage) -> dict:
    from pxr import UsdGeom
    layer = stage.GetRootLayer()
    subs = []
    for s in layer.subLayerPaths:
        full = s if (os.path.isabs(s) or "://" in s) else layer.ComputeAbsolutePath(s)
        subs.append(os.path.normpath(full) if "://" not in full else full)
    return {"upAxis": UsdGeom.GetStageUpAxis(stage), "metersPerUnit": UsdGeom.GetStageMetersPerUnit(stage),
            "defaultPrim": layer.defaultPrim, "subLayers": subs,
            "timeCodesPerSecond": stage.GetTimeCodesPerSecond()}


def scene_compare(file_a: str, file_b: str, root: str | None = None, max_lines: int = MAX_LINES) -> dict:
    """Read-only: compare two saved scenes as composed (A = before, B = after)."""
    try:
        sa, sb = _open(file_a), _open(file_b)
        a, b = _snapshot(sa, root), _snapshot(sb, root)
    except (FileNotFoundError, ValueError) as exc:
        return {"ok": False, "error": f"cannot open: {exc}"}
    lines: list[str] = []
    fa, fb = _stage_facts(sa), _stage_facts(sb)
    for key in fa:
        if fa[key] == fb[key]:
            continue
        if key == "subLayers":
            name = lambda s: os.path.basename(s)  # noqa: E731
            low_a, low_b = {s.lower() for s in fa[key]}, {s.lower() for s in fb[key]}
            new = [name(s) for s in fb[key] if s.lower() not in low_a]
            gone = [name(s) for s in fa[key] if s.lower() not in low_b]
            if new:
                lines.append("stage: sublayers added: " + ", ".join(new))
            if gone:
                lines.append("stage: sublayers removed: " + ", ".join(gone))
            if not new and not gone:
                lines.append("stage: sublayer ORDER changed (strength order): " + " > ".join(name(s) for s in fb[key]))
        else:
            lines.append(f"stage {key}: {fa[key]} -> {fb[key]}")
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    # moved / renamed: a removed prim and an added prim with the same name + type (or same type + parent)
    moved = []
    by_name = {}
    for p in added:
        by_name.setdefault((b[p]["name"], b[p]["type"]), []).append(p)
    for p in list(removed):
        cand = by_name.get((a[p]["name"], a[p]["type"]))
        if cand:
            q = cand.pop(0)
            moved.append((p, q))
    moved_from = {p for p, _ in moved}
    moved_to = {q for _, q in moved}
    added = [p for p in added if p not in moved_to and not any(p.startswith(q + "/") for q in moved_to)]
    removed = [p for p in removed if p not in moved_from and not any(p.startswith(m + "/") for m in moved_from)]
    top = lambda paths: [p for p in paths if not any(p.startswith(q + "/") for q in paths if q != p)]  # noqa: E731
    for p in top(added)[:max_lines]:
        n = sum(1 for q in added if q.startswith(p + "/"))
        lines.append(f"added {b[p]['type'] or 'prim'} {p}" + (f" (+{n} inside)" if n else ""))
    for p in top(removed)[:max_lines]:
        n = sum(1 for q in removed if q.startswith(p + "/"))
        lines.append(f"removed {a[p]['type'] or 'prim'} {p}" + (f" (+{n} inside)" if n else ""))
    for p, q in moved[:max_lines]:
        lines.append(f"moved/renamed in the hierarchy: {p} -> {q}")
    changed_prims = 0
    changes: list[tuple[str, str, str]] = []     # (prim, what, from -> to)
    move_lines = []
    app_view = 0
    for p in sorted(set(a) & set(b)):
        x, y = a[p], b[p]
        mine: list[tuple[str, str]] = []
        if x["active"] != y["active"]:
            mine.append(("active", "on -> off (deactivated)" if x["active"] else "off -> on (activated)"))
        if x.get("instanceable") != y.get("instanceable"):
            mine.append(("instanceable", f"{x.get('instanceable')} -> {y.get('instanceable')}"))
        if x["type"] != y["type"]:
            mine.append(("type", f"{x['type'] or '(none)'} -> {y['type'] or '(none)'}"))
        if x.get("material") != y.get("material"):
            mine.append(("material", f"{x.get('material') or '(none)'} -> {y.get('material') or '(none)'}"))
        for vs in sorted(set(x.get("variants", {})) | set(y.get("variants", {}))):
            va, vb = x.get("variants", {}).get(vs), y.get("variants", {}).get(vs)
            if va != vb:
                mine.append((f"variant {vs}", f"{va or '(none)'} -> {vb or '(none)'}"))
        xa, ya = x.get("attrs", {}), y.get("attrs", {})
        for name in sorted(set(xa) | set(ya)):
            if name.startswith("xformOp") or name == "xformOpOrder":
                continue
            va, vb = xa.get(name), ya.get(name)
            if not _same(va, vb):
                mine.append((name, f"{_short(va) if name in xa else '(not set)'} -> "
                                   f"{_short(vb) if name in ya else '(not set)'}"))
        wa, wb = x.get("world_m"), y.get("world_m")
        if wa and wb:
            d = math.dist(wa, wb)
            parent_moved = False
            parent = p.rsplit("/", 1)[0]
            if parent in a and parent in b and a[parent].get("world_m") and b[parent].get("world_m"):
                parent_moved = math.dist(a[parent]["world_m"], b[parent]["world_m"]) > 1e-4
            if d > 1e-4 and not parent_moved:
                move_lines.append((d, f"{p}: moved {d:.3f} m in the world ({wa} -> {wb} m)"))
            elif any(n.startswith("xformOp") for n in set(xa) | set(ya) if not _same(xa.get(n), ya.get(n))) and d <= 1e-4:
                mine.append(("transform", "rotation/scale changed, position the same"))
        if not mine:
            continue
        if _app_view(p):
            app_view += len(mine)
            continue
        changed_prims += 1
        changes.extend((p, what, change) for what, change in mine)
    value_lines = _group_changes(changes)
    became = [p for p in set(a) & set(b) if b[p].get("instanceable") and not a[p].get("instanceable")]
    inside = lambda q: any(q.startswith(r + "/") for r in became)  # noqa: E731
    hit = {q for q, _, _ in changes if inside(q)} | {m.split(":")[0] for _, m in move_lines if inside(m.split(":")[0])}
    if hit:
        lines.append(f"NOTE: {len(hit)} changed prims sit INSIDE prims that became instanceable: an instance shows its "
                     "shared prototype, so edits made on the children before (moves, materials) are ignored now. "
                     "Edit the prototype's source asset, or use instance_edit_help.")
    if app_view:
        lines.append(f"app view only: {app_view} changes to Composer's own camera / render settings "
                     "(/OmniverseKit_*, /Render): the viewport, not your scene")
    move_lines.sort(reverse=True)
    lines.extend(value_lines[:max_lines])
    lines.extend(m for _, m in move_lines[:max_lines])
    total = len(added) + len(removed) + len(moved) + changed_prims + len(move_lines)
    return {"ok": True, "a": str(Path(file_a).expanduser()), "b": str(Path(file_b).expanduser()),
            "prims_a": len(a), "prims_b": len(b), "added": len(added), "removed": len(removed), "moved": len(moved),
            "prims_with_changed_values": changed_prims, "prims_moved_in_world": len(move_lines),
            "capped": len(a) >= MAX_PRIMS or len(b) >= MAX_PRIMS, "lines": lines,
            "app_view_changes": app_view,
            "more_lines": max(0, len(value_lines) - max_lines) + max(0, len(move_lines) - max_lines),
            "plain": ("The two scenes look the same after composition." if not total and not lines else
                      f"{len(added)} added, {len(removed)} removed, {len(moved)} moved/renamed, {changed_prims} "
                      f"prims with changed values, {len(move_lines)} moved in the world (A = before, B = after).")}


def _app_view(path: str) -> bool:
    return path.startswith(("/OmniverseKit_", "/Render"))


def _common_parent(paths: list[str]) -> str:
    parts = [p.split("/") for p in paths]
    common = []
    for level in zip(*parts):
        if len(set(level)) != 1:
            break
        common.append(level[0])
    return "/".join(common) or "/"


def _group_changes(changes: list[tuple[str, str, str]], many: int = 4) -> list[str]:
    """One line per change, but the same kind of change on many prims becomes one line with a count."""
    by_what: dict[str, list[tuple[str, str]]] = {}
    for prim, what, change in changes:
        by_what.setdefault(what, []).append((prim, change))
    lines = []
    for what, items in by_what.items():
        if len(items) < many:
            lines.extend(f"{prim}: {what} {change}" for prim, change in items)
            continue
        values = {c for _, c in items}
        prims = [p for p, _ in items]
        where = _common_parent(prims)
        if len(values) == 1:
            lines.append(f"{len(items)} prims under {where}: {what} {next(iter(values))}")
        else:
            lines.append(f"{len(items)} prims under {where}: {what} changed (e.g. {items[0][0]}: {items[0][1]})")
    return lines


# ---------------------------------------------------------------- lights
LIGHT_TYPES = ("DistantLight", "DomeLight", "DomeLight_1", "SphereLight", "RectLight", "DiskLight",
               "CylinderLight", "PortalLight", "GeometryLight")


def _get(prim, *names, default=None):
    """First AUTHORED value under any of the names (an old-style `intensity = 300000` beats the schema fallback of
    `inputs:intensity`), then the first fallback."""
    attrs = [prim.GetAttribute(n) for n in names]
    for a in attrs:
        if a and a.HasAuthoredValue():
            return a.Get()
    for a in attrs:
        if a and a.HasValue():
            return a.Get()
    return default


def light_check(stage: Any, root: str | None = None) -> dict:
    """Read-only lighting audit of the composed stage (or under root)."""
    from pxr import Usd, UsdGeom
    start = stage.GetPrimAtPath(root) if root else stage.GetPseudoRoot()
    if not start or not start.IsValid():
        return {"ok": False, "error": f"no prim {root}"}
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 0.01
    cache = UsdGeom.XformCache()
    rows, findings = [], []
    legacy_lights: list[str] = []
    seen: dict[tuple, str] = {}
    for prim in Usd.PrimRange(start, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)):
        kind = prim.GetTypeName()
        if kind not in LIGHT_TYPES and not (kind.endswith("Light") and prim.HasAPI("LightAPI")):
            continue
        path = str(prim.GetPath())
        if not prim.IsActive():
            # USD composes no properties on an inactive prim: report it without (fallback) numbers
            rows.append({"path": path, "type": kind, "on": False, "inactive": True})
            findings.append({"code": "light_off", "severity": "info", "path": path,
                             "what": "inactive (active = false): it adds no light"})
            continue
        legacy = [n for n in ("intensity", "exposure", "radius", "width", "height", "angle", "color")
                  if prim.GetAttribute(n) and prim.GetAttribute(n).HasAuthoredValue()]
        if legacy:
            legacy_lights.append(path)
        intensity = float(_get(prim, "inputs:intensity", "intensity", default=1.0))
        exposure = float(_get(prim, "inputs:exposure", "exposure", default=0.0))
        effective = intensity * 2 ** exposure
        visible = UsdGeom.Imageable(prim).ComputeVisibility() != UsdGeom.Tokens.invisible
        world = cache.GetLocalToWorldTransform(prim)
        sx, sy, sz = (world.GetRow3(i).GetLength() for i in range(3))
        row = {"path": path, "type": kind, "intensity": intensity, "exposure": exposure,
               "effective": round(effective, 3), "on": visible and effective > 0}
        if _get(prim, "inputs:enableColorTemperature", "enableColorTemperature", default=False):
            row["color_temperature_k"] = _get(prim, "inputs:colorTemperature", "colorTemperature")
        if kind == "SphereLight":
            row["radius_m"] = round(float(_get(prim, "inputs:radius", "radius", default=0.5)) * sx * mpu, 4)
        elif kind == "RectLight":
            row["size_m"] = [round(float(_get(prim, "inputs:width", "width", default=1.0)) * sx * mpu, 3),
                             round(float(_get(prim, "inputs:height", "height", default=1.0)) * sy * mpu, 3)]
        elif kind == "DiskLight":
            row["radius_m"] = round(float(_get(prim, "inputs:radius", "radius", default=0.5)) * sx * mpu, 4)
        elif kind == "DistantLight":
            row["angle_deg"] = float(_get(prim, "inputs:angle", "angle", default=0.53))
        elif kind.startswith("DomeLight"):
            tex = _get(prim, "inputs:texture:file", "texture:file")
            row["texture"] = getattr(tex, "path", None) or None
        rows.append(row)
        if not visible:
            findings.append({"code": "light_off", "severity": "info", "path": path,
                             "what": "invisible: it adds no light"})
        elif effective <= 0:
            findings.append({"code": "light_zero", "severity": "warning", "path": path,
                             "what": f"intensity {intensity} x 2^{exposure} = 0: it is switched off by its value",
                             "fix": "raise inputs:intensity (or delete the light)"})
        if max(sx, sy, sz) > 0 and max(sx, sy, sz) / max(min(sx, sy, sz), 1e-9) > 1.01 and kind != "DistantLight":
            findings.append({"code": "light_nonuniform_scale", "severity": "warning", "path": path,
                             "what": f"non-uniform scale ({sx:.3g}, {sy:.3g}, {sz:.3g}) on a light",
                             "fix": "scale the light's own size (radius/width/height) instead of its transform"})
        if kind == "DistantLight" and row["angle_deg"] > 10:
            findings.append({"code": "distant_angle_large", "severity": "info", "path": path,
                             "what": f"angle {row['angle_deg']} deg: very soft, blurry shadows (the sun is ~0.53 deg)"})
        if kind in ("SphereLight", "DiskLight") and row["radius_m"] < 0.005 and visible:
            findings.append({"code": "light_tiny", "severity": "info", "path": path,
                             "what": f"radius {row['radius_m'] * 1000:.1f} mm: a point-like bulb, hard shadows and "
                                     f"bright specks on car paint (metersPerUnit {mpu}: radius in scene units)"})
        key = (kind, tuple(round(v, 3) for v in world.ExtractTranslation()), round(effective, 3))
        if key in seen and visible:
            findings.append({"code": "light_duplicate", "severity": "warning", "path": path,
                             "what": f"same type, place and brightness as {seen[key]}: double the light",
                             "fix": "delete one (often a copy-paste or a light inside a referenced asset too)"})
        seen.setdefault(key, path)
    lit = [r for r in rows if r["on"]]
    if legacy_lights:
        findings.append({"code": "light_legacy_names", "severity": "info", "paths": legacy_lights[:10],
                         "what": f"{len(legacy_lights)} light(s) use the old pre-2021 names (intensity, radius ...) "
                                 "instead of UsdLux's inputs:intensity, inputs:radius: other apps and newer readers "
                                 "may ignore them",
                         "fix": "re-author as inputs:* (the values are read here from either name)"})
    if not rows:
        findings.append({"code": "no_lights", "severity": "warning",
                         "what": "the scene has no lights: Composer shows its own default light only in the app; "
                                 "a render or another app sees black",
                         "fix": "add a DomeLight (environment) + a DistantLight or a lighting rig (scene_lighting_rig)"})
    elif not any(r["type"].startswith("DomeLight") and r["on"] for r in rows):
        findings.append({"code": "no_dome", "severity": "info",
                         "what": "no DomeLight: shiny surfaces (car paint, glass, chrome) have nothing to reflect",
                         "fix": "add a DomeLight with an HDRI (scene_lighting_rig preset='hdri' or 'showroom')"})
    nonzero = [r["effective"] for r in lit if r["effective"] > 0 and not r["type"].startswith("DomeLight")
               and r["type"] != "DistantLight"]
    if len(nonzero) >= 2 and max(nonzero) / min(nonzero) > 1000:
        findings.append({"code": "brightness_spread", "severity": "info",
                         "what": f"area lights differ {max(nonzero) / min(nonzero):.0f}x in brightness: the weak ones "
                                 "are invisible next to the strong ones (or the strong ones blow out)"})
    return {"ok": True, "lights": len(rows), "on": len(lit), "meters_per_unit": mpu, "rows": rows[:60],
            "findings": findings,
            "plain": (f"{len(rows)} lights ({len(lit)} on)" + (f"; {len(findings)} finding(s): "
                      + ", ".join(sorted({f['code'] for f in findings})) if findings else "; no problems found"))}
