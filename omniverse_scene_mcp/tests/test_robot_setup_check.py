"""robot_setup_check on a tiny in-memory arm (Z up, metres) with the SO-100 livestream's problems built in."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import features, physics, robot_setup_check as check

QUAD_COUNTS = [4] * 6
QUAD_INDICES = [0, 1, 3, 2, 4, 6, 7, 5, 0, 4, 5, 1, 2, 3, 7, 6, 0, 2, 6, 4, 1, 5, 7, 3]


def _box_mesh(stage, path, centre, half=0.05):
    mesh = UsdGeom.Mesh.Define(stage, path)
    cx, cy, cz = centre
    mesh.CreatePointsAttr([Gf.Vec3f(cx + sx * half, cy + sy * half, cz + sz * half)
                           for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    mesh.CreateFaceVertexCountsAttr(QUAD_COUNTS)
    mesh.CreateFaceVertexIndicesAttr(QUAD_INDICES)
    UsdPhysics.CollisionAPI.Apply(mesh.GetPrim())
    UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr("convexHull")
    return mesh


def _jaw_mesh(stage, path, centre, half=0.015, gap=0.04):
    """Two separate prongs in one mesh, like a gripper's jaws: concave, so a convex hull bridges the gap."""
    mesh = _box_mesh(stage, path, (centre[0], centre[1] - gap, centre[2]), half)
    first = list(mesh.GetPointsAttr().Get())
    cx, cy, cz = centre[0], centre[1] + gap, centre[2]
    second = [Gf.Vec3f(cx + sx * half, cy + sy * half, cz + sz * half) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    mesh.GetPointsAttr().Set(first + second)
    mesh.GetFaceVertexCountsAttr().Set(QUAD_COUNTS * 2)
    mesh.GetFaceVertexIndicesAttr().Set(QUAD_INDICES + [i + 8 for i in QUAD_INDICES])
    return mesh


def _link(stage, name, centre, mass=1.0, jaw=False):
    link = UsdGeom.Xform.Define(stage, f"/World/arm/{name}").GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(link)
    UsdPhysics.MassAPI.Apply(link).CreateMassAttr(mass)
    (_jaw_mesh if jaw else _box_mesh)(stage, f"/World/arm/{name}/collision", centre)
    return link


def _hinge(stage, name, parent, child, at, stiffness):
    joint = UsdPhysics.RevoluteJoint.Define(stage, f"/World/arm/joints/{name}")
    joint.CreateAxisAttr("Y")
    joint.CreateBody0Rel().SetTargets([f"/World/arm/{parent}"])
    joint.CreateBody1Rel().SetTargets([f"/World/arm/{child}"])
    joint.CreateLocalPos0Attr(Gf.Vec3f(*at))
    drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
    drive.CreateStiffnessAttr(stiffness)
    drive.CreateDampingAttr(stiffness / 10)
    return joint


def _arm(scale=1.0, finger=False, root_on_joint=True, self_collision=None):
    """base at the origin; shoulder hinge at z 0.5; upper link 0.2 m out, fore link 0.4 m out (1 kg each)."""
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.Xform.Define(stage, "/World/arm")
    _link(stage, "base", (0, 0, 0.05))
    _link(stage, "upper", (0.2, 0, 0.5))
    _link(stage, "fore", (0.4, 0, 0.5))
    fixed = UsdPhysics.FixedJoint.Define(stage, "/World/arm/root_joint")
    fixed.CreateBody1Rel().SetTargets(["/World/arm/base"])
    _hinge(stage, "shoulder", "base", "upper", (0, 0, 0.5), 0.02 * scale)
    _hinge(stage, "elbow", "upper", "fore", (0.2, 0, 0.5), 0.01 * scale)
    if finger:  # sits inside 'upper' but hangs off 'fore': not jointed to upper, so they collide
        _link(stage, "finger", (0.2, 0, 0.5), mass=0.01, jaw=True)
        _hinge(stage, "finger_joint", "fore", "finger", (0.4, 0, 0.5), 1000.0)
    root = fixed.GetPrim() if root_on_joint else stage.GetPrimAtPath("/World/arm")
    UsdPhysics.ArticulationRootAPI.Apply(root)
    if self_collision is not None:
        root.CreateAttribute(check.SELF_COLLISION_ATTR, Sdf.ValueTypeNames.Bool).Set(self_collision)
    return stage


def test_whole_robot_100x_too_soft_is_spotted_with_a_suggestion():
    result = check.robot_gains_check(_arm(), "/World/arm")
    text = " ".join(result["findings"])
    assert "about 100x too soft" in text and "2 of 2" in text, text
    elbow = next(row for row in result["joints"] if row["joint"].endswith("elbow"))
    assert elbow["moving_mass_kg"] == 1.0 and abs(elbow["gravity_torque_Nm"] - 1.962) < 0.01, elbow
    assert elbow["verdict"].startswith("too soft"), elbow
    # The suggestion holds the worst pose within 1 degree: 1.962 N*m / (1 deg) in USD units (per degree).
    assert abs(elbow["suggested"]["stiffness"] - 1.962) < 0.02, elbow
    assert features.FEATURES["robot_gains_check"].mutates is False


def test_fixed_gains_are_believable():
    result = check.robot_gains_check(_arm(scale=100), "/World/arm")
    assert not any("too soft" in item for item in result["findings"]), result["findings"]
    assert all(row["verdict"] in ("believable",) or "damped" in row["verdict"] for row in result["joints"]), result


def _set_gains(stage, stiffness, damping):
    for name in ("shoulder", "elbow"):
        drive = UsdPhysics.DriveAPI.Get(stage.GetPrimAtPath(f"/World/arm/joints/{name}"), "angular")
        drive.GetStiffnessAttr().Set(stiffness)
        drive.GetDampingAttr().Set(damping)


def test_low_damping_is_fine_when_the_solver_damps_it_and_never_suggests_a_weaker_spring():
    fast = _arm()
    _set_gains(fast, 100.0, 0.0001)  # very stiff, almost no damping: like NVIDIA's so100.usd
    result = check.robot_gains_check(fast, "/World/arm")
    assert result["findings"] == [], result["findings"]
    assert all("settles on its own" in row["verdict"] for row in result["joints"]), result["joints"]
    slow = _arm()
    UsdPhysics.Scene.Define(slow, "/physicsScene").GetPrim().CreateAttribute(
        "physxScene:timeStepsPerSecond", Sdf.ValueTypeNames.Int).Set(100000)  # steps far faster than the swing
    _set_gains(slow, 100.0, 0.0001)
    result = check.robot_gains_check(slow, "/World/arm")
    rows = [row for row in result["joints"] if "suggested" in row]
    assert rows and all("barely damped" in row["verdict"] for row in rows), result["joints"]
    assert all(row["suggested"]["stiffness"] >= 100.0 - 1e-6 and row["suggested"]["damping"] > 0.0001 for row in rows)


def test_root_on_the_fixed_world_joint_is_a_note_and_on_a_hinge_an_error():
    fixed = check.robot_articulation_root_check(_arm(), "/World/arm")  # the URDF importer's root_joint
    assert fixed["findings"] == [] and "fixed-base" in fixed["roots"][0]["verdict"], fixed
    assert any("livestream" in note for note in fixed["notes"]) and any("Self-collision is ON" in n for n in fixed["notes"])
    good = check.robot_articulation_root_check(_arm(root_on_joint=False, self_collision=False), "/World/arm")
    assert good["findings"] == [] and good["notes"] == [] and "good" in good["roots"][0]["verdict"], good
    stage = _arm(root_on_joint=False)
    stage.GetPrimAtPath("/World/arm").RemoveAPI(UsdPhysics.ArticulationRootAPI)
    UsdPhysics.ArticulationRootAPI.Apply(stage.GetPrimAtPath("/World/arm/joints/elbow"))
    hinge = check.robot_articulation_root_check(stage, "/World/arm")
    assert hinge["roots"][0]["verdict"] == "on a joint" and "only a fixed joint" in hinge["findings"][0], hinge


def test_overlapping_finger_explodes_only_with_self_collision_on():
    on = check.robot_collision_check(_arm(finger=True), "/World/arm")
    pairs = {frozenset((item["a"].rsplit("/", 1)[-1], item["b"].rsplit("/", 1)[-1])) for item in on["overlaps"]}
    assert frozenset(("upper", "finger")) in pairs and on["self_collision"] is True, on["overlaps"]
    text = " ".join(on["findings"])
    assert "exploding robot" in text and "finger: contact part with convexHull" in text, text
    rows = {row["link"].rsplit("/", 1)[-1]: row for row in on["colliders"]}
    assert rows["upper"]["solidity"] > 0.9 and rows["finger"]["solidity"] < 0.75, rows  # box convex, jaw concave
    assert "concave" not in rows["upper"]["verdict"] and on["concave_links"] is None
    off = check.robot_collision_check(_arm(finger=True, root_on_joint=False, self_collision=False), "/World/arm")
    assert off["overlaps"] == [] and off["self_collision"] is False


def test_a_round_convex_part_counts_as_solid():
    import math

    stage = Usd.Stage.CreateInMemory()
    mesh = UsdGeom.Mesh.Define(stage, "/World/link")
    sides = 32
    ring = [(math.cos(2 * math.pi * i / sides) * 0.05, math.sin(2 * math.pi * i / sides) * 0.05) for i in range(sides)]
    mesh.CreatePointsAttr([Gf.Vec3f(x, y, z) for z in (0.0, 0.3) for x, y in ring])
    counts = [4] * sides + [sides, sides]
    indices = [v for i in range(sides) for v in (i, (i + 1) % sides, sides + (i + 1) % sides, sides + i)]
    indices += list(reversed(range(sides))) + [sides + i for i in range(sides)]
    mesh.CreateFaceVertexCountsAttr(counts)
    mesh.CreateFaceVertexIndicesAttr(indices)
    assert check._mesh_solidity(mesh.GetPrim()) > 0.9


def test_make_collider_sdf_applies_physx_sdf_api():
    stage = Usd.Stage.CreateInMemory()
    mesh = _box_mesh(stage, "/World/finger", (0, 0, 0))
    preview = physics.make_collider(stage, "/World/finger", approximation="sdf")
    assert preview["ok"] and any("SDF" in note for note in preview["notes"]), preview
    result = physics.make_collider(stage, "/World/finger", approximation="sdf", dry_run=False)
    assert result["ok"], result
    prim = mesh.GetPrim()
    assert physics._has_api(prim, "PhysxSDFMeshCollisionAPI")  # unregistered outside Kit: read from the list op
    assert prim.GetAttribute("physics:approximation").Get() == "sdf"
    assert not any("still lacks" in text for text in result["warnings"]), result  # the post-write check finds it
    again = physics.make_collider(stage, "/World/finger", approximation="sdf")
    assert {"kind": "api", "path": "/World/finger", "name": "PhysxSDFMeshCollisionAPI",
            "reason": "already applied"} in again["unchanged"], again  # a second run has nothing left to apply
