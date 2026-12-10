"""Robot tools for NVIDIA's 6.2 course: USD vs URDF/MJCF, change kinds, fixed-base test stage, bulk joint properties."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
except ImportError:  # pragma: no cover
    raise unittest.SkipTest("pxr not available")

from omniverse_scene_mcp import features, robot_course as rc

URDF = """<robot name="toy">
  <link name="base"><inertial><mass value="0.5"/></inertial><collision/><collision/></link>
  <link name="upper"><inertial><mass value="0.2"/></inertial><collision/></link>
  <link name="marker"><inertial><mass value="0.0"/></inertial></link>
  <joint name="shoulder" type="revolute"><parent link="base"/><child link="upper"/><axis xyz="0 0 1"/>
    <limit lower="-1.5707963" upper="0.7853982" effort="1" velocity="2"/></joint>
  <joint name="marker_fix" type="fixed"><parent link="upper"/><child link="marker"/></joint>
</robot>"""

MJCF_MAIN = """<mujoco model="m"><compiler angle="radian"/>
  <default><joint axis="0 1 0" range="-1 1"/><default class="leg"><joint range="-0.5 0.5" damping="2"/></default></default>
  <worldbody><body name="torso"><geom size="0.1"/><site name="imu"/>
    <body name="thigh" childclass="leg"><joint name="hip"/><geom size="0.05" mass="0.3"/>
      <include file="part.xml"/></body></body></worldbody></mujoco>"""
MJCF_PART = """<mujoco><body name="shin"><joint name="knee" axis="1 0 0" class="main"/><geom contype="0" conaffinity="0"/></body></mujoco>"""


def _robot_file(folder: Path, mass_upper: float = 0.2, colour: tuple = (1, 0, 0)) -> Path:
    path = folder / "toy.usda"
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/toy")
    stage.SetDefaultPrim(root.GetPrim())
    for name, mass, z in (("base", 0.5, 0.3), ("upper", mass_upper, 0.5), ("marker", 0.0, 0.6)):
        body = UsdGeom.Xform.Define(stage, f"/toy/Geometry/{name}")
        body.AddTranslateOp().Set(Gf.Vec3d(0, 0, z))
        UsdPhysics.RigidBodyAPI.Apply(body.GetPrim())
        UsdPhysics.MassAPI.Apply(body.GetPrim()).CreateMassAttr(mass)
        if name != "marker":
            cube = UsdGeom.Cube.Define(stage, f"/toy/Geometry/{name}/shape")
            UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
            cube.CreateDisplayColorAttr([Gf.Vec3f(*colour)])
    UsdPhysics.ArticulationRootAPI.Apply(stage.GetPrimAtPath("/toy/Geometry/base"))
    joint = UsdPhysics.RevoluteJoint.Define(stage, "/toy/Physics/shoulder")
    joint.CreateAxisAttr("Z")
    joint.CreateLowerLimitAttr(-90.0)
    joint.CreateUpperLimitAttr(45.0)
    joint.CreateBody0Rel().SetTargets(["/toy/Geometry/base"])
    joint.CreateBody1Rel().SetTargets(["/toy/Geometry/upper"])
    drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
    drive.CreateStiffnessAttr(0.0)
    drive.CreateDampingAttr(0.0)
    fixed = UsdPhysics.FixedJoint.Define(stage, "/toy/Physics/marker_fix")
    fixed.CreateBody0Rel().SetTargets(["/toy/Geometry/upper"])
    fixed.CreateBody1Rel().SetTargets(["/toy/Geometry/marker"])
    material = UsdShade.Material.Define(stage, "/toy/Looks/Paint")
    shader = UsdShade.Shader.Define(stage, "/toy/Looks/Paint/Shader")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*colour))
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    stage.GetRootLayer().Save()
    return path


class RobotCourseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())

    def test_robot_vs_urdf(self) -> None:
        (self.tmp / "toy.urdf").write_text(URDF, encoding="utf-8")
        stage = Usd.Stage.Open(str(_robot_file(self.tmp)))
        result = rc.robot_vs_source(stage, source=str(self.tmp / "toy.urdf"))
        self.assertEqual(result["counts"], {"revolute": 1, "prismatic": 0, "rigid_bodies": 3, "fixed_joints": 1})
        self.assertEqual(result["total_mass_kg"], 0.7)
        source = result["source"]
        self.assertTrue(source["names_match"])
        self.assertEqual(source["joint_rows"][0]["status"], "match")
        self.assertEqual(source["mass_difference_kg"], 0.0)
        self.assertEqual(result["links_without_collider"], ["marker"])
        self.assertIn("marker", source["links_without_collider_in_source_too"])
        self.assertTrue(any("zero gains" in f for f in result["findings"]))
        self.assertEqual(result["base"], "floating (free base)")
        stage.GetPrimAtPath("/toy/Physics/shoulder").GetAttribute("physics:upperLimit").Set(10.0)
        again = rc.robot_vs_source(stage, source=str(self.tmp / "toy.urdf"))
        self.assertEqual(again["source"]["joint_rows"][0]["status"], "DIFFERS")

    def test_read_mjcf_defaults_childclass_include_and_radians(self) -> None:
        (self.tmp / "main.xml").write_text(MJCF_MAIN, encoding="utf-8")
        (self.tmp / "part.xml").write_text(MJCF_PART, encoding="utf-8")
        model = rc.read_mjcf(self.tmp / "main.xml")
        hip, knee = model["joints"]["hip"], model["joints"]["knee"]
        self.assertEqual((hip["axis"], round(hip["upper"], 2), hip["damping"]), ("Y", 28.65, 2.0))  # class leg
        self.assertEqual((knee["axis"], round(knee["upper"], 2)), ("X", 57.3))  # class main, from the include
        self.assertEqual(model["sites"], ["imu"])
        self.assertEqual(model["links"]["shin"]["collisions"], 0)
        self.assertEqual(rc.read_source(self.tmp / "main.xml")["format"], "mjcf")

    def test_change_kind_report_tells_looks_from_physics(self) -> None:
        a_dir, b_dir, c_dir = (self.tmp / n for n in "abc")
        for folder in (a_dir, b_dir, c_dir):
            folder.mkdir()
        a = _robot_file(a_dir)
        looks = rc.change_kind_report(a, _robot_file(b_dir, colour=(0, 0, 1)))
        self.assertEqual((looks["added"], looks["removed"]), (0, 0))
        self.assertEqual(looks["changed_by_kind"], {"material": 1, "other": 2})  # inputs:diffuseColor + 2 displayColor
        physics = rc.change_kind_report(a, _robot_file(c_dir, mass_upper=0.3))
        self.assertEqual(physics["changed_by_kind"], {"physics": 1})
        self.assertFalse(physics["looks_only"])
        self.assertEqual(physics["not_a_material"][0]["property"], "physics:mass")

    def test_robot_test_stage_previews_then_writes_a_fixed_base(self) -> None:
        asset = _robot_file(self.tmp)
        out = self.tmp / "work" / "tests" / "fixed_base.usda"
        preview = rc.robot_test_stage(str(asset), str(out), name="toy", height=0.125)
        self.assertTrue(preview["ok"] and not preview["written"] and not out.exists())
        self.assertEqual(preview["plan"]["reference"], "../../toy.usda")
        self.assertEqual(preview["plan"]["fixed_joint"]["body1"], "/World/toy/Geometry/base")
        self.assertEqual(preview["plan"]["fixed_joint"]["world_position"], [0.0, 0.0, 0.425])  # link z 0.3 + 0.125
        done = rc.robot_test_stage(str(asset), str(out), name="toy", height=0.125, ground=True, dry_run=False)
        self.assertTrue(done["written"] and out.is_file())
        stage = Usd.Stage.Open(str(out))
        self.assertTrue(stage.GetPrimAtPath("/World/toy/Geometry/base").HasAPI(UsdPhysics.ArticulationRootAPI))
        self.assertTrue(stage.GetPrimAtPath("/World/GroundPlane").HasAPI(UsdPhysics.CollisionAPI))
        self.assertFalse(rc.robot_test_stage(str(asset), str(out), dry_run=False)["ok"])  # exists: overwrite needed
        self.assertFalse(rc.robot_test_stage(str(asset), str(asset))["ok"])

    def test_joint_properties_converts_units_writes_and_undoes(self) -> None:
        from omniverse_scene_mcp.undo import UndoStack

        stage = Usd.Stage.Open(str(_robot_file(self.tmp)))
        preview = rc.robot_joint_properties(stage, joints="should*", friction=0.0048, stiffness_si=0.554,
                                            damping_si=0.053, max_velocity_rpm=123)
        self.assertTrue(preview["dry_run"] and not preview["written"])
        after = preview["plan"][0]["after"]
        self.assertAlmostEqual(after["drive:angular:physics:stiffness"], 0.00966912, places=7)
        self.assertEqual(after["physxJoint:maxJointVelocity"], 738.0)
        stack = UndoStack()
        done = rc.robot_joint_properties(stage, joints=["shoulder"], friction=0.0048, armature=0.0018,
                                         undo_stack=stack, dry_run=False)
        self.assertTrue(done["written"])
        prim = stage.GetPrimAtPath("/toy/Physics/shoulder")
        self.assertIn("PhysxJointAPI", rc._api_schemas(prim))
        self.assertAlmostEqual(prim.GetAttribute("physxJoint:armature").Get(), 0.0018, places=6)
        self.assertTrue(stack.undo_last(stage=stage, dry_run=False)["ok"])
        self.assertFalse(prim.GetAttribute("physxJoint:jointFriction").IsValid())
        self.assertFalse(rc.robot_joint_properties(stage, joints="nothing*", friction=1)["ok"])
        self.assertFalse(rc.robot_joint_properties(stage, friction=-1)["ok"])

    def test_registered(self) -> None:
        self.assertEqual(features.FEATURES["robot_vs_source"].location, "stage")
        self.assertTrue(features.FEATURES["robot_joint_properties"].mutates)
        self.assertTrue(features.FEATURES["robot_test_stage"].mutates)
        self.assertFalse(features.FEATURES["change_kind_report"].mutates)


def _run(name: str) -> None:  # the workspace runner calls plain test_ functions
    case = RobotCourseTests(name)
    case.setUp()
    getattr(case, name)()


def test_robot_vs_urdf():
    _run("test_robot_vs_urdf")


def test_read_mjcf():
    _run("test_read_mjcf_defaults_childclass_include_and_radians")


def test_change_kind_report():
    _run("test_change_kind_report_tells_looks_from_physics")


def test_robot_test_stage():
    _run("test_robot_test_stage_previews_then_writes_a_fixed_base")


def test_joint_properties():
    _run("test_joint_properties_converts_units_writes_and_undoes")


def test_registered():
    _run("test_registered")
