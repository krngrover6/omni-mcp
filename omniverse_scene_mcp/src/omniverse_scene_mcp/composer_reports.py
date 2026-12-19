"""Composer-focused read-only reports: what Composer saved in the file, the cameras, and transform problems.

composer_file_info: the stage labels (units, up axis, time) plus what USD Composer itself writes into the root
    layer's customLayerData: saved viewport cameras (cameraSettings), which layer was the authoring layer and which
    were muted/locked (omni_layer), and RTX render settings (renderSettings). Each in plain words, with traps:
    an authoring layer that is an absolute path (breaks on another PC), muted layers saved in the file, a bound
    camera that does not exist.
camera_report: every camera: lens, field of view in degrees, clipping range in metres, depth of field on/off,
    where it stands and looks; traps: near clip so big that close parts vanish, far clip shorter than the scene.
transform_audit: mirrored (negative) scales, ops listed in xformOpOrder but not authored (and authored ops that
    are ignored because they are not listed), resetXformStack, pivot pairs missing their !invert!, non-uniform
    scale above rotated children (shear), parts very far from the origin (float precision), tiny/huge scales.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    Gf = Sdf = Usd = UsdGeom = None

KIT_CAMERAS = ("/OmniverseKit_Persp", "/OmniverseKit_Front", "/OmniverseKit_Top", "/OmniverseKit_Right")
_RENDER_KEYS = {
    "rtx:rendermode": "renderer mode (RaytracedLighting = RTX Real-Time, PathTracing = RTX Interactive)",
    "rtx:pathtracing:spp": "path tracing samples per pixel per frame",
    "rtx:pathtracing:totalSpp": "path tracing total samples before it stops refining",
    "rtx:post:aa:op": "anti-aliasing method",
    "rtx:directLighting:sampledLighting:enabled": "sampled direct lighting (many lights)",
    "rtx:sceneDb:ambientLightIntensity": "ambient light added everywhere",
    "rtx:raytracing:fractionalCutoutOpacity": "fractional cutout opacity",
    "rtx:post:tonemap:op": "tone mapping",
}


def _units_name(mpu: float) -> str:
    return {1.0: "metres", 0.01: "centimetres", 0.001: "millimetres", 0.0254: "inches"}.get(round(mpu, 6),
                                                                                            f"{mpu} m per unit")


def composer_file_info(stage: Any) -> dict[str, Any]:
    """What this file says about itself: units, up axis, time range, defaultPrim, and the settings USD Composer
    saved in it (viewport cameras, authoring/muted/locked layers, RTX render settings), each explained, with traps.
    Read-only."""
    root = stage.GetRootLayer()
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    data = dict(root.customLayerData or {})
    findings: list[str] = []
    labels = {
        "up_axis": UsdGeom.GetStageUpAxis(stage),
        "meters_per_unit": mpu, "units": _units_name(mpu),
        "units_written": root.HasMetersPerUnit() if hasattr(root, "HasMetersPerUnit") else None,
        "default_prim": root.defaultPrim or None,
        "time": {"start": stage.GetStartTimeCode(), "end": stage.GetEndTimeCode(),
                 "time_codes_per_second": stage.GetTimeCodesPerSecond(),
                 "frames_per_second": stage.GetFramesPerSecond()},
    }
    if not stage.HasAuthoredMetadata("metersPerUnit"):
        findings.append("metersPerUnit is not written: USD falls back to 0.01 (centimetres). Write it so every "
                        "app agrees.")
    if not stage.HasAuthoredMetadata("upAxis"):
        findings.append("upAxis is not written: the fallback is Y. Composer and Isaac often expect Z.")
    if not root.defaultPrim:
        findings.append("No defaultPrim: a reference to this file without a prim path brings in nothing.")
    elif not stage.GetPrimAtPath("/" + root.defaultPrim):
        findings.append(f"defaultPrim says {root.defaultPrim!r} but there is no such top prim.")
    out: dict[str, Any] = {"ok": True, "read_only": True, "file": root.identifier, "labels": labels}

    cam = data.get("cameraSettings")
    if isinstance(cam, dict):
        bound = cam.get("boundCamera")
        views = {k: {kk: (list(vv) if hasattr(vv, "__len__") and not isinstance(vv, str) else vv)
                     for kk, vv in v.items()} for k, v in cam.items() if isinstance(v, dict)}
        out["viewport_cameras"] = {
            "bound_camera": bound, "saved_views": views,
            "plain": "Where Composer's viewport cameras were when the file was saved. The viewport opens there; it "
                     "is not a camera prim and changes nothing in the scene."}
        if bound and bound not in KIT_CAMERAS and not stage.GetPrimAtPath(str(bound)):
            findings.append(f"The viewport was looking through {bound}, which no longer exists: Composer falls "
                            "back to Perspective.")
    omni = data.get("omni_layer")
    if isinstance(omni, dict):
        auth = omni.get("authoring_layer")
        muted = [k for k, v in dict(omni.get("muteness") or {}).items() if v]
        locked = [k for k, v in dict(omni.get("locked") or {}).items() if v]
        out["layer_state"] = {
            "authoring_layer": auth, "muted": muted, "locked": locked,
            "plain": "Composer remembers which layer had the pen (authoring layer), and which layers had the eye "
                     "closed (muted) or were locked, so they come back that way when you reopen."}
        # a Windows drive path (C:/...) saved on the laptop is a full path too, also when read on Linux
        if auth and (os.path.isabs(str(auth)) or re.match(r"^[A-Za-z]:[\\/]", str(auth))):
            if not os.path.exists(str(auth)):
                findings.append(f"The saved authoring layer {auth} does not exist on this PC: Composer will put "
                                "the pen on the root layer instead.")
        if auth and os.path.isabs(str(auth)) and os.path.exists(str(auth)):
            out["layer_state"]["note"] = ("Composer saves the pen's layer as a full C:/ path: in another folder or "
                                          "on another PC it is not found and the pen starts on the root layer. "
                                          "Harmless, but check the pen before editing.")
        if muted:
            findings.append(f"{len(muted)} layer(s) open MUTED next time ({', '.join(os.path.basename(m) for m in muted[:4])}): "
                            "their edits will not show until you open the eye in the Layer panel.")
        if locked:
            findings.append(f"{len(locked)} layer(s) are locked: you cannot write to them until unlocked.")
    rs = data.get("renderSettings")
    if isinstance(rs, dict):
        known = {k: {"value": (list(v) if isinstance(v, (list, tuple)) else v), "means": _RENDER_KEYS[k]}
                 for k, v in rs.items() if k in _RENDER_KEYS}
        keys = sorted(rs)
        out["render_settings"] = {
            "count": len(rs), "explained": known, "keys": keys[:25],
            "plain": f"{len(rs)} RTX setting(s) Composer saved with the file (Render Settings window). They change "
                     "how the viewport renders, not the scene's data."}
    other = sorted(k for k in data if k not in ("cameraSettings", "omni_layer", "renderSettings"))
    if other:
        out["other_custom_layer_data"] = other
    out["sublayers"] = list(root.subLayerPaths)
    abs_subs = [p for p in root.subLayerPaths if os.path.isabs(p) or ":" in p[:3]]
    if abs_subs:
        findings.append(f"{len(abs_subs)} sublayer path(s) are absolute: they break when the folder moves "
                        "(asset_paths_fix can make them relative).")
    out["findings"] = findings
    out["plain"] = (f"{os.path.basename(root.realPath or root.identifier)}: {_units_name(mpu)}, "
                    f"{labels['up_axis']} up, defaultPrim {labels['default_prim'] or 'none'}; "
                    + (f"{len(findings)} thing(s) to check." if findings else "nothing to fix."))
    return out


def _scene_box(stage: Any) -> Any:
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render], True)
    root = stage.GetDefaultPrim() or stage.GetPseudoRoot()
    return cache.ComputeWorldBound(root).ComputeAlignedRange()


def camera_report(stage: Any, include_kit: Any = False) -> dict[str, Any]:
    """Every camera prim: focal length, field of view (degrees), clipping range (m), depth of field, position and
    look direction, plus traps (near clip that hides close parts, far clip shorter than the scene, aspect ratio
    that does not match 16:9 renders). include_kit=True adds Composer's built-in viewport cameras. Read-only."""
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    box = _scene_box(stage)
    diag = 0.0 if box.IsEmpty() else box.GetSize().GetLength()
    cams = []
    for prim in stage.TraverseAll():
        if not prim.IsA(UsdGeom.Camera):
            continue
        path = str(prim.GetPath())
        if not include_kit and (path in KIT_CAMERAS or path.startswith("/OmniverseKit")):
            continue
        cam = UsdGeom.Camera(prim)
        gf = cam.GetCamera(Usd.TimeCode.Default())
        f = gf.focalLength
        ha, va = gf.horizontalAperture, gf.verticalAperture
        hfov = math.degrees(2 * math.atan(ha / (2 * f))) if f > 0 else None
        vfov = math.degrees(2 * math.atan(va / (2 * f))) if f > 0 else None
        near, far = gf.clippingRange.min, gf.clippingRange.max
        xf = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        pos = xf.ExtractTranslation()
        look = xf.TransformDir(Gf.Vec3d(0, 0, -1)).GetNormalized()
        row: dict[str, Any] = {
            "path": path, "projection": str(gf.projection).rsplit(".", 1)[-1].lower(),
            "focal_length": round(f, 3), "aperture": [round(ha, 3), round(va, 3)],
            "fov_deg": [round(hfov, 1) if hfov else None, round(vfov, 1) if vfov else None],
            "aspect": round(ha / va, 3) if va else None,
            "clipping_m": [round(near * mpu, 4), round(far * mpu, 2)],
            "depth_of_field": bool(gf.fStop and gf.fStop > 0),
            "position": [round(v, 3) for v in pos], "looks_toward": [round(v, 3) for v in look],
            "animated": any(a.GetNumTimeSamples() > 1 for a in prim.GetAttributes())
            or any(o.GetAttr().GetNumTimeSamples() > 1 for o in UsdGeom.Xformable(prim).GetOrderedXformOps()),
            "notes": [],
        }
        if row["depth_of_field"]:
            row["focus_distance_m"] = round(gf.focusDistance * mpu, 3)
            row["f_stop"] = gf.fStop
        if near * mpu > 0.5:
            row["notes"].append(f"Near clip {near * mpu:.2f} m: anything closer than that is cut away.")
        if diag and far < diag:
            row["notes"].append(f"Far clip {far * mpu:.1f} m is shorter than the scene ({diag * mpu:.1f} m "
                                "corner to corner): distant parts can disappear.")
        if hfov:
            # Kit keeps the horizontal field of view and fits the height to the render's shape (the vertical
            # aperture is not used), so this is what a 1920x1080 render really shows top to bottom.
            row["vertical_fov_at_16x9_deg"] = round(math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2)
                                                                               * 9 / 16)), 1)
        if hfov and hfov > 100:
            row["notes"].append(f"Very wide ({hfov:.0f} deg): strong edge stretching.")
        cams.append(row)
    flagged = sum(1 for c in cams if c["notes"])
    return {"ok": True, "read_only": True, "cameras": cams, "count": len(cams),
            "scene_size_m": round(diag * mpu, 3),
            "plain": (f"{len(cams)} camera(s), {flagged} with something to check." if cams else
                      "No camera prims (only Composer's built-in viewport cameras). Create one to save a view: "
                      "Create > Camera, or scene_camera_frame."),
            "words": "Field of view = how wide the camera sees (bigger = wider). Clipping range = the nearest and "
                     "farthest distance the camera draws."}


