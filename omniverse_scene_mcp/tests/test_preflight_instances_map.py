"""save_preflight, instance_opportunities and asset_map on small scenes built like the user's real ones."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import tempfile
from pathlib import Path

from omniverse_scene_mcp import asset_map, features, instance_opportunities, save_check

# 5,000 points (~60 KB): big enough that a few copies are worth sharing (tiny groups are skipped as noise).
_POINTS = [Gf.Vec3f(i % 50, i // 50, (i * 7) % 3) for i in range(5000)]


def _mesh(stage, path, shift=0.0):
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreatePointsAttr([p + Gf.Vec3f(shift, 0, 0) for p in _POINTS])
    mesh.CreateFaceVertexCountsAttr([4] * 6)
    mesh.CreateFaceVertexIndicesAttr([0, 1, 3, 2, 4, 5, 7, 6, 0, 1, 5, 4, 2, 3, 7, 6, 0, 2, 6, 4, 1, 3, 7, 5])
    return mesh


# ------------------------------------------------------------------------------------------------- save_preflight
def test_save_preflight_says_what_ctrl_s_writes_and_warns_about_assets():
    folder = Path(tempfile.mkdtemp())
    asset = Usd.Stage.CreateNew(str(folder / "master.usda"))
    UsdGeom.Xform.Define(asset, "/Robot")
    asset.SetDefaultPrim(asset.GetPrimAtPath("/Robot"))
    asset.Save()
    layout = Sdf.Layer.CreateNew(str(folder / "layout.usda"))
    layout.Save()
    scene = Usd.Stage.CreateNew(str(folder / "scene.usda"))
    scene.GetRootLayer().subLayerPaths.append("layout.usda")
    ball = UsdGeom.Sphere.Define(scene, "/World/Ball")
    ball.CreateRadiusAttr(30.0)
    scene.DefinePrim("/World/Robot").GetPayloads().AddPayload("master.usda")
    scene.Save()
    layout.Save()
    clean = save_check.save_preflight(scene)
    assert clean["ok"] and clean["files_that_would_change"] == 0, clean
    # Day 4 style: the pen on the layout sublayer, radius 90.
    with Usd.EditContext(scene, layout):
        ball.GetRadiusAttr().Set(90.0)
    result = save_check.save_preflight(scene)
    row = next(r for r in result["files"] if r["file"] == "layout.usda")
    assert row["verdict"] == "real changes" and row["role"] == "sublayer", row
    assert any("radius" in c and "90" in c for c in row["changes"]), row
    assert "layout.usda" in result["plain"] and not result["warnings"], result
    # nova_master style: the referenced asset itself gets an edit -> a save would rewrite it.
    master = Sdf.Layer.Find(str(folder / "master.usda"))
    spec = master.GetPrimAtPath("/Robot")
    Sdf.AttributeSpec(spec, "visibility", Sdf.ValueTypeNames.Token).default = "invisible"
    warned = save_check.save_preflight(scene)
    assert warned["warnings"] and "master.usda" in warned["warnings"][0], warned
    assert "CAREFUL" in warned["plain"]
    # Marked changed but identical (Composer marks nova_master changed just by opening it).
    master.Reload(force=True)
    spec = master.GetPrimAtPath("/Robot")
    spec.RemoveProperty(Sdf.AttributeSpec(spec, "note", Sdf.ValueTypeNames.String))
    assert master.dirty
    same = save_check.save_preflight(scene)
    row = next(r for r in same["files"] if r["file"] == "master.usda")
    assert row["verdict"] == "identical" and same["files_that_would_change"] == 1 and not same["warnings"], same
    assert features.FEATURES["save_preflight"].mutates is False


# ------------------------------------------------------------------------------------------- instance_opportunities
def test_instance_opportunities_tells_reference_copies_from_inline_copies():
    folder = Path(tempfile.mkdtemp())
    fence = Usd.Stage.CreateNew(str(folder / "fence.usda"))
    UsdGeom.Xform.Define(fence, "/Fence")
    _mesh(fence, "/Fence/Mesh")
    fence.SetDefaultPrim(fence.GetPrimAtPath("/Fence"))
    fence.Save()
    stage = Usd.Stage.CreateInMemory()
    for i in range(6):  # like the factory's MetalFencing_A2: each copy is its own reference
        stage.DefinePrim(f"/World/Fencing/Fence_{i}").GetReferences().AddReference(str(folder / "fence.usda"))
    for i in range(4):  # like a CAD converter: the same bolt typed out again and again
        _mesh(stage, f"/World/Robot/Bolt_{i}/Shape")
    _mesh(stage, "/World/Robot/Unique/Shape", shift=5.0)  # different points: not a copy
    groups = instance_opportunities.instance_opportunities(stage, min_repeats=3)["groups"]
    # Fences and bolts have the same geometry, but the bolts are inline: the fingerprint ignores where a mesh sits, so
    # all 10 are one group, and it must NOT claim that ticking Instanceable is enough.
    assert len(groups) == 1 and groups[0]["copies"] == 10, groups
    assert groups[0]["brought_in_by_reference"] is False and "NOTHING" in groups[0]["fix"]
    # Fences alone: every copy has its own reference -> tick Instanceable on them.
    only = instance_opportunities.instance_opportunities(stage, root_path="/World/Fencing", min_repeats=3)
    assert only["groups"][0]["brought_in_by_reference"] and only["groups"][0]["copies"] == 6, only
    big = Usd.Stage.CreateInMemory()
    for i in range(30):
        prim = big.DefinePrim(f"/World/Fence_{i}")
        prim.GetReferences().AddReference(str(folder / "fence.usda"))
    found = instance_opportunities.instance_opportunities(big, min_repeats=3)
    group = found["groups"][0]
    assert group["brought_in_by_reference"] and group["copies"] == 30, group
    assert len(group["make_instanceable"]) == 6 and group["would_save_prims"] == 29 * 2, group
    assert "Instanceable" in group["fix"]
    # Once instanceable, nothing is left to suggest.
    for i in range(30):
        big.GetPrimAtPath(f"/World/Fence_{i}").SetInstanceable(True)
    done = instance_opportunities.instance_opportunities(big, min_repeats=3)
    assert done["groups_total"] == 0 and done["already_instances"] == 30, done
    # One payload around everything (nova_master): copies inside it are NOT separately shared.
    robot = Usd.Stage.CreateNew(str(folder / "robot.usda"))
    UsdGeom.Xform.Define(robot, "/R")
    for i in range(60):
        _mesh(robot, f"/R/Bolt_{i}/Shape")
    robot.SetDefaultPrim(robot.GetPrimAtPath("/R"))
    robot.Save()
    scene = Usd.Stage.CreateInMemory()
    scene.DefinePrim("/World/nova_master").GetPayloads().AddPayload(str(folder / "robot.usda"))
    one = instance_opportunities.instance_opportunities(scene, min_repeats=3)["groups"][0]
    assert one["brought_in_by_reference"] is False and one["inside_one_reference"] == "/World/nova_master", one
    assert one["make_instanceable"] == [] and "inline" in one["fix"]


# ------------------------------------------------------------------------------------------------------ asset_map
def test_asset_map_draws_the_file_tree_and_flags_units_and_missing_files():
    folder = Path(tempfile.mkdtemp())
    machine = Usd.Stage.CreateNew(str(folder / "machine.usda"))
    UsdGeom.SetStageMetersPerUnit(machine, 1.0)
    UsdGeom.SetStageUpAxis(machine, "Z")
    UsdGeom.Xform.Define(machine, "/World")
    machine.SetDefaultPrim(machine.GetPrimAtPath("/World"))
    machine.Save()
    nodefault = Usd.Stage.CreateNew(str(folder / "nodefault.usda"))
    UsdGeom.Xform.Define(nodefault, "/Thing")
    nodefault.Save()
    props = Sdf.Layer.CreateNew(str(folder / "props.usda"))
    props.Save()
    factory = Usd.Stage.CreateNew(str(folder / "factory.usda"))
    UsdGeom.SetStageMetersPerUnit(factory, 0.01)
    UsdGeom.SetStageUpAxis(factory, "Z")
    factory.GetRootLayer().subLayerPaths.append("props.usda")
    fixed = factory.DefinePrim("/World/N_01")
    fixed.GetPayloads().AddPayload("machine.usda")
    UsdGeom.Xformable(fixed).AddScaleOp(opSuffix="unitsResolve").Set(Gf.Vec3f(100, 100, 100))
    factory.DefinePrim("/World/N_02").GetReferences().AddReference("machine.usda")  # typed by hand: no fix
    factory.DefinePrim("/World/Empty").GetReferences().AddReference("nodefault.usda")
    factory.DefinePrim("/World/Gone").GetReferences().AddReference("missing.usda")
    factory.Save()
    result = asset_map.asset_map(str(folder / "factory.usda"))
    assert result["ok"] and result["dry_run"] and result["files"] == 5, result
    assert result["links"] == {"payload": 1, "reference": 3, "sublayer": 1}, result["links"]
    text = " ".join(result["findings"])
    assert "missing.usda" in text and "MISSING" in result["plain"], result
    assert "1 link(s) cross units" in text and "/World/N_02" in text and "/World/N_01" not in text, text
    assert result["units_fixed_by_unitsResolve"] == 1
    assert "nodefault.usda" in text and "EMPTY" in text, text
    assert any("[payload at /World/N_01] machine.usda" in line for line in result["tree"]), result["tree"]
    assert any("already shown above" in line for line in result["tree"]), result["tree"]
    out = folder / "map.html"
    written = asset_map.asset_map(str(folder / "factory.usda"), out_html=str(out), dry_run=False)
    assert written["written"] and out.is_file()
    page = out.read_text(encoding="utf-8")
    assert "<svg" in page and "stroke-dasharray" in page and "machine.usda" in page
    again = asset_map.asset_map(str(folder / "factory.usda"), out_html=str(out), dry_run=False)
    assert again["html"] != str(out)  # never over an existing file
    assert not asset_map.asset_map(str(folder / "nope.usda"))["ok"]
    assert features.FEATURES["asset_map"].mutates is True and features.FEATURES["asset_map"].location == "local"
