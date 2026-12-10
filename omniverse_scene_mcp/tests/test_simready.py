"""Course step 3: SimReady validation/packaging, remote server check, camera maths, sensor mounts."""

from __future__ import annotations

import math
import socket
import tempfile
from pathlib import Path

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("pxr not available")

from omniverse_scene_mcp import features, simready as sr
from omniverse_scene_mcp.isaac_course import isaac_root


def test_camera_math_matches_the_course_numbers():
    spec = sr.camera_math(hfov_deg=62, width_px=1920, height_px=1080, cam_height_m=0.256)
    assert (spec["focal_mm"], spec["v_aperture_mm"], round(spec["vfov_deg"], 1)) == (17.437, 11.787, 37.3), spec
    assert spec["nearest_floor_m"] == 0.76
    assert sr.camera_math(focal_mm=17.437)["hfov_deg"] == 62.0014
    assert sr.camera_math(hfov_deg=62, width_px=1920, height_px=1080, cam_height_m=0.256,
                          pitch_down_deg=20)["nearest_floor_m"] == 0.32
    assert round(sr.camera_math(hfov_deg=62, width_px=1280, height_px=720, object_size_m=0.12,
                                distance_m=1)["object_width_px"]) == 128
    ray = sr.camera_math(hfov_deg=62, width_px=640, height_px=360, box_row_px=223.5, pitch_down_deg=4.12,
                         cam_height_m=0.248, target_height_m=0.0485)
    assert (ray["fx_px"], ray["ray_deg"], ray["ground_range_m"]) == (532.6, 4.67, 1.29)
    assert not sr.camera_math()["ok"]
    assert sr.camera_math(hfov_deg=62, width_px=640, height_px=360, box_row_px=100, cam_height_m=0.25)["ground_range_m"] is None


def _duck_with_sensors() -> Usd.Stage:
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Z")
    for name, z in (("trunk", 0.2), ("head", 0.3)):
        UsdGeom.Xform.Define(stage, f"/Duck/{name}").AddTranslateOp().Set(Gf.Vec3d(0, 0, z))
        UsdPhysics.RigidBodyAPI.Apply(stage.GetPrimAtPath(f"/Duck/{name}"))
    joint = UsdPhysics.RevoluteJoint.Define(stage, "/Duck/head_pitch")
    joint.CreateBody0Rel().SetTargets(["/Duck/trunk"])
    joint.CreateBody1Rel().SetTargets(["/Duck/head"])
    stage.DefinePrim("/Duck/trunk/imu/Imu", "IsaacImuSensor")
    side = UsdGeom.Xform.Define(stage, "/Duck/head/head_imu")
    side.AddRotateYOp().Set(-90.0)  # mounted sideways: its +X points up
    stage.DefinePrim("/Duck/head/head_imu/Imu", "IsaacImuSensor")
    cam = UsdGeom.Camera.Define(stage, "/Duck/head/head_camera/Camera")
    cam.CreateFocalLengthAttr(17.437)
    cam.CreateHorizontalApertureAttr(20.955)
    cam.AddOrientOp().Set(Gf.Quatf(-0.5, -0.5, 0.5, 0.5))  # the course's mount: looks along +X, +Z up
    stage.DefinePrim("/Duck/loose_imu", "IsaacImuSensor")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/Duck"))
    return stage


def test_sensor_mount_check_links_axes_and_gravity():
    result = sr.sensor_mount_check(_duck_with_sensors())
    rows = {row["sensor"]: row for row in result["sensors"]}
    trunk, head = rows["/Duck/trunk/imu/Imu"], rows["/Duck/head/head_imu/Imu"]
    assert trunk["link"] == "/Duck/trunk" and trunk["moved_by_joints"] == []
    assert trunk["expected_at_rest_m_s2"] == {"x": 0.0, "y": 0.0, "z": 9.81}
    assert head["moved_by_joints"] == ["head_pitch"]
    assert head["expected_at_rest_m_s2"]["x"] == 9.81 and head["up_is_imu_axis"] == "+X"
    camera = rows["/Duck/head/head_camera/Camera"]
    assert (camera["looks_along_world"], camera["image_up_world"], camera["hfov_deg"]) == ("+X", "+Z", 62.0)
    assert any("loose_imu" in f and "not under any rigid body" in f for f in result["findings"])


def test_remote_check_reports_a_closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    result = sr.isaac_remote_check(port=port)
    assert result["ok"] and not result["listening"]
    assert "Cannot connect" in result["plain"] and "authentication" in result["security"]


def test_simready_package_refuses_a_folder_with_old_files():
    out = Path(tempfile.mkdtemp())
    (out / "old.txt").write_text("x", encoding="utf-8")
    result = sr.simready_package(str(out / "missing.usd"), str(out), dry_run=False)
    assert not result.get("written")
    assert any("Source not found" in w for w in result["warnings"])
    assert any("RC.001" in w for w in result["warnings"])


def test_simready_validate_props_on_the_course_ball():
    root = isaac_root(None)
    ball = Path(__file__).resolve().parents[2] / "microduck" / "authoring" / "reference" / "ball.usda"
    if root is None or not (root / "exts" / "isaacsim.asset.validation").is_dir() or not ball.is_file():
        return  # needs Isaac Sim 6.2 and the course files (laptop / PC only)
    result = sr.simready_validate(str(ball), profile="props")
    assert result["ok"], result
    assert result["summary"] == {"Pass": 33, "Fail": 4}
    assert sorted(r["code"] for r in result["rows"]) == ["GSP.001", "ISA.001", "RB.MB.001", "VG.MESH.001"]
    assert "fix now" not in result["groups"]


def test_profile_aliases_and_registration():
    assert sr._profile_id("Props") == "Prop-Robotics-Isaac" and sr._profile_id("robot") == "Robot-Body-Isaac"
    assert sr._profile_id("Robot-Body-Runnable") == "Robot-Body-Runnable"
    assert features.FEATURES["simready_package"].mutates
    assert not features.FEATURES["simready_validate"].mutates
    assert features.FEATURES["sensor_mount_check"].location == "stage"
    assert math.isclose(sr.camera_math(hfov_deg=90, width_px=2)["fx_px"], 1.0)
