"""safe_edit.writes_to on a real USD stage: the Day 4 trap (radius 90 in the weaker layout layer, 30 still shown)."""

from __future__ import annotations

import asyncio

try:
    from pxr import Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import layer_manager, safe_edit


def _day4_stage():
    root = Sdf.Layer.CreateAnonymous("Day04.usda")
    lighting = Sdf.Layer.CreateAnonymous("day04_lighting.usda")
    layout = Sdf.Layer.CreateAnonymous("day04_layout.usda")
    asset = Sdf.Layer.CreateAnonymous("crate.usda")
    root.subLayerPaths.append(lighting.identifier)
    root.subLayerPaths.append(layout.identifier)
    stage = Usd.Stage.Open(root)
    stage.SetEditTarget(Usd.EditTarget(root))
    UsdGeom.Sphere.Define(stage, "/World/Ball")  # radius only in lighting, like the yellow/90 test
    stage.SetEditTarget(Usd.EditTarget(lighting))
    stage.OverridePrim("/World/Ball").CreateAttribute("radius", Sdf.ValueTypeNames.Double).Set(30.0)
    stage.SetEditTarget(Usd.EditTarget(root))
    spin = stage.GetPrimAtPath("/World/Ball").CreateAttribute("spin", Sdf.ValueTypeNames.Double)
    spin.Set(0.0, 0)
    spin.Set(90.0, 24)
    crate_stage = Usd.Stage.Open(asset)
    UsdGeom.Xform.Define(crate_stage, "/Crate")
    UsdGeom.Cube.Define(crate_stage, "/Crate/Lid")
    asset.defaultPrim = "Crate"
    stage.DefinePrim("/World/Crate").GetReferences().AddReference(asset.identifier)
    stage.SetEditTarget(Usd.EditTarget(layout))
    return stage, (root, lighting, layout, asset, crate_stage)


def _call(stage):
    async def call(name, arguments):
        if name == "scene_layers":
            return layer_manager.layer_stack(stage)
        if name == "scene_where_is":
            return layer_manager.where_is(stage, arguments["prim_path"], arguments.get("attribute"))
        raise AssertionError(name)

    return call


def test_writes_to_names_the_file_and_the_stronger_layer_that_hides_the_change():
    stage, _keep = _day4_stage()
    call = _call(stage)
    info = asyncio.run(safe_edit.writes_to(call, "scene_set_attribute",
                                           {"path": "/World/Ball", "name": "radius", "value": 90}, ["/World/Ball"]))
    assert info["layer"].startswith("day04_layout"), info
    assert any("day04_lighting" in w and "will NOT show" in w for w in info["warnings"]), info
    assert "day04_lighting" in info["plain"]
    # The strongest layer: nothing hides it.
    stage.SetEditTarget(Usd.EditTarget(stage.GetRootLayer()))
    info = asyncio.run(safe_edit.writes_to(call, "scene_set_attribute",
                                           {"path": "/World/Ball", "name": "radius", "value": 90}, ["/World/Ball"]))
    assert info["warnings"] == [] and "Nothing stronger hides it" in info["plain"], info
    # Animated attribute: a plain value is hidden by the keys.
    info = asyncio.run(safe_edit.writes_to(call, "scene_set_attribute",
                                           {"path": "/World/Ball", "name": "spin", "value": 45}, ["/World/Ball"]))
    assert any("animated" in w for w in info["warnings"]), info
    # A referenced prim: the change is an override, the asset file stays untouched.
    info = asyncio.run(safe_edit.writes_to(call, "scene_move",
                                           {"path": "/World/Crate/Lid", "translation": [1, 0, 0]}, ["/World/Crate/Lid"]))
    assert any("crate" in n and "stays untouched" in n for n in info["notes"]), info


def test_writes_to_returns_none_when_the_layers_cannot_be_read():
    async def broken(name, arguments):
        raise RuntimeError("bridge down")

    assert asyncio.run(safe_edit.writes_to(broken, "scene_move", {"path": "/A"}, ["/A"])) is None
