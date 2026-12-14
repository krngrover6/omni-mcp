"""prim_compare and scene_outline."""
from __future__ import annotations

import tempfile
from pathlib import Path

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import prim_tools as P


def _cars() -> Usd.Stage:
    s = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(s, "/World")
    s.SetDefaultPrim(s.GetPrimAtPath("/World"))
    for name, x, colour in (("CarA", 0, (1, 0, 0)), ("CarB", 5, (1, 0, 0)), ("CarC", 10, (0, 0, 1))):
        car = UsdGeom.Xform.Define(s, f"/World/{name}")
        car.AddTranslateOp().Set(Gf.Vec3d(x, 0, 0))
        mat = UsdShade.Material.Define(s, f"/World/{name}/Looks/Paint")  # each car has its OWN material
        body = UsdGeom.Cube.Define(s, f"/World/{name}/Body")
        body.GetDisplayColorAttr().Set([Gf.Vec3f(*colour)])
        UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(mat)
    UsdGeom.Sphere.Define(s, "/World/CarC/Spoiler")
    return s


def test_compare_same_and_different():
    s = _cars()
    same = P.prim_compare(s, "/World/CarA", "/World/CarB")
    assert same["difference_count"] == 0 and same["top_transforms_differ"]
    assert "same" in same["plain"]
    diff = P.prim_compare(s, "/World/CarA", "/World/CarC")
    whats = {(d["prim"], d["what"]) for d in diff["differences"]}
    assert ("/Body", "primvars:displayColor") in whats
    assert diff["only_in_b"] == ["/Spoiler"]
    assert not P.prim_compare(s, "/World/CarA", "/Nope")["ok"]


def test_outline_folds_lookalikes_and_writes():
    s = _cars()
    for i in range(6):
        UsdGeom.Xform.Define(s, f"/World/Fence_{i:02d}")
    with tempfile.TemporaryDirectory() as tmp:
        old, P.WORKSPACE = P.WORKSPACE, Path(tmp)
        try:
            r = P.scene_outline(s, depth=2, fold_after=2, out_name="t")
            text = Path(r["file"]).read_text(encoding="utf-8")
        finally:
            P.WORKSPACE = old
    assert "... 4 more like Fence_00" in text and r["folded"] == 4
    assert "- World (Xform)" in text and "CarA (Xform)" in text
    assert "file" not in P.scene_outline(s, write=False)
