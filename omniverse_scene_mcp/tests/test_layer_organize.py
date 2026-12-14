"""layer_organize_plan: workstream counts for one layer."""
from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import layer_organize as O


def test_counts_each_workstream():
    s = Usd.Stage.CreateInMemory()
    cube = UsdGeom.Cube.Define(s, "/World/Box")
    cube.GetSizeAttr().Set(2.0)
    cube.AddTranslateOp().Set(Gf.Vec3d(1, 0, 0))
    mat = UsdShade.Material.Define(s, "/World/Looks/Red")
    UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(mat)
    UsdLux.SphereLight.Define(s, "/World/Lamp").CreateIntensityAttr(500.0)
    UsdPhysics.RigidBodyAPI.Apply(cube.GetPrim()).CreateRigidBodyEnabledAttr(True)
    s.OverridePrim("/World/Fence").SetInstanceable(True)
    r = O.layer_organize_plan(s)
    ws = {w["workstream"]: w for w in r["workstreams"]}
    assert ws["looks"]["opinions"] >= 1 and ws["looks"]["prims_defined"] == 1
    assert ws["layout"]["opinions"] >= 3  # translate + xformOpOrder + instanceable
    assert ws["lighting"]["opinions"] == 1 and ws["physics"]["opinions"] == 1
    assert ws["geometry"]["opinions"] == 1  # size
    assert "mixes" in r["plain"]
    assert not O.layer_organize_plan(s, "nope.usda")["ok"]
