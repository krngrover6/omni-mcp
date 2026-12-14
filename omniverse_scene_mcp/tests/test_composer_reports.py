"""composer_file_info / camera_report / transform_audit on small in-memory scenes."""
from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import composer_reports as c


def test_file_info_reads_composer_settings_and_traps():
    s = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(s, "/World")
    layer = s.GetRootLayer()
    layer.customLayerData = {
        "cameraSettings": {"boundCamera": "/World/GoneCam", "Perspective": {"position": Gf.Vec3d(1, 2, 3)}},
        "omni_layer": {"authoring_layer": "C:/nowhere/xyz_missing.usda", "muteness": {"C:/a/lighting.usda": True},
                       "locked": {}},
        "renderSettings": {"rtx:rendermode": "PathTracing", "rtx:other": 1.0},
    }
    r = c.composer_file_info(s)
    text = " ".join(r["findings"])
    assert "metersPerUnit is not written" in text and "upAxis is not written" in text
    assert "No defaultPrim" in text and "GoneCam" in text and "does not exist on this PC" in text
    assert "open MUTED" in text and r["layer_state"]["muted"] == ["C:/a/lighting.usda"]
    assert r["render_settings"]["explained"]["rtx:rendermode"]["value"] == "PathTracing"
    assert r["render_settings"]["count"] == 2
    UsdGeom.SetStageMetersPerUnit(s, 0.001)
    UsdGeom.SetStageUpAxis(s, UsdGeom.Tokens.z)
    s.SetDefaultPrim(s.GetPrimAtPath("/World"))
    r2 = c.composer_file_info(s)
    assert r2["labels"]["units"] == "millimetres" and "No defaultPrim" not in " ".join(r2["findings"])


def test_camera_report_fov_clipping_and_kit_cameras():
    s = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(s, 1.0)
    UsdGeom.Cube.Define(s, "/World/Big").GetSizeAttr().Set(100.0)
    cam = UsdGeom.Camera.Define(s, "/World/Cam")
    cam.GetFocalLengthAttr().Set(18.0)
    cam.GetHorizontalApertureAttr().Set(36.0)
    cam.GetClippingRangeAttr().Set(Gf.Vec2f(2.0, 50.0))
    UsdGeom.Camera.Define(s, "/OmniverseKit_Persp")
    r = c.camera_report(s)
    assert r["count"] == 1  # Kit's viewport camera is left out by default
    row = r["cameras"][0]
    assert row["fov_deg"][0] == 90.0 and row["clipping_m"] == [2.0, 50.0]
    assert any("Near clip" in n for n in row["notes"]) and any("Far clip" in n for n in row["notes"])
    assert row["vertical_fov_at_16x9_deg"] == 58.7
    assert c.camera_report(s, include_kit=True)["count"] == 2


def test_transform_audit_finds_each_kind():
    s = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(s, 1.0)
    m = UsdGeom.Xform.Define(s, "/Mirror")
    m.AddScaleOp().Set(Gf.Vec3d(-1, 1, 1))
    ign = UsdGeom.Xform.Define(s, "/Ignored")
    ign.AddTranslateOp().Set(Gf.Vec3d(1, 0, 0))
    ign.GetPrim().CreateAttribute("xformOp:rotateZ", Sdf.ValueTypeNames.Float).Set(45.0)  # not in the order
    r = UsdGeom.Xform.Define(s, "/Reset")
    r.SetResetXformStack(True)
    sh = UsdGeom.Xform.Define(s, "/Shear")
    sh.AddScaleOp().Set(Gf.Vec3d(2, 1, 1))
    kid = UsdGeom.Xform.Define(s, "/Shear/Kid")
    kid.AddRotateZOp().Set(30.0)
    far = UsdGeom.Xform.Define(s, "/Far")
    far.AddTranslateOp().Set(Gf.Vec3d(20000, 0, 0))
    piv = UsdGeom.Xform.Define(s, "/Pivot")
    piv.AddTranslateOp(opSuffix="pivot").Set(Gf.Vec3d(1, 0, 0))
    out = c.transform_audit(s)
    t = out["totals"]
    for kind in ("mirrored", "op_not_in_order", "reset_xform_stack", "shear_risk", "far_from_origin",
                 "pivot_unpaired"):
        assert t.get(kind) == 1, (kind, t)
    assert out["issues"]["op_not_in_order"][0]["path"] == "/Ignored"
    assert not c.transform_audit(s, "/Nope")["ok"]
