"""instance_edit_help on a real instanced stage (the 'instance proxies' error from the CAD project)."""

from __future__ import annotations

import tempfile
from pathlib import Path

try:
    from pxr import Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import features, instance_help


def test_instance_help_names_the_top_prim_the_copies_and_both_fixes():
    with tempfile.TemporaryDirectory() as tmp:
        part = Usd.Stage.CreateNew(str(Path(tmp) / "panel.usda"))
        UsdGeom.Xform.Define(part, "/Panel")
        UsdGeom.Mesh.Define(part, "/Panel/PolyShape")
        part.SetDefaultPrim(part.GetPrimAtPath("/Panel"))
        part.GetRootLayer().Save()
        stage = Usd.Stage.CreateInMemory()
        for i in range(3):
            prim = stage.DefinePrim(f"/World/tn__SidePanelCover_{i}")
            prim.GetReferences().AddReference(str(Path(tmp) / "panel.usda"))
            prim.SetInstanceable(True)
        UsdGeom.Xform.Define(stage, "/World/Plain")
        result = instance_help.instance_edit_help(stage, "/World/tn__SidePanelCover_1/PolyShape")
        assert result["is_instance_part"] and result["instance_top_prim"] == "/World/tn__SidePanelCover_1", result
        assert result["copies_sharing_it"] == 3 and len(result["fixes"]) == 2
        assert "instance proxies" in result["why"] and "Untick Instanceable" in result["fixes"][0]["fix"]
        top = instance_help.instance_edit_help(stage, "/World/tn__SidePanelCover_0")
        assert top["is_instance_part"] is False and "top prim" in top["plain"]
        assert instance_help.instance_edit_help(stage, "/World/Plain")["is_instance_part"] is False
        assert instance_help.instance_edit_help(stage, "/World/Nope")["ok"] is False
    assert features.FEATURES["instance_edit_help"].mutates is False


def test_fix_two_really_works_only_with_stronger_than_descendants():
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "panel.usda")
        asset = Usd.Stage.CreateNew(path)
        UsdGeom.Xform.Define(asset, "/Panel")
        mesh = UsdGeom.Mesh.Define(asset, "/Panel/PolyShape")
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(UsdShade.Material.Define(asset, "/Panel/Looks/White"))
        asset.SetDefaultPrim(asset.GetPrimAtPath("/Panel"))
        asset.GetRootLayer().Save()
        stage = Usd.Stage.CreateInMemory()
        for i in range(2):
            prim = stage.DefinePrim(f"/World/Cover_{i}")
            prim.GetReferences().AddReference(path)
            prim.SetInstanceable(True)
        red = UsdShade.Material.Define(stage, "/World/Looks/Red")
        top = stage.GetPrimAtPath("/World/Cover_0")

        def bound(i):
            part = stage.GetPrimAtPath(f"/World/Cover_{i}/PolyShape")
            return str(UsdShade.MaterialBindingAPI(part).ComputeBoundMaterial()[0].GetPath())

        UsdShade.MaterialBindingAPI.Apply(top).Bind(red)  # default strength: the part keeps its own material
        assert bound(0).endswith("White")
        UsdShade.MaterialBindingAPI.Apply(top).Bind(red, bindingStrength=UsdShade.Tokens.strongerThanDescendants)
        assert bound(0) == "/World/Looks/Red" and bound(1).endswith("White")  # only that copy changes
