"""layer_dead_opinions (shown / hidden / duplicate / orphan) and material_where_used."""
from __future__ import annotations

try:
    from pxr import Sdf, Usd, UsdGeom, UsdShade, Vt
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import layer_insight as L


def _day04_like() -> Usd.Stage:
    weak = Sdf.Layer.CreateAnonymous("layout.usda")
    weak.ImportFromString("""#usda 1.0
over "World"
{
    over "Ball"
    {
        double radius = 90
        double size = 7
    }
    over "Gone"
    {
        double radius = 5
    }
}
""")
    root = Sdf.Layer.CreateAnonymous("root.usda")
    root.ImportFromString("""#usda 1.0
def Xform "World"
{
    def Sphere "Ball"
    {
        double radius = 30
    }
}
""")
    root.subLayerPaths.append(weak.identifier)
    stage = Usd.Stage.Open(root)
    stage._keep = weak  # keep the anonymous sublayer alive
    return stage


def test_hidden_shown_and_orphans():
    s = _day04_like()
    r = L.layer_dead_opinions(s, "layout.usda")
    assert r["ok"] and r["hidden"] == 1, r
    hid = r["hidden_values"][0]
    assert hid["property"] == "/World/Ball.radius" and hid["this_layer_value"] == 90.0
    assert hid["shown_value"] == 30.0 and hid["hidden_by"].startswith("root")
    assert r["showing"] == 1  # the size it adds shows
    assert any("Gone" in o.get("property", "") for o in r["does_nothing"])
    assert L.layer_dead_opinions(s, "root.usda")["hidden"] == 0
    assert not L.layer_dead_opinions(s, "nope.usda")["ok"]


def test_same_value_counts_as_harmless_duplicate():
    s = _day04_like()
    weak = s._keep
    weak.GetAttributeAtPath("/World/Ball.radius").default = 30.0
    r = L.layer_dead_opinions(s, "layout.usda")
    assert r["hidden"] == 0 and r["same_value_duplicates"] == 1


def test_material_where_used_direct_inherited_subset():
    s = Usd.Stage.CreateInMemory()
    red = UsdShade.Material.Define(s, "/World/Looks/Red")
    car = UsdGeom.Xform.Define(s, "/World/Car")
    UsdShade.MaterialBindingAPI.Apply(car.GetPrim()).Bind(red)
    UsdGeom.Mesh.Define(s, "/World/Car/Door")
    UsdGeom.Mesh.Define(s, "/World/Car/Hood")
    wheel = UsdGeom.Mesh.Define(s, "/World/Wheel")
    sub = UsdGeom.Subset.CreateGeomSubset(UsdGeom.Imageable(wheel), "rim", "face", Vt.IntArray([0]), "materialBind")
    UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(red)
    UsdShade.Material.Define(s, "/World/Looks/Unused")
    r = L.material_where_used(s, "Red")
    assert r["direct_count"] == 1 and r["direct_bindings"][0]["prim"] == "/World/Car"
    assert r["inherited_shapes"] == 2 and r["subset_count"] == 1
    assert "not used" in L.material_where_used(s, "/World/Looks/Unused")["plain"]
    assert not L.material_where_used(s, "Nope")["ok"]
