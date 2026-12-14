"""scene_report_card writes one HTML page with every section."""
from __future__ import annotations

import tempfile
from pathlib import Path

try:
    from pxr import Gf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import report_card as R


def test_report_card_sections():
    s = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(s, 1.0)
    UsdGeom.SetStageUpAxis(s, UsdGeom.Tokens.z)
    UsdGeom.Xform.Define(s, "/World")
    s.SetDefaultPrim(s.GetPrimAtPath("/World"))
    for name, x in (("A", 0), ("B", 0.5)):
        c = UsdGeom.Cube.Define(s, f"/World/{name}")
        c.AddTranslateOp().Set(Gf.Vec3d(x, 0, 1))
    cam = UsdGeom.Camera.Define(s, "/World/Cam")
    cam.GetClippingRangeAttr().Set(Gf.Vec2f(2.0, 100.0))
    with tempfile.TemporaryDirectory() as tmp:
        old, R.WORKSPACE = R.WORKSPACE, Path(tmp)
        try:
            r = R.scene_report_card(s, title="Test")
            page = Path(r["html"]).read_text(encoding="utf-8")
        finally:
            R.WORKSPACE = old
    for section in ("1. Basics", "2. What is in it", "3. Things to check", "4. Cameras", "5. Top parts",
                    "6. What the root layer holds", "7. Top view", "<svg"):
        assert section in page, section
    assert any("Near clip" in f for f in r["findings"]) and any("overlap" in f for f in r["findings"])
    assert "html" not in R.scene_report_card(s, write=False)
