"""scene_measure / scene_clash_check / scene_floor_plan on a tiny mm, Z-up line of boxes."""
from __future__ import annotations

import tempfile
from pathlib import Path

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

from omniverse_scene_mcp import measure_tools as m


def _line() -> Usd.Stage:
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(stage, 0.001)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    UsdGeom.Scope.Define(stage, "/Render")
    # three 1 m machines: A at x 0, B at x 1500 (500 mm gap), C overlapping B by 200 mm, D floating 300 mm up
    for name, x, z in (("A", 0, 500), ("B", 1500, 500), ("C", 2300, 500), ("D", 6000, 800)):
        xf = UsdGeom.Xform.Define(stage, f"/World/{name}")
        xf.AddTranslateOp().Set(Gf.Vec3d(x, 0, z))
        cube = UsdGeom.Cube.Define(stage, f"/World/{name}/Body")
        cube.GetSizeAttr().Set(1000.0)
    # an L-shaped part: two bars whose world boxes overlap E's box but not its bars
    for name, x, y in (("L/Bar1", 10000, 0), ("L/Bar2", 10000, 2000)):
        c = UsdGeom.Cube.Define(stage, f"/World/{name}")
        c.AddTranslateOp().Set(Gf.Vec3d(x, y, 500))
        c.GetSizeAttr().Set(400.0)
    e = UsdGeom.Cube.Define(stage, "/World/E")
    e.AddTranslateOp().Set(Gf.Vec3d(10000, 1000, 500))
    e.GetSizeAttr().Set(300.0)
    return stage


def test_measure_size_and_gap():
    s = _line()
    one = m.scene_measure(s, "/World/A")
    assert one["a_size"]["x"]["mm"] == 1000.0 and "1.000 x 1.000 x 1.000 m" in one["plain"]
    two = m.scene_measure(s, "/World/A", "/World/B")
    assert two["gap_per_axis"]["x"]["mm"] == 500.0 and not two["boxes_overlap"]
    assert two["closest_box_gap"]["mm"] == 500.0 and two["centre_distance"]["m"] == 1.5
    clash = m.scene_measure(s, "/World/B", "/World/C")
    assert clash["boxes_overlap"] and clash["gap_per_axis"]["x"]["mm"] == -200.0
    assert not m.scene_measure(s, "/Nope")["ok"]


def test_clash_check_children_and_l_shape():
    s = _line()
    r = m.scene_clash_check(s)
    assert r["level"] == "children of /World"  # defaultPrim's children, /Render ignored
    pairs = {(c["a"], c["b"]): c for c in r["clashes"]}
    bc = pairs.get(("/World/B", "/World/C")) or pairs.get(("/World/C", "/World/B"))
    assert bc and bc["result"] == "overlap" and bc["depth"]["mm"] == 200.0 and bc["meshes_touch"]
    le = pairs.get(("/World/L", "/World/E")) or pairs.get(("/World/E", "/World/L"))
    assert le and le["result"].startswith("boxes only")
    near = m.scene_clash_check(s, min_gap=600)
    assert any(c["result"] == "too close" for c in near["clashes"])  # A-B 500 mm < 600
    ignored = m.scene_clash_check(s, ignore=["/World/C"])
    assert not any("/World/C" in (c["a"], c["b"]) for c in ignored["clashes"])


def test_floor_plan_flags_and_svg():
    s = _line()
    with tempfile.TemporaryDirectory() as tmp:
        old, m.WORKSPACE = m.WORKSPACE, Path(tmp)
        r = m.scene_floor_plan(s, out_name="t", min_aisle=800)
        assert r["parts"] == 6 and Path(r["svg"]).read_text(encoding="utf-8").startswith("<svg")
        assert any(f.startswith("D ") for f in r["floating"])  # D sits 300 mm above the floor
        assert "B / C" in r["overlapping_footprints"]
        assert any(a.startswith("A - B") or a.startswith("B - A") for a in r["narrow_aisles"])
        assert "svg" not in m.scene_floor_plan(s, write=False)
        m.WORKSPACE = old


def test_clash_check_colliders_follow_physics_rules():
    s = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(s, UsdGeom.Tokens.z)

    def cube(path, x, body=True):
        c = UsdGeom.Cube.Define(s, path)
        c.AddTranslateOp().Set(Gf.Vec3d(x, 0, 0))
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        if body:
            UsdPhysics.RigidBodyAPI.Apply(c.GetPrim())
        return c.GetPrim()
    a, b = cube("/A", 0), cube("/B", 1.5)             # dynamic pair, 0.5 overlap
    cube("/S1", 10, False), cube("/S2", 10.5, False)   # static pair: ignored
    j1, j2 = cube("/J1", 20), cube("/J2", 21)          # joined by a joint: ignored
    joint = UsdPhysics.RevoluteJoint.Define(s, "/Joint")
    joint.CreateBody0Rel().SetTargets(["/J1"])
    joint.CreateBody1Rel().SetTargets(["/J2"])
    r = m.scene_clash_check(s, root_path="/", level="colliders")
    names = {frozenset((c["a"], c["b"])) for c in r["clashes"]}
    assert names == {frozenset(("/A", "/B"))} and r["level"] == "colliders"
    assert "1 joined/filtered" in r["skipped_by_physics_rules"]
    UsdPhysics.FilteredPairsAPI.Apply(a).CreateFilteredPairsRel().SetTargets(["/B"])
    assert m.scene_clash_check(s, root_path="/", level="colliders")["clashes"] == []
