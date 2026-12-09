"""camera_walk: a walking first-person camera from a few floor points (one undoable edit).

Why (2026-11-13): the user keyed a 25 s hospital walk-through BY HAND in Isaac (body Xform walks + turns, child
camera at eye height looking ahead). It took hours, Orient ops could not be keyed in the Curve Editor, and turns had
to be worked out (left = +90 about the up axis). This tool builds the same rig from points:

    <path>        Xform "body": xformOp:translate + xformOp:rotateXYZ, both time-sampled
    <path>/Cam    Camera at eye height, looking straight ahead along the body's walking direction

At each point the body first TURNS on the spot to face the next point (turn speed), then WALKS there (walking
speed), so the camera never slides sideways. Keys are written in time codes (the stage's timeCodesPerSecond), the
same numbers the timeline shows. Rotate ops (not Orient), so Composer's/Isaac's Curve Editor can edit every key.
"""
from __future__ import annotations

import math
from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover - pxr missing: the tool says so
    Gf = Sdf = Usd = UsdGeom = None  # type: ignore[assignment]

MAX_POINTS = 60


def _floor_xy(point: Any, z_up: bool) -> tuple[float, float, float]:
    """(a, b, floor height) with a/b = the two floor axes: Z up -> (x, y, z); Y up -> (x, z, y)."""
    x, y, z = (float(v) for v in point)
    return (x, y, z) if z_up else (x, z, y)


def _yaw(da: float, db: float, z_up: bool) -> float:
    """Degrees about the up axis that turn the rig to walk along (da, db) on the floor.

    Z up: the camera looks +Y at yaw 0 (it is rotated 90 about X); rotating by yaw about Z looks (-sin, cos).
    Y up: the camera looks -Z at yaw 0; rotating by yaw about Y looks (-sin, -cos) in (x, z)."""
    return math.degrees(math.atan2(-da, db)) if z_up else math.degrees(math.atan2(-da, -db))


def plan_walk(points: list[Any], z_up: bool, meters_per_unit: float, tcps: float, start: float,
              speed_m_s: float, turn_deg_s: float) -> dict[str, Any]:
    """The keys: [(time, translate tuple, yaw)] plus totals. Pure maths, no stage."""
    floor = [_floor_xy(p, z_up) for p in points]
    cleaned = [floor[0]]
    for p in floor[1:]:
        if math.dist(p[:2], cleaned[-1][:2]) * meters_per_unit >= 0.05:  # < 5 cm apart: same spot
            cleaned.append(p)
    if len(cleaned) < 2:
        raise ValueError("need at least 2 points that are 5 cm or more apart")
    keys: list[tuple[float, tuple[float, float, float], float]] = []
    t = float(start)
    yaw = None
    legs = []
    for a, b in zip(cleaned, cleaned[1:]):
        da, db = b[0] - a[0], b[1] - a[1]
        target = _yaw(da, db, z_up)
        if yaw is None:
            yaw = target
            keys.append((t, a, yaw))
        else:
            turn = (target - yaw + 180.0) % 360.0 - 180.0  # shortest way round
            if abs(turn) > 0.5:
                keys.append((t, a, yaw))
                t += abs(turn) / turn_deg_s * tcps
                yaw += turn
                keys.append((t, a, yaw))
        metres = math.hypot(da, db) * meters_per_unit
        t += metres / speed_m_s * tcps
        keys.append((t, b, yaw))
        legs.append({"to": [round(v, 3) for v in (b[0], b[1])], "metres": round(metres, 2),
                     "heading_deg": round(yaw, 1)})
    return {"keys": keys, "legs": legs, "end": t, "metres": round(sum(l["metres"] for l in legs), 2)}


def _prim_floor_point(stage: Any, path: str) -> list[float] | None:
    """World centre of a prim's bounds, lowered to the bottom of the bounds (its floor); a prim without bounds
    (an empty Xform used as a marker) gives its world position."""
    if not Sdf.Path.IsValidPathString(path):
        return None
    prim = stage.GetPrimAtPath(path)
    if not prim:
        return None
    box = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_], useExtentsHint=True)         .ComputeWorldBound(prim).ComputeAlignedRange()
    up = 2 if UsdGeom.GetStageUpAxis(stage) == "Z" else 1
    if not box.IsEmpty():
        centre = list(box.GetMidpoint())
        centre[up] = box.GetMin()[up]
        return centre
    xformable = UsdGeom.Xformable(prim)
    if not xformable:
        return None
    return list(xformable.ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation())


