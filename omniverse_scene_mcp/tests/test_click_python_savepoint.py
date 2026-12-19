"""click_python replays clicks as Python (the replay gives the same composed scene); scene_savepoint saves and
restores layers (preview first, never touches layers outside the savepoint)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from omniverse_scene_mcp import click_python, click_watch, features, scene_savepoint

def _require_pxr() -> None:
    """Skip (not fail) when the USD Python bindings are missing."""
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _stage(folder: Path):
    from pxr import Sdf, Usd

    (folder / "asset.usda").write_text('#usda 1.0\n(\n    defaultPrim = "Box"\n)\n\ndef Xform "Box"\n{\n'
                                       '    def Cube "Geo"\n    {\n        double size = 2\n    }\n}\n',
                                       encoding="utf-8")
    root = Sdf.Layer.CreateNew(str(folder / "scene.usda"))
    root.ImportFromString('#usda 1.0\n(\n    defaultPrim = "World"\n    metersPerUnit = 0.01\n    upAxis = "Y"\n)\n\n'
                          'def Xform "World"\n{\n    def Sphere "Ball"\n    {\n        double radius = 30\n    }\n'
                          '    def Scope "Looks"\n    {\n        def Material "Red"\n        {\n        }\n    }\n}\n')
    root.Save()
    return Usd.Stage.Open(root)


def _clicks(stage):
    """What Composer clicks would write: a new cube with transform ops, a changed radius with keys, a custom
    attribute, kind, a reference, a material binding, a primvar."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade

    cube = UsdGeom.Cube.Define(stage, "/World/Cube")
    cube.GetSizeAttr().Set(50.0)
    xformable = UsdGeom.Xformable(cube.GetPrim())
    xformable.AddTranslateOp().Set(Gf.Vec3d(0, 25, -200))
    xformable.AddRotateXYZOp().Set(Gf.Vec3f(0, 45, 0))
    xformable.AddScaleOp().Set(Gf.Vec3f(1, 2, 1))
    ball = stage.GetPrimAtPath("/World/Ball")
    ball.GetAttribute("radius").Set(40.0)
    ball.GetAttribute("radius").Set(10.0, 0)
    ball.GetAttribute("radius").Set(90.0, 24)
    ball.CreateAttribute("bmw:part:number", Sdf.ValueTypeNames.String, custom=True).Set("P-001")
    Usd.ModelAPI(stage.GetPrimAtPath("/World")).SetKind("assembly")
    stage.DefinePrim("/World/Crate", "Xform").GetReferences().AddReference("./asset.usda")
    UsdShade.MaterialBindingAPI.Apply(ball).Bind(UsdShade.Material(stage.GetPrimAtPath("/World/Looks/Red")))
    UsdGeom.PrimvarsAPI(cube.GetPrim()).CreatePrimvar("displayColor", Sdf.ValueTypeNames.Color3fArray,
                                                      UsdGeom.Tokens.constant).Set([(1.0, 0.0, 0.0)])
    stage.GetPrimAtPath("/World/Looks").SetActive(False)


def _composed(stage):
    from pxr import Usd, UsdGeom, UsdShade

    cube = stage.GetPrimAtPath("/World/Cube")
    ball = stage.GetPrimAtPath("/World/Ball")
    radius = ball.GetAttribute("radius")
    return {
        "cube_type": str(cube.GetTypeName()), "size": cube.GetAttribute("size").Get(),
        "world": UsdGeom.Xformable(cube).ComputeLocalToWorldTransform(Usd.TimeCode.Default()),
        "order": list(UsdGeom.Xformable(cube).GetXformOpOrderAttr().Get()),
        "radius": (radius.Get(), radius.Get(0), radius.Get(24)),
        "custom": ball.GetAttribute("bmw:part:number").Get(),
        "kind": Usd.ModelAPI(stage.GetPrimAtPath("/World")).GetKind(),
        "crate_child": stage.GetPrimAtPath("/World/Crate/Geo").IsValid(),
        "binding": str(UsdShade.MaterialBindingAPI(ball).GetDirectBinding().GetMaterialPath()),
        "color": list(UsdGeom.PrimvarsAPI(cube).GetPrimvar("displayColor").Get()),
        "looks_active": stage.GetPrimAtPath("/World/Looks").IsActive(),
    }


