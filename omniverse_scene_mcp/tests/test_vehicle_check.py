"""vehicle_symmetry_check on small built cars (Z up, metres), modelled on the Toyota WASD car."""

from __future__ import annotations

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import features, vehicle_check


def _car(left_x=-0.95, left_mass=25.0, left_speed=-10.0, com=None):
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    body = UsdGeom.Xform.Define(stage, "/World/Car").GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(body)
    mass = UsdPhysics.MassAPI.Apply(body)
    mass.CreateMassAttr(1500.0)
    if com is not None:
        mass.CreateCenterOfMassAttr(Gf.Vec3f(*com))
    for name, x, y, wheel_mass, speed in (("r_1", 0.95, 1.4, 25.0, 10.0), ("r_02", left_x, 1.4, left_mass, left_speed)):
        wheel = UsdGeom.Xform.Define(stage, f"/World/wheels/{name}")
        wheel.AddTranslateOp().Set(Gf.Vec3d(x, y, 0.34))
        UsdPhysics.RigidBodyAPI.Apply(wheel.GetPrim())
        UsdPhysics.MassAPI.Apply(wheel.GetPrim()).CreateMassAttr(wheel_mass)
        tyre = UsdGeom.Sphere.Define(stage, f"/World/wheels/{name}/Sphere")
        tyre.CreateRadiusAttr(0.34)
        UsdPhysics.CollisionAPI.Apply(tyre.GetPrim())
        joint = UsdPhysics.RevoluteJoint.Define(stage, f"/World/Car/joint_{name}")
        joint.CreateAxisAttr("X")
        joint.CreateBody0Rel().SetTargets(["/World/Car"])
        joint.CreateBody1Rel().SetTargets([f"/World/wheels/{name}"])
        drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
        drive.CreateTargetVelocityAttr(speed)
        drive.CreateDampingAttr(1000.0)
    return stage


def test_a_symmetric_car_is_clean():
    result = vehicle_check.vehicle_symmetry_check(_car(com=(0, 0, 0.5)))
    assert result["sideways_axis"] == "X" and result["main_body"] == "/World/Car", result
    assert result["findings"] == [] and "match" in result["plain"]


def test_offset_mass_speed_and_missing_centre_of_mass_are_found():
    result = vehicle_check.vehicle_symmetry_check(_car(left_x=-0.925, left_mass=30.0, left_speed=-9.0))
    text = " ".join(result["findings"])
    assert "r_1 / r_02: not mirror images: 25.0 mm" in text and "12.5 mm off the body centre along X" in text, text
    assert "mass 25.0 vs 30.0" in text and "different speeds" in text and "no centre of mass authored" in text
    assert features.FEATURES["vehicle_symmetry_check"].mutates is False
    # The suggested centre of mass sits over the wheel pairs' middle: right +0.95, left -0.925 -> +12.5 mm on X.
    com = result["suggested_centre_of_mass"]
    assert abs(com["value_local"][0] - 0.0125) < 1e-3 and com["world_m"][0] == 0.0125, com
    assert "Try Mass > Center of Mass" in text
