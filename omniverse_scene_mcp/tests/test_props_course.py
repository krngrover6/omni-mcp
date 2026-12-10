"""Course step 4 prop tools (T17-T23, T29): checked on small stages built here, so CI needs no course folder."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("pxr not available")

from omniverse_scene_mcp import debug_trainer, features, props_course as pc  # noqa: E402


def _can(folder: Path) -> Path:
    """The course's soda can (make_soda_can.py), built the same way."""
    out = folder / "soda_can.usda"
    stage = Usd.Stage.CreateNew(str(out))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/soda_can").GetPrim()
    stage.SetDefaultPrim(root)
    Usd.ModelAPI(root).SetKind("component")
    body = UsdGeom.Cylinder.Define(stage, "/soda_can/Body")
    body.GetAxisAttr().Set("Z")
    body.GetRadiusAttr().Set(0.033)
    body.GetHeightAttr().Set(0.123)
    body.AddTranslateOp().Set(Gf.Vec3d(0, 0, 0.0615))
    body.GetExtentAttr().Set([(-0.033, -0.033, -0.0615), (0.033, 0.033, 0.0615)])
    UsdPhysics.RigidBodyAPI.Apply(root)
    UsdPhysics.MassAPI.Apply(root).CreateMassAttr(0.384)
    UsdPhysics.CollisionAPI.Apply(body.GetPrim())
    from pxr import UsdShade

    mat = UsdShade.Material.Define(stage, "/soda_can/Looks/can_aluminum")
    UsdPhysics.MaterialAPI.Apply(mat.GetPrim()).CreateStaticFrictionAttr(0.4)
    UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
    for name, value in (("class", "can"), ("wikidata_qcode", "Q1121690")):
        root.CreateAttribute(f"semantics:labels:{name}", Sdf.ValueTypeNames.TokenArray).Set([value])
    stage.Save()
    return out


def test_inertia_matches_the_course_ball():
    shell = pc.inertia_for("sphere", 0.044, 0.06, hollow=True)
    assert shell["diagonal_inertia"] == [1.056e-4] * 3
    assert shell["other_choice"]["value"] == 6.336e-5
    assert pc.inertia_for("box", 1.0, (1, 1, 1))["diagonal_inertia"] == [0.1667] * 3
    assert not pc.inertia_for("cone", 1, 1)["ok"]


def test_prop_check_soda_can_like_check_asset():
    with tempfile.TemporaryDirectory() as tmp:
        stage = Usd.Stage.Open(str(_can(Path(tmp))))
        report = pc.prop_check(stage, measured_size_m=(0.066, 0.066, 0.123), measured_mass_kg=0.384,
                               expected_class="can", expected_qcode="Q1121690")
        assert report["size_m"] == [0.066, 0.066, 0.123] and report["lowest_z"] == 0, report
        assert report["problems"] == [], report["problems"]
        wrong = pc.prop_check(stage, measured_mass_kg=0.5, expected_class="bottle")
        assert "mass vs weighed" in wrong["problems"] and "class label on the root" in wrong["problems"]


def test_scale_trap_teddy():
    with tempfile.TemporaryDirectory() as tmp:
        asset = Path(tmp) / "teddy.usda"
        a = Usd.Stage.CreateNew(str(asset))
        bear = UsdGeom.Xform.Define(a, "/Bear")
        a.SetDefaultPrim(bear.GetPrim())
        bear.AddScaleOp().Set(Gf.Vec3f(0.01, 0.01, 0.01))
        UsdGeom.Cube.Define(a, "/Bear/Body").GetSizeAttr().Set(50)
        a.Save()
        scene = Usd.Stage.CreateInMemory()
        teddy = scene.DefinePrim("/World/TeddyBear")
        teddy.GetReferences().AddReference(str(asset))
        xf = UsdGeom.Xformable(teddy)
        xf.ClearXformOpOrder()
        xf.AddTranslateOp().Set(Gf.Vec3d(0.5, 1, 0))
        xf.AddRotateZOp().Set(30)
        found = pc.scale_trap_check(scene)["findings"]
        assert len(found) == 1 and found[0]["size_factor"] == 100.0, found
        child = scene.DefinePrim("/World/Good")
        UsdGeom.Xform.Define(scene, "/World/Good").AddTranslateOp().Set(Gf.Vec3d(1, 0, 0))
        scene.DefinePrim("/World/Good/Asset").GetReferences().AddReference(str(asset))
        assert len(pc.scale_trap_check(scene)["findings"]) == 1, child


