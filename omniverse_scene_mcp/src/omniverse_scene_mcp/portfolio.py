"""portfolio_turntable helpers: orbit the viewport camera around a prim for a turntable GIF (CV / interviews).

turntable_pose moves the ACTIVE viewport camera to picture `index` of `frames` on a circle around `target` (distance
from the camera's own lens so the whole target fits, `elevation_deg` above the ground plane, the stage's up axis
respected). Every write goes into the SESSION layer (never saved), and restore=True removes exactly what the
turntable wrote and puts back what the session layer had before, so the user's file is never dirtied and the view
returns. The router's portfolio_turntable loops pose -> screenshot -> ... -> restore and builds GIF + flipbook.
"""
from __future__ import annotations

import math
from typing import Any

_BACKUPS: dict[str, Any] = {}
_WRITTEN = ("xformOp:transform", "xformOpOrder")


def orbit_eye(centre: tuple[float, float, float], distance: float, angle_deg: float, elevation_deg: float,
              up_axis: str) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """(eye point, up vector) on the orbit circle. Y up: angle 0 = in front (+Z); Z up: angle 0 = -Y (front)."""
    theta, phi = math.radians(angle_deg), math.radians(elevation_deg)
    flat, high = distance * math.cos(phi), distance * math.sin(phi)
    cx, cy, cz = centre
    if up_axis == "Z":
        return (cx + flat * math.sin(theta), cy - flat * math.cos(theta), cz + high), (0.0, 0.0, 1.0)
    return (cx + flat * math.sin(theta), cy + high, cz + flat * math.cos(theta)), (0.0, 1.0, 0.0)


def _fit_distance(camera: Any, radius: float, margin: float, aspect: Any = None) -> float:
    focal = camera.GetFocalLengthAttr().Get() or 18.15
    horizontal = camera.GetHorizontalApertureAttr().Get() or 20.955
    vertical = camera.GetVerticalApertureAttr().Get() or horizontal * 9 / 16
    if isinstance(aspect, (int, float)) and aspect > 0:
        # The viewport shows horizontal / aspect of height (seen live: an 877x346 viewport cut the scene's sides
        # off when the camera's own verticalAperture was used).
        vertical = min(vertical, horizontal / aspect)
    fov = 2 * math.atan(min(horizontal, vertical) / (2 * focal))
    return radius * margin / math.sin(fov / 2)


