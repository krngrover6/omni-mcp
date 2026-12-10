"""scene_compare (two versions of a scene, composed) and light_check (lighting audit)."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("pxr not available")

from omniverse_scene_mcp import composer_review as cr  # noqa: E402


def _scene(path: Path, after: bool) -> None:
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    looks = [UsdShade.Material.Define(stage, f"/World/Looks/{n}") for n in ("Red", "Steel")]
    car = UsdGeom.Xform.Define(stage, "/World/Car")
    body = UsdGeom.Cube.Define(stage, "/World/Car/Body")
    UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(looks[1 if after else 0])
    body.GetSizeAttr().Set(2.0 if after else 1.0)
    car.AddTranslateOp().Set(Gf.Vec3d(250 if after else 0, 0, 0))       # cm: moves 2.5 m
    vs = car.GetPrim().GetVariantSets().AddVariantSet("paint")
    for v in ("red", "blue"):
        vs.AddVariant(v)
    vs.SetVariantSelection("blue" if after else "red")
    UsdGeom.Sphere.Define(stage, "/World/Props/Cone" if after else "/World/Cone")   # moved in the hierarchy
    if not after:
        UsdGeom.Cube.Define(stage, "/World/OldCrate")
    else:
        UsdGeom.Cube.Define(stage, "/World/NewLamp")
    for i in range(5):                          # the same change on 5 prims collapses into one line
        UsdGeom.Cube.Define(stage, f"/World/Fence/F{i}").CreateDisplayColorAttr(
            [(1, 0, 0)] if after else [(0, 0, 1)])
    cam = UsdGeom.Camera.Define(stage, "/OmniverseKit_Persp")
    cam.GetFocalLengthAttr().Set(24.0 if after else 18.0)
    stage.GetRootLayer().Save()


def test_scene_compare_lines():
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "car_v1.usda", Path(tmp) / "car_v2.usda"
        _scene(a, False)
        _scene(b, True)
        bak = Path(tmp) / "car_v1.usda.bak"            # a backup with a non-USD extension still opens
        shutil.copy(a, bak)
        r = cr.scene_compare(str(bak), str(b))
        text = "\n".join(r["lines"])
        assert r["ok"] and r["added"] == 2 and r["removed"] == 1 and r["moved"] == 1, r
        assert "added Cube /World/NewLamp" in text and "removed Cube /World/OldCrate" in text
        assert "moved/renamed in the hierarchy: /World/Cone -> /World/Props/Cone" in text
        assert "/World/Car/Body: material /World/Looks/Red -> /World/Looks/Steel" in text
        assert "/World/Car: variant paint red -> blue" in text
        assert "/World/Car/Body: size 1.0 -> 2.0" in text
        assert "5 prims under /World/Fence: primvars:displayColor" in text
        assert "/World/Car: moved 2.500 m" in text and "/World/Car/Body: moved" not in text   # parent moved only
        assert r["app_view_changes"] == 1 and "app view only" in text
        same = cr.scene_compare(str(a), str(a))
        assert same["lines"] == [] and "look the same" in same["plain"]


def test_scene_compare_instanceable_note_and_sublayers():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        asset = Usd.Stage.CreateNew(str(tmp / "fence.usda"))
        UsdGeom.Xform.Define(asset, "/Fence")
        UsdGeom.Cube.Define(asset, "/Fence/Mesh")
        asset.SetDefaultPrim(asset.GetPrimAtPath("/Fence"))
        asset.GetRootLayer().Save()
        Sdf.Layer.CreateNew(str(tmp / "props.usda")).Save()
        for name, inst in (("a.usda", False), ("b.usda", True)):
            s = Usd.Stage.CreateNew(str(tmp / name))
            f = s.DefinePrim("/World/F1")
            f.GetReferences().AddReference("./fence.usda")
            UsdGeom.Xformable(s.OverridePrim("/World/F1/Mesh")).AddTranslateOp().Set(Gf.Vec3d(0, 50, 0))
            f.SetInstanceable(inst)
            if inst:
                s.GetRootLayer().subLayerPaths.append("./props.usda")
            s.GetRootLayer().Save()
        r = cr.scene_compare(str(tmp / "a.usda"), str(tmp / "b.usda"))
        text = "\n".join(r["lines"])
        assert "/World/F1: instanceable False -> True" in text
        assert "stage: sublayers added: props.usda" in text
        assert "NOTE: 1 changed prims sit INSIDE prims that became instanceable" in text, text


def test_light_check_findings():
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    UsdLux.SphereLight.Define(stage, "/L/Bulb").CreateRadiusAttr(0.2)          # 0.2 cm = 2 mm
    UsdLux.SphereLight.Define(stage, "/L/Zero").CreateIntensityAttr(0.0)
    off = UsdLux.RectLight.Define(stage, "/L/Off").GetPrim()
    off.SetActive(False)
    for name in ("A", "B"):                                                 # the same light twice
        UsdLux.DiskLight.Define(stage, f"/L/{name}").CreateIntensityAttr(500.0)
    old = stage.DefinePrim("/L/Old", "SphereLight")                          # pre-2021 names
    old.CreateAttribute("intensity", Sdf.ValueTypeNames.Float).Set(300000.0)
    old.CreateAttribute("radius", Sdf.ValueTypeNames.Float).Set(24.5)
    sq = UsdLux.RectLight.Define(stage, "/L/Squashed")
    sq.AddScaleOp().Set(Gf.Vec3f(1, 3, 1))
    r = cr.light_check(stage)
    codes = {f["code"] for f in r["findings"]}
    assert {"light_tiny", "light_zero", "light_off", "light_duplicate", "light_legacy_names",
            "light_nonuniform_scale", "no_dome", "brightness_spread"} <= codes, codes
    row = {x["path"]: x for x in r["rows"]}
    assert row["/L/Off"].get("inactive") and "effective" not in row["/L/Off"]
    assert row["/L/Old"]["effective"] == 300000.0 and row["/L/Old"]["radius_m"] == 0.245
    empty = cr.light_check(Usd.Stage.CreateInMemory())
    assert [f["code"] for f in empty["findings"]] == ["no_lights"]


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    assert FEATURES["scene_compare"].location == "local" and FEATURES["light_check"].location == "stage"