def test_collider_fit_hollow_and_rest_offset():
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    # A basket corner built like SimReady meshes (closed, with thickness): a 5 cm floor slab + a 5 cm wall,
    # mostly empty inside its 1 m box (fill ~0.1). A paper-thin open surface would give no fill at all.
    bowl = UsdGeom.Mesh.Define(stage, "/World/Basket")
    pts, idx = [], []
    quads = [0, 3, 2, 1, 4, 5, 6, 7, 0, 1, 5, 4, 1, 2, 6, 5, 2, 3, 7, 6, 3, 0, 4, 7]  # outward faces of a box
    for lo, hi in (((0, 0, 0), (1, 1, 0.05)), ((0, 0, 0.05), (0.05, 1, 1))):
        base = len(pts)
        pts += [(x, y, z) for z in (lo[2], hi[2]) for (x, y) in ((lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]),
                                                                  (lo[0], hi[1]))]
        idx += [base + i for i in quads]
    bowl.GetPointsAttr().Set(pts)
    bowl.GetFaceVertexCountsAttr().Set([4] * 12)
    bowl.GetFaceVertexIndicesAttr().Set(idx)
    UsdPhysics.CollisionAPI.Apply(bowl.GetPrim())
    UsdPhysics.MeshCollisionAPI.Apply(bowl.GetPrim()).CreateApproximationAttr("convexHull")
    floor = UsdGeom.Cube.Define(stage, "/World/Floor")
    UsdPhysics.CollisionAPI.Apply(floor.GetPrim())
    floor.GetPrim().CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float).Set(0.008)
    codes = sorted(f["code"] for f in pc.collider_fit_check(stage)["findings"])
    assert codes == ["hull_fills_hollow", "rest_offset_floats"], codes


def test_heavy_dynamic_floor_in_scene_diagnose():
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    floor = UsdGeom.Cube.Define(stage, "/World/Floor")
    floor.AddScaleOp().Set(Gf.Vec3f(5, 5, 0.05))
    UsdPhysics.RigidBodyAPI.Apply(floor.GetPrim())
    UsdPhysics.CollisionAPI.Apply(floor.GetPrim())
    UsdPhysics.MassAPI.Apply(floor.GetPrim()).CreateMassAttr(25000)
    ball = UsdGeom.Sphere.Define(stage, "/World/Ball")
    ball.AddTranslateOp().Set(Gf.Vec3d(0, 0, 0.2))
    ball.GetRadiusAttr().Set(0.06)
    UsdPhysics.RigidBodyAPI.Apply(ball.GetPrim())
    UsdPhysics.CollisionAPI.Apply(ball.GetPrim())
    codes = [f["code"] for f in debug_trainer.diagnose(stage, "physics")["findings"]]
    assert "heavy_dynamic_support" in codes, codes
    UsdPhysics.RigidBodyAPI(floor.GetPrim()).CreateKinematicEnabledAttr(True)
    codes = [f["code"] for f in debug_trainer.diagnose(stage, "physics")["findings"]]
    assert "heavy_dynamic_support" not in codes, codes


def test_contract_and_path_usage():
    stage = Usd.Stage.CreateInMemory()
    for path in pc.PLAYROOM_CONTRACT["paths"]:
        stage.DefinePrim(path)
    ball = stage.GetPrimAtPath("/World/Ball120")
    ball.CreateAttribute("semantics:labels:class", Sdf.ValueTypeNames.TokenArray).Set(["ball"])
    assert pc.scene_contract_check(stage)["pass"]
    stage.DefinePrim("/World/Toys/Toy00_Block")
    stage.DefinePrim("/World/Balls/Ball120")
    stage.RemovePrim("/World/Ball120")
    result = pc.scene_contract_check(stage)
    assert not result["pass"] and result["renamed_or_moved"][0]["found_at"] == ["/World/Balls/Ball120"]
    assert result["children_without_class"] == ["/World/Toys/Toy00_Block"]
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "game.py").write_text('BALL = "/World/Ball120"\nOTHER = "/World/Ball1200"\n', encoding="utf-8")
        usage = pc.path_usage_find("/World/Ball120", tmp)
        assert [h["file"] for h in usage["files"]] == ["game.py"] and usage["files"][0]["uses"] == 1


def test_launch_and_drop_maths_and_registry():
    line = pc.isaac_launch("nurec")
    assert "--/rtx/spg/enabled=true" in line["powershell"] and line["flags"][-2:] == ["--enable", "omni.rtx.spg"]
    assert not pc.isaac_launch("vr")["ok"]
    track = [(0.0, 0.0, 0.26 - 0.01 * i, [1, 0, 0, 0]) for i in range(20)] + [(0.0, 0.0, 0.0615, [1, 0, 0, 0])] * 40
    summary = pc.drop_summary(track, 60.0, expected_rest_z=0.0615, mass=0.384, measured_mass_kg=0.384)
    assert summary["tilt_deg"] == 0 and summary["rest_error_cm"] == 0 and summary["settled_after_s"] == 0.35
    for name in ("prop_check", "collider_fit_check", "scale_trap_check", "scene_contract_check", "inertia_for",
                 "path_usage_find", "isaac_launch", "prop_drop_place"):
        assert name in features.FEATURES, name


def test_offline_pack_short_hugging_face_folders():
    from omniverse_scene_mcp import offline_pack as op

    root = Path("C:/pack")
    url = ("https://huggingface.co/datasets/nvidia/simready-assets/resolve/a72e6a76d53501cbf5a719910a674eb2c1f6f161/"
           "environment_floor_a01/simready_usd/payloads/instances_physx.usda")
    local = op.local_copy_path(url, root)
    assert local.parts[1:4] == ("pack", "hf", "a72e6a76d53501cbf5a719910a674eb2c1f6f161"), local
    assert op._url_of(local, root) == url
    dep = url.rsplit("/payloads/", 1)[0] + "/textures/a.png"
    assert op._dep_dest(url, local, dep, root) == local.parents[1] / "textures" / "a.png"
