"""save_check: dirty layers before Ctrl+S, told apart into 'marked changed' and real changes (real USD files)."""

from __future__ import annotations

import tempfile
from pathlib import Path

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import features, save_check


def test_save_check_separates_touched_masters_from_real_edits():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        master = Usd.Stage.CreateNew(str(folder / "nova_master.usda"))
        UsdGeom.Xform.Define(master, "/Robot")
        UsdGeom.Cube.Define(master, "/Robot/Wheel")
        master.SetDefaultPrim(master.GetPrimAtPath("/Robot"))
        master.GetRootLayer().Save()
        mat = Sdf.Layer.CreateNew(str(folder / "nova_mat.usda"))
        mat.Save()
        scene = Usd.Stage.CreateNew(str(folder / "nova_opt.usda"))
        scene.GetRootLayer().subLayerPaths.append("./nova_mat.usda")
        scene.DefinePrim("/World").GetPayloads().AddPayload("./nova_master.usda")
        scene.GetRootLayer().Save()
        assert save_check.save_check(scene)["files_with_real_changes"] == 0
        # Composer "touches" the master: changed and changed back = dirty, identical content.
        layer = Sdf.Layer.Find(str(folder / "nova_master.usda"))
        layer.documentation = "touched"
        layer.documentation = ""
        assert layer.dirty
        # A real edit in the sublayer (the pen is on nova_mat).
        scene.SetEditTarget(Usd.EditTarget(Sdf.Layer.Find(str(folder / "nova_mat.usda"))))
        scene.OverridePrim("/World/Wheel").CreateAttribute("size", Sdf.ValueTypeNames.Double).Set(3.0)
        result = save_check.save_check(scene)
        rows = {row["file"]: row for row in result["changed_layers"]}
        assert rows["nova_master.usda"]["role"] == "referenced/payloaded asset"
        assert rows["nova_master.usda"]["identical"] is True and "nothing to save" in rows["nova_master.usda"]["note"]
        assert rows["nova_mat.usda"]["role"] == "sublayer" and rows["nova_mat.usda"]["identical"] is False
        assert result["files_with_real_changes"] == 1 and result["warnings"] == [], result
        assert "nova_mat.usda" in result["plain"]
        # A REAL change inside the master is a warning: a save would rewrite the asset.
        master.GetPrimAtPath("/Robot/Wheel").GetAttribute("size").Set(9.0)
        result = save_check.save_check(scene)
        assert result["files_with_real_changes"] == 2 and "REWRITE" in {r["file"]: r for r in
                                                                      result["changed_layers"]}["nova_master.usda"]["note"]
        assert result["warnings"] and "Careful" in result["plain"]
    assert features.FEATURES["save_check"].mutates is False


def test_risky_step_check_says_save_first_then_gives_the_way_back():
    with tempfile.TemporaryDirectory() as tmp:
        scene = Usd.Stage.CreateNew(str(Path(tmp) / "nova_opt.usda"))
        UsdGeom.Xform.Define(scene, "/World")
        scene.GetRootLayer().Save()
        ok = save_check.risky_step_check(scene, "Scene Optimizer")
        assert ok["ready"] and "go ahead" in ok["do_this_first"] and "Ctrl+Z did NOT undo" in ok["seen_before"]
        assert "Don't Save" in ok["way_back"] and "nova_opt.usda" in ok["way_back"]
        UsdGeom.Cube.Define(scene, "/World/New")
        busy = save_check.risky_step_check(scene, "asset validator fix")
        assert not busy["ready"] and busy["unsaved_files"] == ["nova_opt.usda"] and "DRS40L" in busy["seen_before"]
    anon = Usd.Stage.CreateInMemory()
    assert "never saved" in save_check.risky_step_check(anon, "something else")["do_this_first"]
    assert features.FEATURES["risky_step_check"].mutates is False


def test_save_check_labels_composers_own_resolution_change():
    with tempfile.TemporaryDirectory() as tmp:
        scene = Usd.Stage.CreateNew(str(Path(tmp) / "nova_opt.usda"))
        settings = scene.DefinePrim("/Render/RenderProduct", "RenderProduct")
        attr = settings.CreateAttribute("resolution", Sdf.ValueTypeNames.Int2, variability=Sdf.VariabilityUniform)
        attr.Set(Gf.Vec2i(671, 272))
        scene.GetRootLayer().Save()
        attr.Set(Gf.Vec2i(1331, 537))  # what Composer did on open (live, 2026-12-02)
        result = save_check.save_check(scene)
        row = result["changed_layers"][0]
        assert row["app_settings_only"] is True and "viewport" in row["note"], row
        assert result["files_with_real_changes"] == 0 and "Nothing to save" in result["plain"]
        assert save_check.risky_step_check(scene, "scene optimizer")["ready"] is True
