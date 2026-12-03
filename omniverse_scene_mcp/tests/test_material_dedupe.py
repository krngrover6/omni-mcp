"""material_dedupe on a Composer-like scene (Carpaint_02 + its drag copy Carpaint_03) and physics_drift maths."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import math
import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, material_dedupe, physics_drift

_MDL = "https://example.invalid/Carpaint/Carpaint_02.mdl"


def _mdl_material(stage, path, sub="Carpaint_02", roughness=None):
    material = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, f"{path}/Shader")
    shader.CreateImplementationSourceAttr("sourceAsset")
    shader.SetSourceAsset(Sdf.AssetPath(_MDL), "mdl")
    shader.SetSourceAssetSubIdentifier(sub, "mdl")
    if roughness is not None:
        shader.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(roughness)
    out = shader.CreateOutput("out", Sdf.ValueTypeNames.Token)
    material.CreateSurfaceOutput("mdl").ConnectToSource(out)
    return material


def _scene():
    """Root file (asset with its own two identical copies) + the user's sublayer with Carpaint_02 / _03."""
    folder = Path(tempfile.mkdtemp())
    asset = Usd.Stage.CreateNew(str(folder / "asset.usda"))
    for part in ("PartA", "PartB"):
        mesh = UsdGeom.Mesh.Define(asset, f"/Asset/{part}")
        mat = _mdl_material(asset, f"/Asset/{part}/Looks/grey", sub="Grey")
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
    asset.SetDefaultPrim(asset.GetPrimAtPath("/Asset"))
    asset.Save()
    stage = Usd.Stage.CreateNew(str(folder / "scene.usda"))
    mine = Sdf.Layer.CreateNew(str(folder / "mine.usda"))
    stage.GetRootLayer().subLayerPaths.append(mine.identifier)
    stage.DefinePrim("/World/Robot").GetReferences().AddReference(str(folder / "asset.usda"))
    stage.SetEditTarget(mine)
    keep = _mdl_material(stage, "/World/Looks/Carpaint_02")
    copy = _mdl_material(stage, "/World/Looks/Carpaint_03")
    _mdl_material(stage, "/World/Looks/Slightly_Rough", roughness=0.401)
    _mdl_material(stage, "/World/Looks/Rough", roughness=0.4)
    for path, material in (("/World/Box", keep), ("/World/Lid", copy), ("/World/Door", keep)):
        prim = UsdGeom.Cube.Define(stage, path).GetPrim()
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(material)
    return stage, mine


def test_finds_the_drag_copy_and_separates_asset_copies():
    stage, _ = _scene()
    result = material_dedupe.material_dedupe(stage)
    first = result["duplicate_groups"][0]
    assert first["keep"] == "/World/Looks/Carpaint_02" and first["keep_users"] == 2  # most users is the keeper
    assert [c["material"] for c in first["copies"]] == ["/World/Looks/Carpaint_03"]
    assert first["copies"][0]["in_your_files"] and first["copies"][0]["defined_in"] == "mine.usda"
    assert result["copies_in_your_files"] == 1 and result["copies_inside_assets"] == 1
    near = result["near_copies"]
    assert len(near) == 1 and sorted(near[0]["materials"]) == ["/World/Looks/Rough", "/World/Looks/Slightly_Rough"]
    assert result["dry_run"] and not result["written"]


def test_apply_rebinds_only_your_copies_and_lists_unused():
    stage, mine = _scene()
    done = material_dedupe.material_dedupe(stage, dry_run=False)
    assert [r["from"] for r in done["rebound"]] == ["/World/Looks/Carpaint_03"]
    lid = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath("/World/Lid")).GetDirectBinding().GetMaterialPath()
    assert str(lid) == "/World/Looks/Carpaint_02" and done["now_unused"] == ["/World/Looks/Carpaint_03"]
    part_b = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath("/World/Robot/PartB")).GetDirectBinding()
    assert str(part_b.GetMaterialPath()).endswith("PartB/Looks/grey")  # asset copies untouched by default
    assert "/World/Looks/Carpaint_03" in mine.ExportToString()  # the copy itself is never deleted by the tool
    both = material_dedupe.material_dedupe(_scene()[0], include_asset_copies=True, dry_run=False)
    assert len(both["rebound"]) == 2


def test_different_colours_are_not_near_copies_and_feature_is_registered():
    assert not material_dedupe._close("(1.0, 0.0, 0.0)", "(0.0, 0.0, 1.0)")
    assert material_dedupe._close("(0.878431, 0.94902, 1.0)", "(0.8784, 0.949, 1.0)")
    assert not material_dedupe._close("@a.mdl@", "@b.mdl@")
    assert features.FEATURES["material_dedupe"].mutates
    assert features.FEATURES["physics_drift_test"].location == "kit"


# ------------------------------------------------------------------------------------------------ drift maths


def _sample(frame, x, y, yaw_deg):
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    rows = [[c, s, 0, 0], [-s, c, 0, 0], [0, 0, 1, 0], [x, y, 0.5, 1]]
    return {"frame": frame, "position": [x, y, 0.5], "rows": rows}


def test_drift_maths_left_right_straight_and_reverse():
    straight = physics_drift.analyse_track([_sample(0, 0, 0, 0), _sample(240, 10, 0.02, 0.2)])
    assert straight["verdict"].startswith("Drives straight") and straight["forward_m"] == 10.0
    left = physics_drift.analyse_track([_sample(0, 0, 0, 0), _sample(120, 5, 0.2, 2), _sample(240, 10, 0.5, 4)])
    assert left["verdict"].startswith("Pulls LEFT") and left["drift_cm_per_m"] == 5.0
    assert left["heading_change_deg"] == 4.0 and left["max_sideways_m"] == 0.5
    # A car that drives along its local -X (like the Toyota's minus-forward wheels): forward stays positive.
    backwards = physics_drift.analyse_track([_sample(0, 0, 0, 0), _sample(240, -10, -0.3, -1)])
    assert backwards["forward_m"] == 10.0 and backwards["verdict"].startswith("Pulls")
    still = physics_drift.analyse_track([_sample(0, 0, 0, 0), _sample(240, 0.01, 0, 0)])
    assert "hardly moved" in still["verdict"]
    # centimetre stage: 1000 units = 10 m
    cm = physics_drift.analyse_track([_sample(0, 0, 0, 0), _sample(240, 1000, 50, 0)], mpu=0.01)
    assert cm["forward_m"] == 10.0 and cm["sideways_m"] == 0.5


def test_drift_test_without_kit_says_so():
    assert "Kit not available" in physics_drift.physics_drift_test("/World/Car")["message"]
