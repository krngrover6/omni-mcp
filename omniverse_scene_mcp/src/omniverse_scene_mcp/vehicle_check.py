"""vehicle_symmetry_check: does a wheeled robot / car built from revolute joints have a mirror-equal left and right?

Why (Isaac Toyota WASD car, 2026-11-20..30): the car drifted left with W only and one knuckle leaned 3.4 deg. Reading
Toyota_03.usda showed the right wheels at x = +0.964 m but the left ones at -0.939 / -0.941 m (not centred under the
body; the left wheels are turned 180 deg, not scaled -1, which the check confirms) and no authored centre of mass on
the 1500 kg body. Either can pull a car to one side, and they are tedious to find by clicking. Pure pxr, read-only.
"""

from __future__ import annotations

import math
from typing import Any

MAX_JOINTS = 64
REL_TOL = 0.02     # 2 % difference in mass / radius / drive values counts
POS_TOL_M = 0.005  # 5 mm mirror error counts


def _drive(prim: Any) -> dict[str, Any] | None:
    from pxr import UsdPhysics

    for kind in ("angular", "linear"):
        if prim.HasAPI(UsdPhysics.DriveAPI, kind):
            api = UsdPhysics.DriveAPI(prim, kind)
            return {"kind": kind, "targetVelocity": api.GetTargetVelocityAttr().Get(),
                    "targetPosition": api.GetTargetPositionAttr().Get(), "stiffness": api.GetStiffnessAttr().Get(),
                    "damping": api.GetDampingAttr().Get(), "maxForce": api.GetMaxForceAttr().Get()}
    return None


def _collider_radius_m(body: Any, cache: Any, mpu: float) -> float | None:
    """World radius (metres) of the first sphere/cylinder collider under the body, if any."""
    from pxr import Usd, UsdGeom, UsdPhysics

    for prim in Usd.PrimRange(body):
        if not prim.HasAPI(UsdPhysics.CollisionAPI):
            continue
        scale = cache.GetLocalToWorldTransform(prim).ExtractRotationMatrix()
        size = max(abs(scale.GetRow(i).GetLength()) for i in range(3))
        if prim.IsA(UsdGeom.Sphere):
            return float(UsdGeom.Sphere(prim).GetRadiusAttr().Get()) * size * mpu
        if prim.IsA(UsdGeom.Cylinder):
            return float(UsdGeom.Cylinder(prim).GetRadiusAttr().Get()) * size * mpu
    return None


def _label(joint: dict[str, Any]) -> str:
    """The wheel's own name (joints are often all called 'RevoluteJoint', as in the Toyota car)."""
    return joint["body"].rsplit("/", 1)[-1]


