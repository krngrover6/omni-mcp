"""camera_walk: turns face the next point, keys in time codes, one undo, both up axes."""
from __future__ import annotations

import math

from omniverse_scene_mcp import camera_walk, features


def approx(a, b, tol=1e-6):
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(approx(x, y, tol) for x, y in zip(a, b))
    return math.isclose(a, b, abs_tol=tol)


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _stage(up: str, mpu: float):
    try:
        from pxr import Usd, UsdGeom
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, up)
    UsdGeom.SetStageMetersPerUnit(stage, mpu)
    stage.SetTimeCodesPerSecond(60)
    stage.SetStartTimeCode(0)
    stage.SetEndTimeCode(100)
    UsdGeom.Xform.Define(stage, "/World")
    return stage


def test_z_up_metres_like_the_hospital_tour():
    stage = _stage("Z", 1.0)
    points = [[7.26, -1.5, 0], [7.26, 3.5, 0], [-2, 3.5, 0], [-2, 9, 0]]
    preview = camera_walk.camera_walk(stage, points)
    assert preview["ok"] and preview["dry_run"] and not stage.GetPrimAtPath("/World/WalkCam")
    assert approx(preview["plan"]["walk_metres"], 5 + 9.26 + 5.5, 0.01)
    assert preview["warnings"] and "End box" in preview["warnings"][0]
    done = camera_walk.camera_walk(stage, points, dry_run=False)
    assert done["ok"] and done["check"]["ok"] and done["check"]["legs_checked"] == 3, done
    body = stage.GetPrimAtPath("/World/WalkCam")
    rotate = body.GetAttribute("xformOp:rotateXYZ")
    # first leg walks +Y: yaw 0; then turn LEFT to walk -X: +90 (the user's own rule: turn left = Z +90)
    yaws = [rotate.Get(t)[2] for t in rotate.GetTimeSamples()]
    assert approx(yaws[0], 0, 1e-4) and approx(yaws[2], 90, 1e-4), yaws
    eye = stage.GetPrimAtPath("/World/WalkCam/Cam").GetAttribute("xformOp:translate").Get()
    assert approx(tuple(eye), (0, 0, 1.6))


def test_y_up_centimetres_and_undo():
    from omniverse_scene_mcp import undo
    from omniverse_scene_mcp.kit_commands import run_undoable  # noqa: F401 - same path the tool uses

    stage = _stage("Y", 0.01)
    stack = undo.UndoStack()
    points = [[0, 0, 0], [0, 0, -500], [300, 0, -500]]
    kwargs = {"undo_stack": stack}
    done = camera_walk.camera_walk(stage, points, path="/World/Tour", speed_m_s=1.0, dry_run=False, **kwargs)
    assert done["ok"] and done["check"]["ok"], done
    # 5 m at 1 m/s = 300 time codes at 60 tcps, then a 90 degree turn = 1 s = 60, then 3 m = 180
    assert done["plan"]["time_codes"] == [0.0, 540.0]
    eye = stage.GetPrimAtPath("/World/Tour/Cam").GetAttribute("xformOp:translate").Get()
    assert approx(tuple(eye), (0, 160, 0))
    assert len(stack) == 1
    result = stack.undo_last(stage=stage, dry_run=False)
    assert result.get("ok", True) and not stage.GetPrimAtPath("/World/Tour"), result


def test_refuses_bad_input():
    stage = _stage("Z", 1.0)
    assert not camera_walk.camera_walk(stage, [[0, 0, 0]])["ok"]
    assert not camera_walk.camera_walk(stage, [[0, 0, 0], [0.01, 0, 0]])["ok"]  # 1 cm: same spot
    assert not camera_walk.camera_walk(stage, [[0, 0, 0], [1, 0, 0]], path="/Nope/Cam")["ok"]
    assert features.FEATURES["camera_walk"].location == "stage"


def test_points_can_be_prims():
    _require_pxr()
    from pxr import Gf, UsdGeom

    stage = _stage("Z", 1.0)

    door = UsdGeom.Xform.Define(stage, "/World/Door")
    door.AddTranslateOp().Set(Gf.Vec3d(0, 5, 0))
    box = UsdGeom.Cube.Define(stage, "/World/Box")  # size 2: centre (4, 5, 1), floor z = 0
    box.AddTranslateOp().Set(Gf.Vec3d(4, 5, 1))
    result = camera_walk.camera_walk(stage, [[0, 0, 0], "/World/Door", "/World/Box"])
    assert result["ok"], result
    assert result["plan"]["points_from_prims"] == {"/World/Door": [0.0, 5.0, 0.0], "/World/Box": [4.0, 5.0, 0.0]}
    assert any("THROUGH" in w for w in result["warnings"])
    assert not camera_walk.camera_walk(stage, [[0, 0, 0], "/World/Nothing"])["ok"]


def test_an_empty_leftover_over_does_not_block():
    stage = _stage("Z", 1.0)
    stage.OverridePrim("/World/WalkCam")  # what Composer left in its session layer after an undo
    assert camera_walk.camera_walk(stage, [[0, 0, 0], [0, 3, 0]], dry_run=False)["ok"]
    assert not camera_walk.camera_walk(stage, [[0, 0, 0], [0, 3, 0]])["ok"]  # now a real rig: refused
