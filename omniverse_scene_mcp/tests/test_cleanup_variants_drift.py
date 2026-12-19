"""unused_cleanup, variant_tour_summary and the drift comparison maths (physics_drift.compare_runs)."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, physics_drift, scene_cleanup, variant_tour
from omniverse_scene_mcp.undo import UndoStack


def _material(stage, path):
    material = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, f"{path}/Shader")
    shader.CreateIdAttr("UsdPreviewSurface")
    out = shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
    material.CreateSurfaceOutput().ConnectToSource(out)
    return material


def _scene():
    folder = Path(tempfile.mkdtemp())
    asset = Usd.Stage.CreateNew(str(folder / "asset.usda"))
    UsdGeom.Xform.Define(asset, "/Asset")
    _material(asset, "/Asset/Looks/unused_in_asset")
    asset.SetDefaultPrim(asset.GetPrimAtPath("/Asset"))
    asset.Save()
    stage = Usd.Stage.CreateNew(str(folder / "scene.usda"))
    mine = Sdf.Layer.CreateNew(str(folder / "mine.usda"))
    stage.GetRootLayer().subLayerPaths.append(mine.identifier)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    stage.DefinePrim("/World/Robot").GetReferences().AddReference(str(folder / "asset.usda"))
    stage.SetEditTarget(mine)
    used = _material(stage, "/World/Looks/Carpaint_02")
    _material(stage, "/World/Looks/Carpaint_03")  # the leftover after material_dedupe
    box = UsdGeom.Cube.Define(stage, "/World/Box").GetPrim()
    UsdShade.MaterialBindingAPI.Apply(box).Bind(used)
    UsdGeom.Scope.Define(stage, "/World/EmptyGroup")
    UsdGeom.Xform.Define(stage, "/World/Moved")  # empty after a move, only a transform
    UsdGeom.Xformable(stage.GetPrimAtPath("/World/Moved")).AddTranslateOp().Set(Gf.Vec3d(1, 2, 3))
    note = UsdGeom.Xform.Define(stage, "/World/WithData").GetPrim()
    note.CreateAttribute("bmw:part:number", Sdf.ValueTypeNames.String).Set("A1")  # has data: keep
    return stage, mine


def test_cleanup_lists_only_leftovers_in_your_files():
    stage, _ = _scene()
    found = scene_cleanup.unused_cleanup(stage)
    paths = sorted(row["path"] for row in found["unused"])
    assert paths == ["/World/EmptyGroup", "/World/Looks/Carpaint_03", "/World/Moved"], paths
    assert found["skipped_inside_assets"] == 1  # the referenced asset's material is never offered
    assert found["dry_run"] and not found["written"]
    only = scene_cleanup.unused_cleanup(stage, kinds="materials")
    assert [row["path"] for row in only["unused"]] == ["/World/Looks/Carpaint_03"]


def test_cleanup_deletes_and_undo_brings_back():
    stage, mine = _scene()
    stack = UndoStack()
    done = scene_cleanup.unused_cleanup(stage, keep=["/World/Moved"], undo_stack=stack, dry_run=False)
    assert done["written"] and not done["still_there"] and not done["problems"]
    assert not stage.GetPrimAtPath("/World/Looks/Carpaint_03") and stage.GetPrimAtPath("/World/Moved")
    assert stage.GetPrimAtPath("/World/Looks/Carpaint_02") and stage.GetPrimAtPath("/World/Robot/Looks/unused_in_asset")
    assert stack.undo_last(stage=stage, dry_run=False)["ok"]
    assert stage.GetPrimAtPath("/World/Looks/Carpaint_03")


def _car():
    stage = Usd.Stage.CreateInMemory()
    car = UsdGeom.Xform.Define(stage, "/Car").GetPrim()
    body = UsdGeom.Cube.Define(stage, "/Car/Body")
    paint = car.GetVariantSets().AddVariantSet("paint")
    for name, colour in (("Red", (1, 0, 0)), ("Blue", (0, 0, 1)), ("RedAgain", (1, 0, 0))):
        paint.AddVariant(name)
        paint.SetVariantSelection(name)
        with paint.GetVariantEditContext():
            body.CreateDisplayColorAttr().Set([Gf.Vec3f(*colour)])
    paint.SetVariantSelection("Red")
    return stage


def test_variant_tour_finds_option_that_changes_nothing():
    tour = variant_tour.variant_tour_summary(_car(), "/Car")
    assert tour["ok"] and tour["combinations"] == 3
    rows = {r["option"]: r for r in tour["menus"][0]["options"]}
    assert rows["Red"]["selected_now"] and rows["Blue"]["changes_vs_current"] >= 1
    assert "changes nothing" in rows["RedAgain"]["problem"]
    assert "RedAgain" in tour["plain"]
    assert not variant_tour.variant_tour_summary(_car(), "/Car/Body")["ok"]


def test_compare_runs_ranks_fixes_and_registration():
    runs = [{"name": "baseline", "drift_cm_per_m": 4.2, "heading_change_deg": 3.0, "forward_m": 10},
            {"name": "centre of mass", "drift_cm_per_m": 0.3, "heading_change_deg": 0.2, "forward_m": 10},
            {"name": "wheels", "drift_cm_per_m": 3.9, "heading_change_deg": 2.8, "forward_m": 10}]
    ranked = physics_drift.compare_runs(runs)
    assert ranked["best"] == "centre of mass" and "4.2 -> 0.3" in ranked["plain"]
    assert ranked["table"][1]["better_than_baseline_pct"] > 80
    none = physics_drift.compare_runs([runs[0], {"name": "x", "drift_cm_per_m": 4.1, "heading_change_deg": 3.0}])
    assert none["best"] is None and "No fix helped" in none["plain"]
    # Only a baseline (re-measure after saving a fix, seen live on the Toyota): not "a run failed".
    alone = physics_drift.compare_runs([dict(runs[0], verdict="Pulls LEFT")])
    assert alone["plain"].startswith("Measured as it is") and "Pulls LEFT" in alone["plain"], alone
    # fixes='auto': the suggested centre of mass at 3 heights (world metres; converted to body axes later).
    auto = physics_drift.auto_fix_points({"ok": True, "up_axis": "Z", "suggested_centre_of_mass": {
        "world_m": [0.0122, 0.0, 0.44], "why": "centred"}})
    assert auto["ok"] and [p[1][2] for p in auto["points"]] == [0.44, 0.34, 0.54], auto
    assert auto["points"][0][0] == "suggested centre of mass"
    assert not physics_drift.auto_fix_points({"ok": True, "up_axis": "Z"})["ok"]
    assert not physics_drift.auto_fix_points({"ok": False, "error": "x"})["ok"]
    assert "Kit not available" in physics_drift.session_try_apply({"/Car.x": 1})["message"]
    assert features.FEATURES["unused_cleanup"].mutates
    assert features.FEATURES["variant_preview_select"].location == "kit"


def test_typed_converts_lists_to_the_attribute_type():
    stage = Usd.Stage.CreateInMemory()
    prim = UsdGeom.Xform.Define(stage, "/A").GetPrim()
    vec = prim.CreateAttribute("v", Sdf.ValueTypeNames.Float3)
    assert physics_drift._typed(vec, [0, 0, 0.5]) == Gf.Vec3f(0, 0, 0.5)
    mass = prim.CreateAttribute("m", Sdf.ValueTypeNames.Float)
    assert physics_drift._typed(mass, 1500) == 1500.0


def test_variant_preview_restore_prunes_the_empty_session_overs_it_made():
    """Seen live 2026-12-19: preview + restore left empty `over`s in the session layer, so scene_create refused
    the path ('Prim already exists') after the prim was deleted. Only empty overs go; one with content stays."""
    from omniverse_scene_mcp.variant_tour import _prune_empty_overs

    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/World/Kept")
    cube = UsdGeom.Cube.Define(stage, "/World/Test/A").GetPrim()
    vset = cube.GetVariantSets().AddVariantSet("paint")
    vset.AddVariant("red"), vset.AddVariant("blue")
    session = stage.GetSessionLayer()
    with Usd.EditContext(stage, session):
        vset.SetVariantSelection("blue")
        stage.OverridePrim("/World/Kept").CreateAttribute("note", Sdf.ValueTypeNames.String).Set("x")
    del session.GetPrimAtPath("/World/Test/A").variantSelections["paint"]
    removed = _prune_empty_overs(session, Sdf.Path("/World/Test/A"))
    assert removed == ["/World/Test/A", "/World/Test"]
    assert session.GetPrimAtPath("/World/Test") is None and session.GetPrimAtPath("/World/Kept") is not None
