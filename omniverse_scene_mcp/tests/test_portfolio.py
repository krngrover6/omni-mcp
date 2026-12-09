"""portfolio turntable: the camera orbits and looks at the target's centre, writes only to the session layer, and
restore puts the session layer back exactly."""

from __future__ import annotations

import math

from omniverse_scene_mcp import features, portfolio


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _stage(up: str):
    from pxr import Gf, Usd, UsdGeom

    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, up)
    cube = UsdGeom.Cube.Define(stage, "/World/Car")
    cube.GetSizeAttr().Set(2.0)
    UsdGeom.Xformable(cube).AddTranslateOp().Set(Gf.Vec3d(5, 1, 0))
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        camera = UsdGeom.Camera.Define(stage, "/OmniverseKit_Persp")
        UsdGeom.Xformable(camera).AddTranslateOp().Set(Gf.Vec3d(0, 0, 50))
    return stage


def test_orbit_looks_at_the_centre_and_restore_cleans_up():
    _require_pxr()
    from pxr import Gf, Usd, UsdGeom

    for up in ("Y", "Z"):
        stage = _stage(up)
        session_before = stage.GetSessionLayer().ExportToString()
        root_before = stage.GetRootLayer().ExportToString()
        for index in (0, 9, 18):
            result = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", index, 36, 20.0, 1.2)
            assert result["ok"], result
            camera = UsdGeom.Camera(stage.GetPrimAtPath("/OmniverseKit_Persp"))
            world = UsdGeom.Xformable(camera).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
            eye = world.ExtractTranslation()
            forward = world.TransformDir(Gf.Vec3d(0, 0, -1)).GetNormalized()
            to_centre = (Gf.Vec3d(5, 1, 0) - eye).GetNormalized()
            assert Gf.Dot(forward, to_centre) > 0.9999, (up, index, forward, to_centre)
            assert math.isclose((Gf.Vec3d(5, 1, 0) - eye).GetLength(), result["distance_m"] / 0.01, rel_tol=0.02)
            up_index = 1 if up == "Y" else 2
            assert eye[up_index] > Gf.Vec3d(5, 1, 0)[up_index]  # 20 degrees above the car's centre
        assert stage.GetRootLayer().ExportToString() == root_before  # the user's file untouched
        back = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", restore=True)
        assert back["restored"]
        assert stage.GetSessionLayer().ExportToString() == session_before
        assert not portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", restore=True)["restored"]


def test_bad_inputs_and_registration():
    _require_pxr()
    stage = _stage("Y")
    assert not portfolio.pose_camera(stage, "/Nope", "/World/Car")["ok"]
    assert not portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Nope")["ok"]
    assert not portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", index=40, frames=36)["ok"]
    assert features.FEATURES["turntable_pose"].location == "kit"


def test_wide_viewport_moves_the_camera_back():
    _require_pxr()
    stage = _stage("Y")
    normal = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", 0, 36, 20.0, 1.2)["distance_m"]
    wide = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", 0, 36, 20.0, 1.2,
                                 aspect=877 / 346)["distance_m"]
    assert wide > normal * 1.4, (normal, wide)
    portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", restore=True)


def test_no_lights_note_on_the_first_picture():
    _require_pxr()
    from pxr import UsdLux

    stage = _stage("Y")
    first = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", 0, 36)
    assert first["lights"] == 0 and "no lights" in first["light_note"]
    assert "lights" not in portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", 1, 36)
    UsdLux.DistantLight.Define(stage, "/World/Sun")
    lit = portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", 0, 36)
    assert lit["lights"] == 1 and "light_note" not in lit
    portfolio.pose_camera(stage, "/OmniverseKit_Persp", "/World/Car", restore=True)
