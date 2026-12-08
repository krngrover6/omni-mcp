"""body_axes_explain: which way a prim's OWN axes point in the world, and how big one local step is.

Found live on 2026-12-08 (Toyota_03.usda): the car body is a Sketchfab Y-up model under rotateX 90 + scale 0.01, so
its local Y points UP, local Z points backwards (world -Y) and one local step is 1 cm. Values written in the body's
own axes (physics:centerOfMass, joint localPos0/1, offsets) then need local numbers: "0, 0, 0.5" for "0.5 m up" was
wrong; the right value was (0, 50, 0). This tool says that in plain words and converts points both ways.
"""

from __future__ import annotations

import math
from typing import Any

_NAMES = "XYZ"


def _direction_word(vector: list[float], up: str) -> str:
    """'+X', '-Y (backwards...)' style: the world axis a direction mostly follows."""
    length = math.sqrt(sum(v * v for v in vector)) or 1.0
    unit = [v / length for v in vector]
    index = max(range(3), key=lambda i: abs(unit[i]))
    sign = "+" if unit[index] >= 0 else "-"
    word = f"{sign}{_NAMES[index]}"
    if abs(unit[index]) < 0.95:
        word = f"mostly {word} (tilted)"
    if _NAMES[index] == up:
        word += " = UP" if sign == "+" else " = DOWN"
    return word


def _as_vec(value: Any) -> list[float] | None:
    if value is None:
        return None
    try:
        values = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    return values if len(values) == 3 else None


def body_axes_explain(stage: Any, path: str, world_point_m: Any = None, local_point: Any = None,
                      height_m: float | None = None) -> dict[str, Any]:
    """Read-only. For the prim at `path`: where each of its own axes (X, Y, Z) points in the world, how long one
    local step is in metres, and whether it is rotated/scaled/mirrored. world_point_m=[x, y, z] (metres, world)
    -> the same point in the prim's own numbers (what to type into centerOfMass, joint localPos, ...);
    local_point=[x, y, z] -> where that local point is in the world (metres). height_m=0.5 -> the local value
    for "0.5 m above the prim's origin". Use it before typing any value that is 'in the prim's local space'."""
    from pxr import Gf, UsdGeom

    if not isinstance(path, str) or not path.startswith("/"):
        return {"ok": False, "error": "path must be a prim path like /World/Car"}
    prim = stage.GetPrimAtPath(path)
    if not prim:
        return {"ok": False, "error": f"No prim at {path}"}
    up = str(UsdGeom.GetStageUpAxis(stage))
    mpu = float(UsdGeom.GetStageMetersPerUnit(stage))
    matrix = UsdGeom.XformCache().GetLocalToWorldTransform(prim)
    det = matrix.GetDeterminant()
    if abs(det) < 1e-18:
        return {"ok": False, "error": f"{path} has a zero scale: its local space collapses"}
    axes, notes = [], []
    for i in range(3):
        row = [matrix[i][k] for k in range(3)]
        step_m = math.sqrt(sum(v * v for v in row)) * mpu
        axes.append({"local_axis": _NAMES[i], "points_to_world": _direction_word(row, up),
                     "one_step_m": round(step_m, 6)})
    rotated = any(not axes[i]["points_to_world"].startswith("+" + _NAMES[i]) for i in range(3))
    steps = {a["one_step_m"] for a in axes}
    scaled = any(abs(s - mpu) > 1e-6 * max(mpu, 1e-9) for s in steps)
    mirrored = det < 0
    if rotated:
        notes.append("ROTATED: its own axes are not the world axes. Values 'in local space' (physics:centerOfMass, "
                     "joint localPos0/1, offsets) must use the table below, not world X/Y/Z.")
    if scaled:
        notes.append("SCALED: one local step is " + ", ".join(f"{a['local_axis']} {a['one_step_m']} m"
                                                               for a in axes) + " (not one stage unit).")
    if mirrored:
        notes.append("MIRRORED (negative scale): spins and left/right flip; prefer a 180 deg rotation.")
    up_axis_local = next((a["local_axis"] for a in axes if a["points_to_world"].endswith("= UP")), None)
    result: dict[str, Any] = {
        "ok": True, "read_only": True, "path": path, "stage_up_axis": up, "meters_per_unit": mpu,
        "axes": axes, "rotated": rotated, "scaled": scaled, "mirrored": mirrored,
        "local_up_axis": up_axis_local, "notes": notes,
    }
    inverse = matrix.GetInverse()
    origin_world = matrix.Transform(Gf.Vec3d(0, 0, 0))
    if height_m is not None:
        try:
            height = float(height_m)
        except (TypeError, ValueError):
            return {"ok": False, "error": "height_m must be a number of metres"}
        up_index = _NAMES.index(up) if up in _NAMES else 2
        target = Gf.Vec3d(origin_world)
        target[up_index] += height / mpu
        local = inverse.Transform(target)
        result["height_local"] = {"height_m": height, "local_value": [round(v, 4) + 0.0 for v in local],
                                  "plain": f"{height} m above the origin = local ({', '.join(f'{v:g}' for v in (round(x, 4) + 0.0 for x in local))})."}
    point = _as_vec(world_point_m)
    if point is not None:
        local = inverse.Transform(Gf.Vec3d(*[v / mpu for v in point]))
        result["world_to_local"] = {"world_m": point, "local_value": [round(v, 4) + 0.0 for v in local]}
    lpoint = _as_vec(local_point)
    if lpoint is not None:
        world = matrix.Transform(Gf.Vec3d(*lpoint))
        result["local_to_world"] = {"local": lpoint, "world_m": [round(v * mpu, 4) + 0.0 for v in world]}
    lines = [f"local {a['local_axis']} -> world {a['points_to_world']} (1 step = {a['one_step_m']:g} m)" for a in axes]
    result["plain"] = ("; ".join(lines) + "." + (" Plain world numbers would be WRONG for its local-space values."
                                                  if rotated or scaled else " Local = world here: no trap."))
    return result