def transform_audit(stage: Any, root_path: Any = None, far_m: Any = 10000.0, limit: Any = 60) -> dict[str, Any]:
    """Transform problems under root_path (default: whole stage): mirrored (negative) scale, xformOpOrder vs authored
    ops mismatches (an op not in the order is silently IGNORED), resetXformStack, pivot ops without their
    !invert! partner, non-uniform scale above rotated children (shear), parts further than far_m from the origin,
    scales under 0.001 or over 1000. Read-only."""
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    issues: dict[str, list[dict[str, Any]]] = {}
    counts = {"xformables": 0}

    def add(kind: str, path: Any, text: str) -> None:
        issues.setdefault(kind, []).append({"path": str(path), "what": text})

    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    for prim in Usd.PrimRange(start):
        if not prim.IsA(UsdGeom.Xformable):
            continue
        counts["xformables"] += 1
        x = UsdGeom.Xformable(prim)
        order_attr = x.GetXformOpOrderAttr()
        order = [str(t) for t in (order_attr.Get() or [])]
        authored = [a.GetName() for a in prim.GetAuthoredAttributes() if a.GetName().startswith("xformOp:")]
        listed = {o.replace("!invert!", "") for o in order if o != "!resetXformStack!"}
        for name in authored:
            if name not in listed:
                add("op_not_in_order", prim.GetPath(), f"{name} is authored but not in xformOpOrder: USD ignores "
                                                         "it (the Property panel may still show it).")
        for name in listed:
            if not prim.GetAttribute(name).HasAuthoredValue() and not prim.GetAttribute(name).IsValid():
                add("order_names_missing_op", prim.GetPath(), f"xformOpOrder lists {name}, which does not exist.")
        if "!resetXformStack!" in order:
            add("reset_xform_stack", prim.GetPath(), "resetXformStack: this prim ignores its parents' transforms "
                                                     "(moving the parent will not move it).")
        pivots = [o for o in order if "pivot" in o.lower()]
        plain_p = {o for o in pivots if not o.startswith("!invert!")}
        inv_p = {o.replace("!invert!", "") for o in pivots if o.startswith("!invert!")}
        for p in plain_p ^ inv_p:
            add("pivot_unpaired", prim.GetPath(), f"pivot op {p} has no matching !invert! partner: the part is "
                                                  "shifted by the pivot amount.")
        try:
            local = x.GetLocalTransformation(Usd.TimeCode.Default())
        except Exception:  # noqa: BLE001
            continue
        scale = Gf.Vec3d(*(Gf.Vec3d(local.GetRow3(i)).GetLength() for i in range(3)))
        if local.GetDeterminant3() < 0:
            add("mirrored", prim.GetPath(), "negative scale (mirror): face winding flips, so normals and "
                                            "backface culling can look inside-out unless the mesh accounts for it.")
        if min(scale) and (min(scale) < 1e-3 or max(scale) > 1e3):
            add("extreme_scale", prim.GetPath(), f"scale {tuple(round(s, 5) for s in scale)}: usually a units "
                                                 "fix (units_check explains it).")
        if min(scale) > 0 and max(scale) / min(scale) > 1.001:
            kids_rotated = any(
                k.IsA(UsdGeom.Xformable) and any(
                    "rotate" in str(o.GetOpType()).lower() or "orient" in str(o.GetOpType()).lower()
                    for o in UsdGeom.Xformable(k).GetOrderedXformOps())
                for k in prim.GetChildren())
            if kids_rotated:
                add("shear_risk", prim.GetPath(), "non-uniform scale with rotated children: the children get "
                                                  "skewed (sheared), which no single scale/rotate can undo.")
        world = cache.GetLocalToWorldTransform(prim).ExtractTranslation()
        if world.GetLength() * mpu > float(far_m):
            add("far_from_origin", prim.GetPath(), f"{world.GetLength() * mpu / 1000:.1f} km from the origin: "
                                                   "float precision drops, parts can jitter in the viewport.")
    lim = max(1, int(limit))
    shown = {k: v[:lim] for k, v in issues.items()}
    totals = {k: len(v) for k, v in issues.items()}
    return {"ok": True, "read_only": True, "root": str(start.GetPath()), "checked": counts["xformables"],
            "totals": totals, "issues": shown,
            "plain": (f"Checked {counts['xformables']} transformable prim(s): "
                      + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in totals.items()) + "."
                      if totals else f"Checked {counts['xformables']} transformable prim(s): no transform problems.")}