def test_click_python_replay_gives_the_same_scene():
    _require_pxr()
    from pxr import Sdf, Usd

    folder = Path(tempfile.mkdtemp())
    stage = _stage(folder)
    click_watch.click_snapshot(stage)
    _clicks(stage)
    target = _composed(stage)
    result = click_python.click_python(stage)
    assert result["ok"] and result["code"], result
    code = result["code"]
    assert "UsdGeom.Cube.Define(stage, '/World/Cube')" in code
    assert "xformable.AddTranslateOp()" in code and "AddRotateXYZOp()" in code
    assert "UsdGeom.Cube(prim).GetSizeAttr().Set(50.0)" in code
    assert "Usd.ModelAPI(prim).SetKind('assembly')" in code
    assert "AddReference('./asset.usda')" in code and "MaterialBindingAPI.Apply(prim).Bind(" in code
    assert "CreateAttribute('bmw:part:number', Sdf.ValueTypeNames.String, custom=True)" in code
    assert ".Set(90.0, 24)" in code and "prim.SetActive(False)" in code
    assert "ApplyAPI('MaterialBindingAPI')" not in code  # Bind() applies it already
    # Replay on a fresh copy of the scene as it was before the clicks.
    replay_root = Sdf.Layer.CreateNew(str(folder / "replay.usda"))
    replay_root.ImportFromString(click_watch._SNAPSHOTS[click_watch._key(stage)]["texts"][
        stage.GetRootLayer().identifier])
    replay = Usd.Stage.Open(replay_root)
    script = "\n".join(line for line in code.splitlines() if "omni" not in line)
    exec(script, {"stage": replay})  # noqa: S102 - generated by the tool under test
    assert _composed(replay) == target, (_composed(replay), target)


def test_click_python_edits_on_an_existing_op_only_set_values_and_sublayer_gets_edit_context():
    _require_pxr()
    from pxr import Gf, Sdf, Usd, UsdGeom

    folder = Path(tempfile.mkdtemp())
    stage = _stage(folder)
    sub = Sdf.Layer.CreateNew(str(folder / "layout.usda"))
    stage.GetRootLayer().subLayerPaths.append("./layout.usda")
    UsdGeom.Xformable(stage.GetPrimAtPath("/World/Ball")).AddTranslateOp().Set(Gf.Vec3d(0, 0, 0))
    click_watch.click_snapshot(stage)
    with Usd.EditContext(stage, sub):
        stage.GetPrimAtPath("/World/Ball").GetAttribute("xformOp:translate").Set(Gf.Vec3d(5, 0, 0))
    result = click_python.click_python(stage)
    code = result["code"]
    assert "AddTranslateOp" not in code, code  # the op already existed in the root layer
    assert "prim.GetAttribute('xformOp:translate').Set(Gf.Vec3d(5.0, 0.0, 0.0))" in code
    assert "with Usd.EditContext(stage, layer):" in code


def test_click_python_without_snapshot_or_changes():
    _require_pxr()
    folder = Path(tempfile.mkdtemp())
    stage = _stage(folder)
    click_watch._SNAPSHOTS.pop(click_watch._key(stage), None)
    assert not click_python.click_python(stage)["ok"]
    click_watch.click_snapshot(stage)
    assert click_python.click_python(stage)["changes"] == []