def _differs(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    a, b = float(a), float(b)
    if math.isinf(a) or math.isinf(b):
        return a != b
    return abs(a - b) > REL_TOL * max(abs(a), abs(b), 1e-9)


COM_ABOVE_WHEEL_CENTRES_M = 0.1  # rule of thumb: a car's centre of mass sits a little above its wheel centres


def _suggest_centre_of_mass(main: Any, cache: Any, joints: list, rows: list, side: int, up: str, mpu: float,
                            centre: list) -> dict[str, Any] | None:
    """A centre of mass to TRY: over the middle of the wheel pairs (sideways), a little above the wheel centres,
    at the body origin along the length, written in the BODY'S OWN axes and units. physics:centerOfMass is local:
    on a rotated/scaled import (Sketchfab Y-up model under rotateX 90, scale 0.01: the Toyota) '0, 0, height' is
    wrong; found live 2026-12-08, where the wheel-centred value cut the drift 71% (physics_drift_compare)."""
    from pxr import Gf

    if not rows or not joints:
        return None
    up_index = "XYZ".index(up) if up in "XYZ" else 2
    point = list(centre)
    point[side] = centre[side] + sum(r["offset_from_body_centre_mm"] for r in rows) / len(rows) / 1000.0
    point[up_index] = sum(j["position_m"][up_index] for j in joints) / len(joints) + COM_ABOVE_WHEEL_CENTRES_M
    world = Gf.Vec3d(*[v / mpu for v in point])
    matrix = cache.GetLocalToWorldTransform(main)
    if abs(matrix.GetDeterminant()) < 1e-18:
        return None
    local = matrix.GetInverse().Transform(world)
    value = [round(v, 3) for v in local]
    rotated = any(abs(matrix.ExtractRotationMatrix()[i][j] - (1.0 if i == j else 0.0)) > 1e-3
                  for i in range(3) for j in range(3))
    return {"value_local": value,
            "world_m": [round(v, 4) for v in point],
            "why": f"centred over the wheel pairs along {'XYZ'[side]}, {COM_ABOVE_WHEEL_CENTRES_M} m above the "
                   "wheel centres, in the body's own axes" + (" (this body is rotated/scaled: '0, 0, height' would "
                                                             "be wrong here)" if rotated else ""),
            "test_it": "physics_drift_compare(body=..., fixes=[{'name': 'suggested CoM', 'set': "
                       "{'<body>.physics:centerOfMass': value_local}}]) measures it without saving."}


def vehicle_symmetry_check(stage: Any, root: Any = None) -> dict[str, Any]:
    """Read-only: pair every revolute-joint wheel (and steering knuckle) with its mirror partner and compare the two
    sides: position mirrored about the body, mass, tyre collider radius, drive stiffness/damping/maxForce/target
    speed, joint limits, mirrored (negative) scale, plus whether the main body has an authored centre of mass.
    Finds causes of a car or wheeled robot pulling to one side. root= limits it to one subtree."""
    from pxr import Usd, UsdGeom, UsdPhysics

    start = stage.GetPrimAtPath(root) if isinstance(root, str) and root else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root!r}"}
    mpu = float(UsdGeom.GetStageMetersPerUnit(stage))
    up = str(UsdGeom.GetStageUpAxis(stage))
    cache = UsdGeom.XformCache()
    joints = []
    for prim in Usd.PrimRange(start):
        if len(joints) >= MAX_JOINTS:
            break
        if not prim.IsA(UsdPhysics.RevoluteJoint):
            continue
        joint = UsdPhysics.RevoluteJoint(prim)
        body0 = joint.GetBody0Rel().GetTargets()
        body1 = joint.GetBody1Rel().GetTargets()
        body = stage.GetPrimAtPath(body1[0]) if body1 else None
        if not body:
            continue
        matrix = cache.GetLocalToWorldTransform(body)
        mass = UsdPhysics.MassAPI(body).GetMassAttr().Get() if body.HasAPI(UsdPhysics.MassAPI) else None
        joints.append({
            "joint": str(prim.GetPath()), "body": str(body.GetPath()), "body0": str(body0[0]) if body0 else None,
            "axis": str(joint.GetAxisAttr().Get()), "position_m": [v * mpu for v in matrix.ExtractTranslation()],
            "mirrored_scale": matrix.ExtractRotationMatrix().GetDeterminant() < 0, "mass": mass,
            "radius_m": _collider_radius_m(body, cache, mpu), "drive": _drive(prim),
            "limits": [joint.GetLowerLimitAttr().Get(), joint.GetUpperLimitAttr().Get()],
        })
    if len(joints) < 2:
        return {"ok": True, "read_only": True, "joints": len(joints),
                "plain": "Fewer than two revolute joints: nothing to compare left with right."}
    # The main body: a body0 that is never a body1 (the car body / robot base).
    bodies1 = {j["body"] for j in joints}
    mains = [j["body0"] for j in joints if j["body0"] and j["body0"] not in bodies1]
    main_path = max(set(mains), key=mains.count) if mains else None
    main = stage.GetPrimAtPath(main_path) if main_path else None
    centre = [v * mpu for v in cache.GetLocalToWorldTransform(main).ExtractTranslation()] if main else [0.0, 0.0, 0.0]
    # Sideways axis = the one (not up) about which the wheels mirror best.
    candidates = [i for i, name in enumerate("XYZ") if name != up]
    best = None
    for side in candidates:
        used, pairs, error = set(), [], 0.0
        for i, a in enumerate(joints):
            if i in used:
                continue
            mirror = list(a["position_m"])
            mirror[side] = 2 * centre[side] - mirror[side]
            options = [(math.dist(mirror, b["position_m"]), k) for k, b in enumerate(joints)
                       if k != i and k not in used and b["axis"] == a["axis"] and (b["drive"] is None) == (a["drive"] is None)]
            if not options:
                continue
            dist, k = min(options)
            used.update((i, k))
            pairs.append((a, joints[k], dist))
            error += dist
        if pairs and (best is None or (len(pairs), -error) > (len(best[1]), -best[2])):
            best = (side, pairs, error)
    side, pairs, _ = best
    findings, rows = [], []
    for a, b, dist in pairs:
        if a["position_m"][side] < b["position_m"][side]:
            a, b = b, a  # a = the + side
        row = {"plus_side": _label(a), "minus_side": _label(b),
               "mirror_error_mm": round(dist * 1000, 1),
               "offset_from_body_centre_mm": round(((a["position_m"][side] + b["position_m"][side]) / 2
                                                    - centre[side]) * 1000, 1), "differences": []}
        name = f"{row['plus_side']} / {row['minus_side']}"
        if dist > POS_TOL_M:
            row["differences"].append(f"not mirror images: {row['mirror_error_mm']} mm apart from a perfect mirror "
                                      f"(the pair's middle is {row['offset_from_body_centre_mm']} mm off the body "
                                      f"centre along {'XYZ'[side]})")
        for key, label in (("mass", "mass"), ("radius_m", "tyre collider radius")):
            if _differs(a[key], b[key]):
                row["differences"].append(f"{label} {a[key]} vs {b[key]}")
        da, db = a["drive"] or {}, b["drive"] or {}
        for key in ("stiffness", "damping", "maxForce"):
            if _differs(da.get(key), db.get(key)):
                row["differences"].append(f"drive {key} {da.get(key)} vs {db.get(key)}")
        va, vb = da.get("targetVelocity"), db.get("targetVelocity")
        if va is not None and vb is not None and _differs(abs(va), abs(vb)):
            row["differences"].append(f"drive target speed {va} vs {vb}: the sides spin at different speeds")
        if a["limits"] != b["limits"] and not (a["limits"][0] == -b["limits"][1] and a["limits"][1] == -b["limits"][0]):
            row["differences"].append(f"joint limits {a['limits']} vs {b['limits']}")
        if a["mirrored_scale"] != b["mirrored_scale"]:
            row["differences"].append(
                f"only {'the minus' if b['mirrored_scale'] else 'the plus'} side has a mirrored (negative) scale: its "
                "spin direction flips (drive signs must be opposite) and PhysX may handle mirrored colliders "
                "differently; prefer a 180 deg rotation over scale -1")
        for text in row["differences"]:
            findings.append(f"{name}: {text}")
        rows.append(row)
    suggested = None
    if main is not None:
        suggested = _suggest_centre_of_mass(main, cache, joints, rows, side, up, mpu, centre)
        mass_api = UsdPhysics.MassAPI(main) if main.HasAPI(UsdPhysics.MassAPI) else None
        com = mass_api.GetCenterOfMassAttr().Get() if mass_api else None
        if com is None or any(math.isinf(v) for v in com):
            hint = (f"Try Mass > Center of Mass = {suggested['value_local']} ({suggested['why']})." if suggested
                    else "Set Mass > Center of Mass to test.")
            findings.append(f"{main.GetName()}: no centre of mass authored, so PhysX computes it from the body's "
                            f"collision shapes; an off-centre or one-sided collider then pulls the car to one side. "
                            f"{hint}")
    return {"ok": True, "read_only": True, "up_axis": up, "sideways_axis": "XYZ"[side], "main_body": main_path,
            "suggested_centre_of_mass": suggested,
            "joints": len(joints), "pairs": rows, "findings": findings[:30],
            "plain": (f"{len(findings)} left/right difference(s) found; the first: {findings[0]}" if findings
                      else "Left and right match: positions mirror, masses, tyres and drives are equal.")}