def _vec(a: float, b: float, h: float, z_up: bool) -> Any:
    return Gf.Vec3d(a, b, h) if z_up else Gf.Vec3d(a, h, b)


def camera_walk(stage: Any, points: Any, path: str = "/World/WalkCam", eye_height_m: Any = 1.6,
                speed_m_s: Any = 1.2, turn_deg_s: Any = 90.0, start_time: Any = None, focal_length: Any = 18.0,
                *, undo_stack: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """A walking first-person camera through floor points [[x, y, z], ...] (stage units, e.g. read from the
    Property panel). At each point the rig turns on the spot to face the next one, then walks there: body Xform
    (translate + rotateXYZ keys, Curve Editor friendly) with a child Camera at eye height. Keys in time codes from
    start_time (default: the timeline start). Preview first; one undo. Look through it: Viewport camera menu."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
        return {"ok": False, "error": f"points must be a list of 2-{MAX_POINTS} [x, y, z] triples or prim paths"}
    from_prims: dict[str, list[float]] = {}
    resolved = []
    for p in points:
        if isinstance(p, str):  # a prim (doorway marker, room Xform...): its world centre, on its floor
            centre = _prim_floor_point(stage, p)
            if centre is None:
                return {"ok": False, "error": f"{p!r} is not a prim with geometry or a position"}
            resolved.append(centre)
            from_prims[p] = [round(v, 3) for v in centre]
        elif isinstance(p, (list, tuple)) and len(p) == 3 and all(isinstance(v, (int, float)) for v in p):
            resolved.append([float(v) for v in p])
        else:
            return {"ok": False, "error": f"each point must be [x, y, z] or a prim path, not {p!r}"}
    points = resolved
    try:
        speed, turn_speed, eye, focal = (float(v) for v in (speed_m_s, turn_deg_s, eye_height_m, focal_length))
    except (TypeError, ValueError):
        return {"ok": False, "error": "speed_m_s, turn_deg_s, eye_height_m and focal_length must be numbers"}
    if not (0.05 <= speed <= 50 and 5 <= turn_speed <= 720 and 0 <= eye <= 100 and 5 <= focal <= 500):
        return {"ok": False, "error": "use 0.05-50 m/s, 5-720 deg/s, eye height 0-100 m, focal length 5-500 mm"}
    if not isinstance(path, str) or not Sdf.Path.IsValidPathString(path) or path.count("/") < 2:
        return {"ok": False, "error": "path must be a prim path under a group, e.g. /World/WalkCam"}
    existing = stage.GetPrimAtPath(path)
    # Only a DEFINED prim blocks. Seen live 2026-12-09: after undoing a rig, Composer kept an empty `over "WalkCam"`
    # in its session layer (the viewport had noticed the camera): not a prim to protect.
    if existing and (existing.IsDefined() or existing.GetChildren()):
        return {"ok": False, "error": f"{path} already exists: pick a new path (or delete the old rig first)"}
    parent = Sdf.Path(path).GetParentPath()
    if not stage.GetPrimAtPath(parent):
        return {"ok": False, "error": f"the parent {parent} does not exist"}
    z_up = UsdGeom.GetStageUpAxis(stage) == "Z"
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 0.01
    tcps = stage.GetTimeCodesPerSecond() or 24.0
    start = float(start_time) if isinstance(start_time, (int, float)) else stage.GetStartTimeCode()
    try:
        walk = plan_walk(points, z_up, mpu, tcps, start, speed, turn_speed)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    parent_xf = UsdGeom.Xformable(stage.GetPrimAtPath(parent))
    parent_moved = bool(parent_xf) and parent_xf.ComputeLocalToWorldTransform(Usd.TimeCode.Default()) != Gf.Matrix4d(1)
    eye_units = eye / mpu
    end = walk["end"]
    plan = {"rig": path, "camera": f"{path}/Cam", "up_axis": "Z" if z_up else "Y", "points_used": len(walk["legs"]) + 1,
            "walk_metres": walk["metres"], "seconds": round((end - start) / tcps, 1),
            "time_codes": [round(start, 1), round(end, 1)], "keys": len(walk["keys"]), "legs": walk["legs"][:20],
            "eye_height": f"{eye} m = {round(eye_units, 3)} stage units",
            "writes_to": stage.GetEditTarget().GetLayer().GetDisplayName()}
    warnings = []
    if end > stage.GetEndTimeCode():
        warnings.append(f"The timeline ends at {stage.GetEndTimeCode():g}; the walk ends at {end:.0f}. Set the "
                        f"timeline's End box to {math.ceil(end)} to see all of it.")
    if from_prims:
        plan["points_from_prims"] = from_prims
        warnings.append("Prim points are their centres on their floor: the walk goes THROUGH each prim, so pick "
                        "markers or doorways (empty Xforms), not furniture.")
    if parent_moved:
        warnings.append(f"{parent} is moved/rotated/scaled: the walk follows it (points are read as world points).")
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan, "warnings": warnings,
                "next_step": "Preview only. dry_run=False builds the rig as one undoable edit."}
    from .kit_commands import run_undoable

    def build() -> None:
        body = UsdGeom.Xform.Define(stage, path)
        move = body.AddTranslateOp()
        turn = body.AddRotateXYZOp()
        for time, (a, b, floor), yaw in walk["keys"]:
            move.Set(_vec(a, b, floor, z_up), Usd.TimeCode(time))
            turn.Set(Gf.Vec3f(0, 0, yaw) if z_up else Gf.Vec3f(0, yaw, 0), Usd.TimeCode(time))
        cam = UsdGeom.Camera.Define(stage, f"{path}/Cam")
        cam_x = UsdGeom.Xformable(cam)
        cam_x.AddTranslateOp().Set(Gf.Vec3d(0, 0, eye_units) if z_up else Gf.Vec3d(0, eye_units, 0))
        cam_x.AddRotateXYZOp().Set(Gf.Vec3f(90, 0, 0) if z_up else Gf.Vec3f(0, 0, 0))
        cam.CreateFocalLengthAttr(focal)
        near = max(0.05 / mpu, 1e-4)  # 5 cm: close walls still show
        cam.CreateClippingRangeAttr(Gf.Vec2f(near, 10000.0 / mpu))  # see 10 km

    kwargs = {"stack": undo_stack} if undo_stack is not None else {}
    try:
        run_undoable(f"Walking camera {path}", stage, [path], build, **kwargs)
    except Exception as exc:  # noqa: BLE001 - run_undoable rolled back
        return {"ok": False, "dry_run": False, "written": False, "error": f"Build failed and was rolled back: {exc}"}
    check = walk_check(stage, f"{path}/Cam", walk, z_up)
    return {"ok": check["ok"], "dry_run": False, "written": True, "plan": plan, "warnings": warnings,
            "check": check,
            "next_step": "Viewport: camera menu (top left) > Cameras > Cam, then press Play. Ctrl+Z (or "
                         "scene_undo_last) removes the rig; save with Ctrl+S when happy."}


def walk_check(stage: Any, cam_path: str, walk: dict[str, Any], z_up: bool) -> dict[str, Any]:
    """Mid-way along every leg the camera must look along the leg (within 1 degree): proof the turns are right."""
    cam = UsdGeom.Xformable(stage.GetPrimAtPath(cam_path))
    keys = walk["keys"]
    bad = []
    for (t0, p0, _), (t1, p1, _) in zip(keys, keys[1:]):
        if math.dist(p0[:2], p1[:2]) < 1e-9:
            continue  # a turn on the spot
        mid = (t0 + t1) / 2
        world = cam.ComputeLocalToWorldTransform(Usd.TimeCode(mid))
        look = world.TransformDir(Gf.Vec3d(0, 0, -1))
        leg = _vec(p1[0] - p0[0], p1[1] - p0[1], 0, z_up)
        flat = Gf.Vec3d(look[0], 0, look[2]) if not z_up else Gf.Vec3d(look[0], look[1], 0)
        if flat.GetLength() < 1e-9 or leg.GetLength() < 1e-9:
            bad.append(round(mid, 1))
            continue
        angle = math.degrees(math.acos(max(-1.0, min(1.0, flat.GetNormalized() * leg.GetNormalized()))))
        if angle > 1.0:
            bad.append(round(mid, 1))
    return {"ok": not bad, "legs_checked": sum(1 for a, b in zip(keys, keys[1:]) if math.dist(a[1][:2], b[1][:2]) > 1e-9),
            "plain": "Mid-way along every leg the camera looks along the walking direction." if not bad else
            f"The camera does not look along the walk at time codes {bad[:5]}."}
