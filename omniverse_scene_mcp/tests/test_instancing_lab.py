"""instancing_lab: refinement preview (Guide 19 ch. 5 numbers) and point_instancer_check; mesh_check extras."""
from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, Vt
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import asset_structure as a
from omniverse_scene_mcp import instancing_lab as lab

_KEEP: list = []


def _box_asset():
    asset = Sdf.Layer.CreateAnonymous("box.usda")
    _KEEP.append(asset)
    s = Usd.Stage.Open(asset)
    box = UsdGeom.Xform.Define(s, "/Box")
    s.SetDefaultPrim(box.GetPrim())
    UsdGeom.Cube.Define(s, "/Box/Body")
    UsdGeom.Cube.Define(s, "/Box/Lid")
    vs = box.GetPrim().GetVariantSets().AddVariantSet("status")
    for v in ("closed", "open"):
        vs.AddVariant(v)
        vs.SetVariantSelection(v)
        with vs.GetVariantEditContext():
            UsdGeom.Xformable(s.OverridePrim("/Box/Lid")).AddTranslateOp().Set(
                Gf.Vec3d(0, 1.0 if v == "closed" else 3.0, 0))
    vs.SetVariantSelection("closed")
    return asset


def _scene(n=4):
    asset = _box_asset()
    s = Usd.Stage.CreateInMemory()
    for i in range(n):
        p = s.DefinePrim(f"/World/Box_{i}")
        p.GetReferences().AddReference(asset.identifier)
        p.SetInstanceable(True)
    return s


def test_refinements_match_guide_numbers_and_leave_scene_untouched():
    s = _scene()
    before_text = s.GetRootLayer().ExportToString()
    r = lab.instance_refine_preview(s, "/World/Box_3", "deinstance")
    assert r["ok"] and r["before"] == {"prototypes": 1, "instances": 4, "prims": 5}
    assert r["after"] == {"prototypes": 1, "instances": 3, "prims": 7}
    assert any("instanceable = false" in ln for ln in r["would_write"])
    r = lab.instance_refine_preview(s, "/World/Box_1", "primvar", name="cleanness", value=0.3)
    assert r["after"]["prototypes"] == 1 and "0 new prototypes" in r["verdict"]
    r = lab.instance_refine_preview(s, ["/World/Box_2", "/World/Box_3"], "variant", variant_set="status",
                                    value="open")
    assert r["after"]["prototypes"] == 2 and "2 of the 2 refined copies share" in r["verdict"]
    r = lab.instance_refine_preview(s, "/World/Box_0/Lid", "visibility")  # a proxy: lifted to Box_0
    assert r["targets"] == ["/World/Box_0"] and "proxy" in r["notes"][0]
    r = lab.instance_refine_preview(s, "/World/Box_0", "inherit", class_path="/World/_shared/Box")
    assert r["after"]["prototypes"] == 1 and "drops an inherit arc" in " ".join(r["notes"])  # missing class
    assert s.GetRootLayer().ExportToString() == before_text   # nothing written to the scene
    s.CreateClassPrim("/World/_shared/Box")
    r = lab.instance_refine_preview(s, ["/World/Box_0", "/World/Box_1"], "inherit", class_path="/World/_shared/Box")
    assert r["after"]["prototypes"] == 2 and "2 of the 2 refined copies share" in r["verdict"]
    assert not s.GetPrimAtPath("/World/Box_1").GetAttribute("primvars:cleanness")


def test_refine_preview_refuses_prototypes_non_instances_and_bad_args():
    s = _scene(2)
    assert not lab.instance_refine_preview(s, "/__Prototype_1", "deinstance")["ok"]
    assert not lab.instance_refine_preview(s, "/World", "deinstance")["ok"]
    assert not lab.instance_refine_preview(s, "/World/Box_0", "variant", variant_set="status", value="x")["ok"]
    assert not lab.instance_refine_preview(s, "/World/Box_0", "wave")["ok"]


def test_point_instancer_check_finds_mismatch_range_and_masks():
    s = Usd.Stage.CreateInMemory()
    pi = UsdGeom.PointInstancer.Define(s, "/World/Peanuts")
    UsdGeom.Sphere.Define(s, "/World/Peanuts/Prototypes/Round")
    UsdGeom.Cube.Define(s, "/World/Peanuts/Prototypes/Square")
    s.GetPrimAtPath("/World/Peanuts/Prototypes").SetSpecifier(Sdf.SpecifierOver)
    pi.CreatePrototypesRel().SetTargets([Sdf.Path("/World/Peanuts/Prototypes/Round"),
                                         Sdf.Path("/World/Peanuts/Prototypes/Square")])
    pi.CreateProtoIndicesAttr([0, 0, 0, 1, 1])
    pi.CreatePositionsAttr([Gf.Vec3f(i * 2, 0, 0) for i in range(5)])
    pi.DeactivateId(1)
    pi.InvisId(3, Usd.TimeCode.Default())
    r = lab.point_instancer_check(s)
    one = r["instancers"][0]
    assert r["point_instancers"] == 1 and not one["problems"] and one["drawn"] == 3
    assert one["inactive_ids"] == [1] and one["invisible_ids_now"] == [3]
    assert [p["copies_drawn"] for p in one["prototypes"]] == [2, 1]
    assert not one["prototypes"][0]["seen_by_default_traversal"]
    pi.CreateScalesAttr([Gf.Vec3f(1, 1, 1)] * 4)
    pi.CreateProtoIndicesAttr([0, 0, 0, 1, 2])
    probs = " | ".join(lab.point_instancer_check(s)["instancers"][0]["problems"])
    assert "scales has 4 entries" in probs and "only 2 prototypes" in probs


def test_mesh_check_flags_subdivided_normals_and_bad_partition():
    s = Usd.Stage.CreateInMemory()
    m = UsdGeom.Mesh.Define(s, "/Strip")
    m.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (1, 1, 0), (2, 1, 0)])
    m.CreateFaceVertexCountsAttr([4, 4])
    m.CreateFaceVertexIndicesAttr([0, 1, 4, 3, 1, 2, 5, 4])
    m.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(m.GetPointsAttr().Get()))
    m.CreateNormalsAttr([(0, 0, 1)] * 6)
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    UsdGeom.Subset.CreateGeomSubset(m, "Right", UsdGeom.Tokens.face, Vt.IntArray([1]),
                                    familyName="materialBind", familyType=UsdGeom.Tokens.partition)
    r = a.mesh_check(s)
    issues = " | ".join(r["problems"][0]["issues"])
    assert "subdivisionScheme is catmullClark" in issues and "materialBind" in issues
    assert r["subdivided_with_normals"] == 1 and r["geomsubset_families"] == 1
    m.CreateSubdivisionSchemeAttr("none")
    UsdGeom.Subset.CreateGeomSubset(m, "Left", UsdGeom.Tokens.face, Vt.IntArray([0]),
                                    familyName="materialBind", familyType=UsdGeom.Tokens.partition)
    assert a.mesh_check(s)["clean"] == 1