def pose_camera(stage: Any, camera_path: str, target: str, index: Any = 0, frames: Any = 36,
                elevation_deg: Any = 20.0, margin: Any = 1.2, restore: Any = False,
                aspect: Any = None) -> dict[str, Any]:
    """Pure-USD core of turntable_pose (testable without Kit)."""
    from pxr import Gf, Sdf, Usd, UsdGeom

    session = stage.GetSessionLayer()
    camera_prim = stage.GetPrimAtPath(camera_path)
    if not camera_prim or not camera_prim.IsA(UsdGeom.Camera):
        return {"ok": False, "error": f"No camera at {camera_path!r}"}
    if restore is True:
        return _restore(stage, camera_path)
    prim = stage.GetPrimAtPath(target) if isinstance(target, str) and target.startswith("/") else None
    if not prim:
        return {"ok": False, "error": f"No prim at {target!r}"}
    if not isinstance(frames, int) or isinstance(frames, bool) or not 2 <= frames <= 360:
        return {"ok": False, "error": "frames must be 2-360"}
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < frames:
        return {"ok": False, "error": "index must be 0 .. frames-1"}
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    box = cache.ComputeWorldBound(prim).ComputeAlignedRange()
    if box.IsEmpty():
        return {"ok": False, "error": f"{target} has no geometry to orbit around"}
    centre = box.GetMidpoint()
    radius = max(box.GetSize().GetLength() / 2, 1e-6)
    distance = _fit_distance(UsdGeom.Camera(camera_prim), radius, float(margin), aspect)
    up_axis = str(UsdGeom.GetStageUpAxis(stage))
    eye, up = orbit_eye(tuple(centre), distance, 360.0 * index / frames, float(elevation_deg), up_axis)
    world = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(centre), Gf.Vec3d(*up)).GetInverse()
    parent = UsdGeom.Xformable(camera_prim.GetParent()).ComputeLocalToWorldTransform(Usd.TimeCode.Default()) \
        if camera_prim.GetParent().IsA(UsdGeom.Xformable) else Gf.Matrix4d(1.0)
    local = world * parent.GetInverse()
    if camera_path not in _BACKUPS:
        backup = Sdf.Layer.CreateAnonymous(".usda")
        spec = session.GetPrimAtPath(camera_path)
        kept = []
        if spec is not None:
            Sdf.CreatePrimInLayer(backup, camera_path)
            for name in _WRITTEN:
                if name in spec.properties:
                    Sdf.CopySpec(session, Sdf.Path(camera_path).AppendProperty(name), backup,
                                 Sdf.Path(camera_path).AppendProperty(name))
                    kept.append(name)
        _BACKUPS[camera_path] = {"layer": backup, "kept": kept, "had_spec": spec is not None}
    with Usd.EditContext(stage, session):
        xformable = UsdGeom.Xformable(camera_prim)
        attr = camera_prim.GetAttribute("xformOp:transform")
        op = UsdGeom.XformOp(attr) if attr and attr.IsDefined() else xformable.AddTransformOp()
        xformable.SetXformOpOrder([op])
        op.Set(local)
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    extra: dict[str, Any] = {}
    if index == 0:
        from pxr import UsdLux

        lights = sum(1 for p in stage.Traverse() if p.HasAPI(UsdLux.LightAPI) or p.IsA(UsdLux.BoundableLightBase)
                     or p.IsA(UsdLux.NonboundableLightBase))
        extra["lights"] = lights
        if not lights:
            # Seen live 2026-12-09: Day05.usda has no lights: flat colours on black in every picture.
            extra["light_note"] = ("The scene has no lights: the pictures look flat on black. For a portfolio GIF add "
                                   "a light rig first (scene_lighting_rig(rig='studio_3point'), then Ctrl+Z after).")
    return {"ok": True, **extra, "camera": camera_path, "index": index, "angle_deg": round(360.0 * index / frames, 2),
            "eye_m": [round(v * mpu, 3) for v in eye], "distance_m": round(distance * mpu, 3),
            "written_to": "session layer (never saved)"}


def _restore(stage: Any, camera_path: str) -> dict[str, Any]:
    from pxr import Sdf

    backup = _BACKUPS.pop(camera_path, None)
    if backup is None:
        return {"ok": True, "restored": False, "note": "Nothing to restore: the turntable did not move this camera."}
    session = stage.GetSessionLayer()
    with Sdf.ChangeBlock():
        spec = session.GetPrimAtPath(camera_path)
        if spec is not None:
            for name in _WRITTEN:
                if name in spec.properties:
                    spec.RemoveProperty(spec.properties[name])
            for name in backup["kept"]:
                path = Sdf.Path(camera_path).AppendProperty(name)
                Sdf.CopySpec(backup["layer"], path, session, path)
            if not backup["had_spec"] and not spec.properties and not spec.nameChildren and \
                    spec.specifier == Sdf.SpecifierOver:
                parent = spec.nameParent
                if parent is not None:
                    del parent.nameChildren[spec.name]
                else:
                    del session.rootPrims[spec.name]
    return {"ok": True, "restored": True, "camera": camera_path, "note": "The camera is back where it was."}


def turntable_pose(target: str = "/World", index: int = 0, frames: int = 36, elevation_deg: float = 20.0,
                   margin: float = 1.2, restore: bool = False) -> dict[str, Any]:
    """Live (Composer / Isaac): move the ACTIVE viewport camera to picture `index` of `frames` around `target`
    (written to the session layer only, never saved); restore=True puts the camera back. Used by
    portfolio_turntable."""
    try:
        import omni.usd
        from omni.kit.viewport.utility import get_active_viewport
    except ImportError:
        return {"ok": False, "error": "Needs the live app (Composer or Isaac Sim)."}
    stage = omni.usd.get_context().get_stage()
    viewport = get_active_viewport()
    camera = str(getattr(viewport, "camera_path", "") or "") if viewport else ""
    if not stage or not camera:
        return {"ok": False, "error": "No open stage or active viewport camera."}
    aspect = None
    try:
        width, height = (int(v) for v in viewport.resolution)
        aspect = width / height if width > 0 and height > 0 else None
    except Exception:  # noqa: BLE001 - no resolution: fall back to the camera's own aperture
        aspect = None
    return pose_camera(stage, camera, target, index, frames, elevation_deg, margin, restore, aspect)
