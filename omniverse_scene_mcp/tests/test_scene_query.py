"""scene_query conditions and collection_report on a tiny scene."""
from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade, Vt
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import scene_query as q


def _scene() -> Usd.Stage:
    s = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(s, "/World")
    big = UsdGeom.Mesh.Define(s, "/World/Big")
    big.GetPointsAttr().Set(Vt.Vec3fArray([Gf.Vec3f(i, 0, 0) for i in range(500)]))
    big.GetFaceVertexCountsAttr().Set(Vt.IntArray([3] * 10))
    small = UsdGeom.Mesh.Define(s, "/World/Small")
    small.GetPointsAttr().Set(Vt.Vec3fArray([Gf.Vec3f(0, 0, 0)] * 3))
    mat = UsdShade.Material.Define(s, "/World/Looks/Red")
    UsdShade.MaterialBindingAPI.Apply(small.GetPrim()).Bind(mat)
    painted = UsdGeom.Mesh.Define(s, "/World/Painted")
    sub = UsdGeom.Subset.CreateGeomSubset(UsdGeom.Imageable(painted), "side", "face", Vt.IntArray([0]),
                                          "materialBind")
    UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(mat)
    s.GetPrimAtPath("/World/Big").CreateAttribute("bmw:part:number", Sdf.ValueTypeNames.String).Set("A-1")
    UsdGeom.Imageable(s.GetPrimAtPath("/World/Small")).MakeInvisible()
    Usd.ModelAPI(s.GetPrimAtPath("/World")).SetKind("assembly")
    return s


def test_query_fields_and_ops():
    s = _scene()
    assert [m["path"] for m in q.scene_query(s, "type == Mesh and points > 100")["matches"]] == ["/World/Big"]
    nomat = q.scene_query(s, "type == Mesh and material missing")
    assert [m["path"] for m in nomat["matches"]] == ["/World/Big"]  # Painted counts as painted via its subset
    assert q.scene_query(s, "has:bmw:")["found"] == 1
    assert q.scene_query(s, "attr:bmw:part:number == A-1")["matches"][0]["path"] == "/World/Big"
    assert q.scene_query(s, "type == Mesh and visible == false")["found"] == 1
    assert q.scene_query(s, "kind == assembly")["found"] == 1
    assert q.scene_query(s, "name startswith Sm and faces < 5")["found"] == 1
    assert q.scene_query(s, "type == Mesh", limit=1)["found"] == 3
    for bad in ("", "nope == 1", "type =="):
        assert not q.scene_query(s, bad)["ok"]


def test_collection_report_hides_default_light_links():
    s = _scene()
    light = UsdLux.SphereLight.Define(s, "/World/Lamp")
    Usd.CollectionAPI(light.GetPrim(), "lightLink").CreateIncludeRootAttr(True)  # the default: light everything
    group = Usd.CollectionAPI.Apply(s.GetPrimAtPath("/World"), "redParts")
    group.CreateIncludesRel().SetTargets(["/World/Big", "/World/Small"])
    r = q.collection_report(s)
    names = [c["collection"] for c in r["collections"]]
    assert "redParts" in names and r["default_light_links_hidden"] >= 1
    red = next(c for c in r["collections"] if c["collection"] == "redParts")
    assert red["members"] >= 2 and red["role"] == "named group"


def test_api_equals_one_of_several_schemas_and_has_api():
    s = Usd.Stage.CreateInMemory()
    car = s.DefinePrim("/World/Car", "Xform")
    for api in ("PhysicsRigidBodyAPI", "PhysxRigidBodyAPI", "PhysicsMassAPI"):
        car.AddAppliedSchema(api)
    s.DefinePrim("/World/Plain", "Xform")
    assert q.scene_query(s, "api == PhysicsRigidBodyAPI")["found"] == 1
    assert q.scene_query(s, "has:PhysicsRigidBodyAPI")["found"] == 1
    assert q.scene_query(s, "api != PhysicsRigidBodyAPI")["found"] == 2  # /World and /World/Plain
