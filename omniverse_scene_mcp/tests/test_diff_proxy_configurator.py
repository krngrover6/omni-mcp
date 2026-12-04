"""file_diff_explain, variant_fill_proxy and configurator_build on small scenes like the user's own."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import shutil
import tempfile
from pathlib import Path

from omniverse_scene_mcp import configurator, file_diff, variant_proxy
from omniverse_scene_mcp.undo import UndoStack


# ------------------------------------------------------------------------------------------------- file_diff
def test_file_diff_explains_a_save_like_nova_mat():
    folder = Path(tempfile.mkdtemp())
    path = folder / "nova_mat.usda"
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.Xform.Define(stage, "/World")
    ball = UsdGeom.Sphere.Define(stage, "/World/Ball")
    ball.CreateRadiusAttr(30.0)
    UsdGeom.Xform.Define(stage, "/OmniverseKit_Persp").AddTranslateOp().Set(Gf.Vec3d(1, 2, 3))
    stage.Save()
    shutil.copyfile(path, str(path) + ".bak")
    ball.GetRadiusAttr().Set(90.0)
    stage.OverridePrim("/World/Robot/Part/PolyShape")
    mat = UsdShade.Material.Define(stage, "/World/Looks/Carpaint_03")
    UsdShade.MaterialBindingAPI.Apply(stage.GetPrimAtPath("/World/Robot/Part/PolyShape")).Bind(mat)
    stage.GetPrimAtPath("/OmniverseKit_Persp").GetAttribute("xformOp:translate").Set(Gf.Vec3d(9, 9, 9))
    stage.GetRootLayer().pseudoRoot.SetInfo("upAxis", "Z")
    stage.Save()
    result = file_diff.file_diff_explain(str(path) + ".bak")
    text = "\n".join(c["plain"] for c in result["changes"])
    assert result["ok"] and "radius was 30, now 90" in text, text
    assert "PolyShape now uses material </World/Looks/Carpaint_03>" in text or \
        "PolyShape now uses material /World/Looks/Carpaint_03" in text, text
    assert "New prim /World/Looks (Scope)" in text or "New prim /World/Looks" in text
    assert "upAxis" in text and "own saved view" in result["plain"]
    assert "/World/Robot:" not in text  # pass-through overs are not listed on their own
    same = file_diff.file_diff_explain(str(path), str(path))
    assert same["total"] == 0 and "same to USD" in same["plain"]
    assert not file_diff.file_diff_explain(str(path))["ok"]  # not a .bak and no new_path


# ---------------------------------------------------------------------------------------- variant_fill_proxy
def _fidelity_scene():
    folder = Path(tempfile.mkdtemp())
    asset = Usd.Stage.CreateNew(str(folder / "robot.usda"))
    UsdGeom.Xform.Define(asset, "/Robot")
    cube = UsdGeom.Cube.Define(asset, "/Robot/Body")
    cube.AddTranslateOp().Set(Gf.Vec3d(0, 0, 5))
    asset.SetDefaultPrim(asset.GetPrimAtPath("/Robot"))
    asset.Save()
    stage = Usd.Stage.CreateNew(str(folder / "nova.usda"))
    holder = stage.DefinePrim("/World/nova_opt")
    vset = holder.GetVariantSets().AddVariantSet("fidelity")
    vset.AddVariant("full")
    vset.AddVariant("lightweight")
    vset.SetVariantSelection("full")
    with vset.GetVariantEditContext():
        holder.GetPayloads().AddPayload(str(folder / "robot.usda"))
    return stage


def test_variant_fill_proxy_measures_full_and_fills_lightweight():
    stage = _fidelity_scene()
    preview = variant_proxy.variant_fill_proxy(stage, "/World/nova_opt", "fidelity", "lightweight")
    assert preview["ok"] and preview["plan"]["measured_from"] == "fidelity=full"
    assert preview["plan"]["box_min"] == [-1, -1, 4] and preview["plan"]["box_max"] == [1, 1, 6]
    stack = UndoStack()
    done = variant_proxy.variant_fill_proxy(stage, "/World/nova_opt", "fidelity", "lightweight",
                                            undo_stack=stack, dry_run=False)
    assert done["ok"] and done["written"], done
    holder = stage.GetPrimAtPath("/World/nova_opt")
    assert holder.GetVariantSet("fidelity").GetVariantSelection() == "full"  # selection unchanged
    assert not stage.GetPrimAtPath("/World/nova_opt/Proxy")  # only inside lightweight
    holder.GetVariantSet("fidelity").SetVariantSelection("lightweight")
    proxy = stage.GetPrimAtPath("/World/nova_opt/Proxy")
    assert proxy and proxy.GetAttribute("xformOp:translate").Get() == Gf.Vec3d(0, 0, 5)
    assert "already has content" in variant_proxy.variant_fill_proxy(
        stage, "/World/nova_opt", "fidelity", "lightweight")["error"]
    assert not stage.GetSessionLayer().GetPrimAtPath("/World/nova_opt") or \
        "fidelity" not in stage.GetSessionLayer().GetPrimAtPath("/World/nova_opt").variantSelections


# --------------------------------------------------------------------------------------- configurator_build
def _car(local_binding=False):
    folder = Path(tempfile.mkdtemp())
    asset = Usd.Stage.CreateNew(str(folder / "m4.usda"))
    UsdGeom.Xform.Define(asset, "/M4")
    body = UsdGeom.Xform.Define(asset, "/M4/Body")
    for part in ("Hood", "Door"):  # CAD-style: every part has its own material in the asset
        mesh = UsdGeom.Cube.Define(asset, f"/M4/Body/{part}")
        grey = UsdShade.Material.Define(asset, f"/M4/Looks/grey_{part}")
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(grey)
    for wheel in ("Wheels_Sport", "Wheels_Classic"):
        UsdGeom.Xform.Define(asset, f"/M4/{wheel}")
    asset.SetDefaultPrim(asset.GetPrimAtPath("/M4"))
    asset.Save()
    stage = Usd.Stage.CreateNew(str(folder / "configurator.usda"))
    stage.DefinePrim("/World/M4").GetReferences().AddReference(str(folder / "m4.usda"))
    if local_binding:
        own = UsdShade.Material.Define(stage, "/World/Own")
        UsdShade.MaterialBindingAPI.Apply(stage.GetPrimAtPath("/World/M4/Body")).Bind(own)
    del body
    return stage


_PAINTS = [{"name": "Alpine White", "color": [0.9, 0.9, 0.88]}, {"name": "Sao Paulo Yellow", "color": [0.9, 0.7, 0.0]}]
_WHEELS = {"Sport": "/World/M4/Wheels_Sport", "Classic": "/World/M4/Wheels_Classic"}


def test_configurator_builds_both_menus_and_every_option_works():
    stage = _car()
    preview = configurator.configurator_build(stage, "/World/M4", _PAINTS, ["/World/M4/Body"], _WHEELS)
    assert preview["ok"] and preview["plan"]["combinations"] == 4
    assert preview["plan"]["paint_options"] == ["Alpine_White", "Sao_Paulo_Yellow"]
    assert any("stronger than descendants" in n for n in preview["notes"])
    stack = UndoStack()
    done = configurator.configurator_build(stage, "/World/M4", _PAINTS, ["/World/M4/Body"], _WHEELS,
                                           select={"paint": "Sao Paulo Yellow"}, undo_stack=stack, dry_run=False)
    assert done["ok"] and not done["broken_options"], done
    car = stage.GetPrimAtPath("/World/M4")
    assert car.GetVariantSet("paint").GetVariantSelection() == "Sao_Paulo_Yellow"
    hood = stage.GetPrimAtPath("/World/M4/Body/Hood")
    bound = UsdShade.MaterialBindingAPI(hood).ComputeBoundMaterial()[0]
    assert str(bound.GetPath()) == "/World/M4/Looks/Paint_Sao_Paulo_Yellow"  # wins over the part's own grey
    assert stack.undo_last(stage=stage, dry_run=False)["ok"] and not car.GetVariantSets().GetNames()
    again = _car()
    configurator.configurator_build(again, "/World/M4", _PAINTS, ["/World/M4/Body"], _WHEELS, dry_run=False)
    again.GetPrimAtPath("/World/M4").GetVariantSet("wheels").SetVariantSelection("Classic")
    assert UsdGeom.Imageable(again.GetPrimAtPath("/World/M4/Wheels_Sport")).ComputeVisibility() == "invisible"
    assert UsdGeom.Imageable(again.GetPrimAtPath("/World/M4/Wheels_Classic")).ComputeVisibility() == "inherited"


def test_configurator_blocks_the_local_opinion_trap():
    stage = _car(local_binding=True)
    blocked = configurator.configurator_build(stage, "/World/M4", _PAINTS, ["/World/M4/Body"])
    assert not blocked["ok"] and blocked["blockers"][0]["property"] == "material:binding"
    assert "LOCAL" in blocked["error"]
    outside = configurator.configurator_build(stage, "/World/M4", _PAINTS, ["/World/Own"])
    assert not outside["ok"] and "not under" in outside["error"]
