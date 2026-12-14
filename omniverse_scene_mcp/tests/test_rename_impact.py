"""rename_impact: pointers, layers with notes, defaultPrim, and blockers."""
from __future__ import annotations

try:
    from pxr import Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import rename_impact as R


def test_pointers_layers_and_default_prim():
    sub = Sdf.Layer.CreateAnonymous("looks.usda")
    root = Sdf.Layer.CreateAnonymous("root.usda")
    root.subLayerPaths.append(sub.identifier)
    s = Usd.Stage.Open(root)
    UsdGeom.Xform.Define(s, "/World")
    s.SetDefaultPrim(s.GetPrimAtPath("/World"))
    red = UsdShade.Material.Define(s, "/World/Looks/Red")
    body = UsdGeom.Cube.Define(s, "/World/Car/Body")
    UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(red)
    UsdPhysics.RevoluteJoint.Define(s, "/World/Joint").CreateBody0Rel().SetTargets(["/World/Car/Body"])
    with Usd.EditContext(s, sub):
        s.OverridePrim("/World/Car").CreateAttribute("note", Sdf.ValueTypeNames.String).Set("x")
    r = R.rename_impact(s, "/World/Car")
    kinds = sorted(p["what"] for p in r["pointed_at_by"])
    assert r["verdict"] == "check" and kinds == ["physics joint body"]
    assert {x["layer"] for x in r["layers_with_notes"]} == {"root.usda", "looks.usda"}
    mat = R.rename_impact(s, "/World/Looks/Red")
    assert mat["pointed_at_by"][0]["what"] == "material binding"
    assert any("defaultPrim" in t for t in R.rename_impact(s, "/World")["other"])
    UsdGeom.Xform.Define(s, "/World/Lonely")
    assert R.rename_impact(s, "/World/Lonely")["verdict"] == "safe"
    assert not R.rename_impact(s, "/Nope")["ok"]


def test_blocked_when_defined_in_referenced_file():
    asset = Sdf.Layer.CreateAnonymous("asset.usda")
    a = Usd.Stage.Open(asset)
    UsdGeom.Xform.Define(a, "/Robot/Arm")
    asset.defaultPrim = "Robot"
    s = Usd.Stage.CreateInMemory()
    s.DefinePrim("/World/Robot").GetReferences().AddReference(asset.identifier)
    s.OverridePrim("/World/Robot/Arm").CreateAttribute("note", Sdf.ValueTypeNames.Int).Set(1)
    r = R.rename_impact(s, "/World/Robot/Arm")
    assert r["verdict"] == "blocked" and "DEFINED in another file" in r["blockers"][0]
    assert R.rename_impact(s, "/World/Robot")["verdict"] in ("safe", "check")
