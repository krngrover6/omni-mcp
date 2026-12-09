"""demo_ready_check: a clean scene is ready; internet MDL = risk; missing texture = risk; missing USD file and an
empty reference = blocker; Composer's .metricsAssembler helper layers are never called missing."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from omniverse_scene_mcp import features
from omniverse_scene_mcp.demo_ready import demo_ready_check


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _scene(folder: Path, broken: bool):
    from pxr import Sdf, Usd, UsdGeom, UsdShade

    stage = Usd.Stage.CreateNew(str(folder / "scene.usda"))
    UsdGeom.Cube.Define(stage, "/World/Box")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    stage.GetRootLayer().subLayerPaths.append("./UnitsAdjust-abc.metricsAssembler")  # Composer helper
    if broken:
        shader = UsdShade.Shader.Define(stage, "/World/Looks/Paint/Shader")
        shader.SetSourceAsset(Sdf.AssetPath("https://example.s3.amazonaws.com/Materials/Paint.mdl"), "mdl")
        tex = UsdShade.Shader.Define(stage, "/World/Looks/Paint/Tex")
        tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("./textures/missing.png"))
        stage.DefinePrim("/World/Gone").GetReferences().AddReference("./gone.usda")
        empty = Usd.Stage.CreateNew(str(folder / "nodefault.usda"))
        empty.DefinePrim("/Thing", "Xform")
        empty.Save()
        stage.DefinePrim("/World/Empty").GetReferences().AddReference("./nodefault.usda")
    stage.Save()
    return folder / "scene.usda"


def test_clean_scene_is_ready_and_helper_layer_is_not_missing():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            result = demo_ready_check(str(_scene(Path(tmp), broken=False)), gpu=False)
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)
    assert result["ok"] and result["verdict"] == "ready", result
    assert not result["findings"], result["findings"]


def test_broken_scene_lists_blockers_first():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            result = demo_ready_check(str(_scene(Path(tmp), broken=True)), budget_gb=64)
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)
    assert result["ok"] and result["verdict"] == "not_ready", result
    severities = [f["severity"] for f in result["findings"]]
    assert severities == sorted(severities, key={"blocker": 0, "risk": 1, "note": 2}.get)
    text = " | ".join(f["severity"] + ": " + f["what"] for f in result["findings"])
    assert "blocker: 1 USD file(s) missing" in text and "gone.usda" in text, text
    assert "EMPTY" in text, text
    assert "risk: 1 file(s) load from the internet (Paint.mdl" in text, text
    assert "risk: 1 texture/MDL file(s) missing" in text, text
    assert "metricsAssembler" not in text
    assert "GPU memory" in result["checked"]


def test_bad_input_and_registration():
    assert not demo_ready_check("C:/nowhere/none.usda")["ok"]
    assert features.FEATURES["demo_ready_check"].location == "local"