def test_savepoint_restore_previews_then_puts_layers_back():
    _require_pxr()
    from pxr import Sdf

    folder = Path(tempfile.mkdtemp())
    os.environ[scene_savepoint.SAVEPOINT_ENV] = str(folder / "savepoints")
    try:
        stage = _stage(folder)
        before = stage.GetRootLayer().ExportToString()
        made = scene_savepoint.scene_savepoint(stage, name="before optimizer")
        assert made["ok"] and not made["scene_changed"] and made["layers"][0]["role"] == "scene file"
        assert "before_optimizer" in made["savepoint"]
        stage.RemovePrim("/World/Ball")
        stage.DefinePrim("/World/Merged", "Mesh")
        asset = Sdf.Layer.FindOrOpen(str(folder / "asset.usda"))
        stage.DefinePrim("/World/Crate").GetReferences().AddReference(str(folder / "asset.usda"))
        asset.GetPrimAtPath("/Box/Geo").GetAttributeAtPath("/Box/Geo.size").default = 99.0
        listing = scene_savepoint.scene_savepoint_list(stage)
        assert len(listing["savepoints"]) == 1
        preview = scene_savepoint.scene_savepoint_restore(stage)
        assert preview["dry_run"] and not preview["written"] and preview["changes"][0]["file"] == "scene.usda"
        assert stage.GetPrimAtPath("/World/Merged").IsValid()
        assert "asset.usda" in preview["changed_but_not_in_savepoint"]
        done = scene_savepoint.scene_savepoint_restore(stage, savepoint="before_optimizer", dry_run=False)
        assert done["written"] and not done["saved_to_disk"]
        assert stage.GetRootLayer().ExportToString() == before
        assert stage.GetPrimAtPath("/World/Ball").IsValid() and not stage.GetPrimAtPath("/World/Merged").IsValid()
        assert asset.GetAttributeAtPath("/Box/Geo.size").default == 99.0  # outside the savepoint: untouched
        again = scene_savepoint.scene_savepoint_restore(stage)
        assert not again["written"] and "already match" in again["plain"]
        stage.DefinePrim("/World/Crate").GetReferences().AddReference(str(folder / "asset.usda"))
        used = scene_savepoint.scene_savepoint(stage, name="all", scope="used")
        assert {row["role"] for row in used["layers"]} == {"scene file", "asset (reference/payload)"}
    finally:
        os.environ.pop(scene_savepoint.SAVEPOINT_ENV, None)


def test_savepoint_restore_checks_layers_when_usd_raises_after_the_import():
    """Seen live in Composer: closing the change block raised a 'usd threading violation' although the layers were
    back. The restore must check the layers, not report a failure; a layer that really did not come back is retried."""
    _require_pxr()
    from pxr import Sdf

    class _RaisingBlock:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            raise RuntimeError("Detected usd threading violation. Concurrent changes to layer(s) (serial=2, lastSerial=3).")

    folder = Path(tempfile.mkdtemp())
    os.environ[scene_savepoint.SAVEPOINT_ENV] = str(folder / "savepoints")
    real_block = Sdf.ChangeBlock
    try:
        stage = _stage(folder)
        before = stage.GetRootLayer().ExportToString()
        scene_savepoint.scene_savepoint(stage, name="sp")
        stage.DefinePrim("/World/Extra", "Cube")
        Sdf.ChangeBlock = _RaisingBlock
        done = scene_savepoint.scene_savepoint_restore(stage, dry_run=False)
        assert done["ok"] and done["written"], done
        assert any("threading violation" in n for n in done["notes"]) and "matches the savepoint" in done["notes"][-1]
        assert stage.GetRootLayer().ExportToString() == before
    finally:
        Sdf.ChangeBlock = real_block
        os.environ.pop(scene_savepoint.SAVEPOINT_ENV, None)


def test_registered():
    assert features.FEATURES["scene_savepoint_restore"].mutates
    assert not features.FEATURES["scene_savepoint"].mutates and not features.FEATURES["click_python"].mutates


def test_click_python_warns_when_a_stronger_layer_hides_the_value():
    """Seen live 2026-12-09: a move written into a weak sublayer stayed invisible under the root layer."""
    _require_pxr()
    from pxr import Sdf, Usd

    with tempfile.TemporaryDirectory() as tmp:
        stage = _stage(Path(tmp))
        weak = Sdf.Layer.CreateAnonymous("layout.usda")
        stage.GetRootLayer().subLayerPaths.append(weak.identifier)
        click_watch.click_snapshot(stage)
        with Usd.EditContext(stage, weak):
            stage.GetPrimAtPath("/World/Ball").GetAttribute("radius").Set(90.0)
        result = click_python.click_python(stage)
        assert result["ok"] and stage.GetPrimAtPath("/World/Ball").GetAttribute("radius").Get() == 30.0
        assert any("does NOT show" in note and "/World/Ball.radius" in note for note in result["notes"]), result
