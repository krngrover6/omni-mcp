"""variant_speed_test: value-only options are fast, reference options slow, an empty option that removes a big
subtree is called out; the session layer and the user's files come back exactly as they were."""

from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, variant_speed


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _stage(folder: Path):
    from pxr import Sdf, Usd, UsdGeom

    asset = Usd.Stage.CreateNew(str(folder / "wheel.usda"))
    UsdGeom.Xform.Define(asset, "/Wheel")
    for index in range(variant_speed.MANY_PRIMS + 20):
        UsdGeom.Cube.Define(asset, f"/Wheel/Bolt_{index}")
    asset.SetDefaultPrim(asset.GetPrimAtPath("/Wheel"))
    asset.Save()
    stage = Usd.Stage.CreateNew(str(folder / "car.usda"))
    car = UsdGeom.Xform.Define(stage, "/Car").GetPrim()
    body = UsdGeom.Cube.Define(stage, "/Car/Body")
    paint = car.GetVariantSets().AddVariantSet("paint")
    for option, colour in (("red", (1, 0, 0)), ("blue", (0, 0, 1))):
        paint.AddVariant(option)
        paint.SetVariantSelection(option)
        with paint.GetVariantEditContext():
            body.CreateDisplayColorAttr([colour])
    paint.SetVariantSelection("red")
    wheels = car.GetVariantSets().AddVariantSet("wheels")
    wheels.AddVariant("sport")
    wheels.AddVariant("none")
    wheels.SetVariantSelection("sport")
    with wheels.GetVariantEditContext():
        stage.DefinePrim("/Car/Wheel").GetReferences().AddReference("./wheel.usda")
    stage.GetRootLayer().Save()
    del Sdf
    return stage


def test_fast_slow_empty_and_nothing_left_behind():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        stage = _stage(Path(tmp))
        session_before = stage.GetSessionLayer().ExportToString()
        root_before = stage.GetRootLayer().ExportToString()
        result = variant_speed.variant_speed_test(stage, "/Car", repeats=2)
        assert result["ok"], result
        menus = {m["variant_set"]: {r["option"]: r for r in m["options"]} for m in result["menus"]}
        assert menus["paint"]["blue"]["verdict"] == "fast" and "value" in menus["paint"]["blue"]["why"]
        assert menus["wheels"]["sport"]["verdict"] == "slow" and menus["wheels"]["sport"]["content"]["references"] == 1
        assert menus["wheels"]["none"]["verdict"] == "slow" and "EMPTY" in menus["wheels"]["none"]["why"]
        assert menus["wheels"]["none"]["prims_change"] < -variant_speed.MANY_PRIMS
        assert stage.GetSessionLayer().ExportToString() == session_before
        assert stage.GetRootLayer().ExportToString() == root_before
        assert stage.GetPrimAtPath("/Car").GetVariantSet("wheels").GetVariantSelection() == "sport"
        only = variant_speed.variant_speed_test(stage, "/Car", variant_set="paint")
        assert [m["variant_set"] for m in only["menus"]] == ["paint"]


def test_bad_inputs_and_registration():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        stage = _stage(Path(tmp))
        assert not variant_speed.variant_speed_test(stage, "/Nope")["ok"]
        assert not variant_speed.variant_speed_test(stage, "/Car/Body")["ok"]
        assert not variant_speed.variant_speed_test(stage, "/Car", variant_set="seats")["ok"]
    assert features.FEATURES["variant_speed_test"].location == "stage"


def test_file_mode_guard_accepts_a_restored_session_layer_but_not_a_changed_one():
    _require_pxr()
    from pxr import Usd

    from omniverse_scene_mcp import file_stage

    with tempfile.TemporaryDirectory() as tmp:
        _stage(Path(tmp))
        path = str(Path(tmp) / "car.usda")
        with file_stage.readonly_stage(path) as stage:  # switches options in the session layer, then restores
            assert variant_speed.variant_speed_test(stage, "/Car")["ok"]
        try:
            with file_stage.readonly_stage(path) as stage:
                with Usd.EditContext(stage, stage.GetSessionLayer()):
                    stage.GetPrimAtPath("/Car").GetVariantSet("paint").SetVariantSelection("blue")
        except file_stage.ReadOnlyViolation:
            pass
        else:
            raise AssertionError("a session layer left changed must still trip the guard")
