"""Robot setup checks from the SO-100 arm livestream (OpenUSD Insiders, LycheeAI + NVIDIA's Isaac team, 2026-12-03).

The video's imported arm misbehaved in three ways that are tedious to find by clicking:

* robot_gains_check: the URDF's drive stiffness/damping were ~100x or ~1000x too small (a cm/mm-to-metre mistake from
  the CAD exporter), so the arm sagged and wobbled in the Physics Inspector. This works out, per joint, how far gravity
  would pull it off its target (worst pose), how fast it responds and whether it wobbles, the motor force needed, a
  starting stiffness/damping, and spots a whole robot that is off by the same 100x / 1000x factor.
* robot_articulation_root_check: the importer put the articulation root on root_joint (a fixed joint to the world)
  and the guests moved it to the base link for their (older) Isaac Lab. Checked on Isaac 6.1's own assets: that
  fixed-base pattern is valid (ur10e.usd, Isaac Lab AutoMate franka_mimic.usd), so it is a note; a root on any other
  joint, a child link or a prim without links is the real error.
* robot_collision_check: which collision shape each part uses (convex hull = cheap shrink-wrap, convex decomposition,
  SDF), which concave contact parts (gripper fingers) need a better one, and the "exploding robot": colliders of
  different parts already overlapping at frame 0 while self-collision is on (PhysX's default).

Pure pxr, read-only. Numbers marked "rule of thumb" are starting points, not physics laws: as the NVIDIA guests said,
drive gains are simulation parameters, tuned (and randomized for sim-to-real), not measured constants.
"""

from __future__ import annotations

import math
import re
from typing import Any

G = 9.81  # m/s^2
MAX_JOINTS = 64
MAX_LINKS = 64
MAX_POINTS = 400  # points sampled per collider for the overlap test
SAG_DEG_OK = 5.0  # rule of thumb: more sag than this under gravity = too soft for a position-controlled arm
SAG_MM_OK = 10.0
TARGET_SAG_DEG = 1.0  # suggested stiffness holds within 1 degree / 2 mm of the target in the worst pose
TARGET_SAG_MM = 2.0
MIN_SUGGEST_HZ = 5.0  # and responds at least this fast (rule of thumb)
CONTACT_FILL = 0.75  # a contact part filling less of its convex wrap than this: the hull changes the grip (rule of thumb)
CONCAVE_FILL = 0.5  # any part below this: the hull leaves big gaps
CONTACT_NAMES = re.compile(r"finger|gripper|jaw|claw|hand|pad|tip|grasp|pinch", re.IGNORECASE)
SELF_COLLISION_ATTR = "physxArticulation:enabledSelfCollisions"  # PhysX schema default: 1 (Isaac 6.1 PhysxSchema)


# --- shared helpers ------------------------------------------------------------------------------------------------


def _start(stage: Any, robot_root: Any) -> Any:
    if robot_root is None or robot_root == "":
        return stage.GetPseudoRoot()
    if not isinstance(robot_root, str) or not robot_root.startswith("/"):
        raise ValueError("robot_root must be an absolute prim path such as '/World/so100', or None for the whole stage")
    prim = stage.GetPrimAtPath(robot_root)
    if not prim:
        raise ValueError(f"No prim at {robot_root}")
    return prim


def _prims(start: Any) -> Any:
    """Every prim below start, including inside instances (importers make collision meshes instanceable)."""
    from pxr import Usd

    return Usd.PrimRange(start, Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate))


def _units(stage: Any) -> tuple[float, float]:
    from pxr import UsdGeom, UsdPhysics

    mpu = float(UsdGeom.GetStageMetersPerUnit(stage)) or 1.0
    getter = getattr(UsdPhysics, "GetStageKilogramsPerUnit", None)
    kpu = float(getter(stage)) if getter else 1.0
    return mpu, (kpu or 1.0)


def _targets(rel: Any) -> list[str]:
    return [str(path) for path in rel.GetTargets()] if rel else []


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _r(value: Any, digits: int = 3) -> Any:
    number = _num(value)
    if number is None:
        return None
    if number == 0:
        return 0.0
    return round(number, max(digits, digits - int(math.floor(math.log10(abs(number)))) - 1))


class _Robot:
    """Joints, links, masses and frames of the robots under one prim (world units -> SI where stated)."""

    def __init__(self, stage: Any, start: Any) -> None:
        from pxr import Usd, UsdGeom, UsdPhysics

        self.stage = stage
        self.mpu, self.kpu = _units(stage)
        self.up = str(UsdGeom.GetStageUpAxis(stage))
        self.cache = UsdGeom.XformCache()
        self.bbox = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render,
                                                                UsdGeom.Tokens.proxy, UsdGeom.Tokens.guide])
        self.joints: list[Any] = []
        self.links: dict[str, Any] = {}
        self.roots: list[Any] = []
        for prim in _prims(start):
            if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
                self.roots.append(prim)
            if prim.IsA(UsdPhysics.Joint) and len(self.joints) < MAX_JOINTS:
                self.joints.append(prim)
            elif prim.HasAPI(UsdPhysics.RigidBodyAPI) and len(self.links) < MAX_LINKS:
                self.links[str(prim.GetPath())] = prim
        self.children: dict[str, list[tuple[str, Any]]] = {}
        self.parent_of: dict[str, str] = {}
        for joint in self.joints:
            j = UsdPhysics.Joint(joint)
            # A body that is not a rigid body but holds the robot's links (Isaac Lab's so101.usda bolts root_joint to
            # its own top Xform) is the static world for PhysX, not a link.
            b0, b1 = [[path for path in _targets(rel) if not self._world_anchor(stage, path)]
                      for rel in (j.GetBody0Rel(), j.GetBody1Rel())]
            for path in b0 + b1:
                prim = stage.GetPrimAtPath(path)
                if prim and path not in self.links:
                    self.links[path] = prim
            if b0 and b1:
                self.children.setdefault(b0[0], []).append((b1[0], joint))
                self.parent_of[b1[0]] = b0[0]
        self._mass: dict[str, tuple[float, bool]] = {}

    def _world_anchor(self, stage: Any, path: str) -> bool:
        from pxr import UsdPhysics

        prim = stage.GetPrimAtPath(path)
        if not prim or prim.HasAPI(UsdPhysics.RigidBodyAPI):
            return False
        return any(link.startswith(path + "/") for link in self.links)

    # frames ------------------------------------------------------------------------------------------------------

    def world(self, prim: Any) -> Any:
        return self.cache.GetLocalToWorldTransform(prim)

    def box(self, prim: Any) -> Any:
        return self.bbox.ComputeWorldBound(prim).ComputeAlignedRange()

    def centre_m(self, link_path: str) -> Any:
        """World centre of mass of a link in metres: authored centerOfMass, else its bounding-box centre."""
        from pxr import Gf, UsdPhysics

        prim = self.links[link_path]
        if prim.HasAPI(UsdPhysics.MassAPI):
            com = UsdPhysics.MassAPI(prim).GetCenterOfMassAttr().Get()
            if com is not None and all(math.isfinite(v) and abs(v) < 1e10 for v in com):
                return self.world(prim).Transform(Gf.Vec3d(*com)) * self.mpu
        box = self.box(prim)
        centre = box.GetMidpoint() if not box.IsEmpty() else self.world(prim).ExtractTranslation()
        return Gf.Vec3d(centre) * self.mpu

    def size_m(self, link_path: str) -> float:
        box = self.box(self.links[link_path])
        return 0.0 if box.IsEmpty() else box.GetSize().GetLength() * self.mpu

    def mass_kg(self, link_path: str) -> tuple[float, bool]:
        """(kg, estimated?) authored MassAPI mass, else bounding-box volume x 1000 kg/m^3 (water: a rough guess)."""
        from pxr import UsdPhysics

        if link_path in self._mass:
            return self._mass[link_path]
        prim = self.links[link_path]
        mass = UsdPhysics.MassAPI(prim).GetMassAttr().Get() if prim.HasAPI(UsdPhysics.MassAPI) else None
        if _num(mass) and mass > 0:
            result = (float(mass) * self.kpu, False)
        else:
            box = self.box(prim)
            size = box.GetSize() * self.mpu if not box.IsEmpty() else None
            result = ((size[0] * size[1] * size[2] * 1000.0) if size else 0.0, True)
        self._mass[link_path] = result
        return result

    def joint_frame_m(self, joint: Any) -> tuple[Any, Any]:
        """(world point in metres, world unit axis) of a revolute/prismatic joint."""
        from pxr import Gf, UsdPhysics

        j = UsdPhysics.Joint(joint)
        axis_token = str(joint.GetAttribute("physics:axis").Get() or "X")
        local_axis = Gf.Vec3d(*(1.0 if axis_token == name else 0.0 for name in "XYZ"))
        for rel, pos_attr, rot_attr in ((j.GetBody0Rel(), j.GetLocalPos0Attr(), j.GetLocalRot0Attr()),
                                        (j.GetBody1Rel(), j.GetLocalPos1Attr(), j.GetLocalRot1Attr())):
            bodies = _targets(rel)
            body = self.stage.GetPrimAtPath(bodies[0]) if bodies else None
            if not body:
                continue
            matrix = self.world(body)
            pos = Gf.Vec3d(*(pos_attr.Get() or (0, 0, 0)))
            rot = rot_attr.Get()
            direction = Gf.Rotation(Gf.Quatd(rot)).TransformDir(local_axis) if rot is not None else local_axis
            world_dir = matrix.TransformDir(direction)
            length = world_dir.GetLength()
            return matrix.Transform(pos) * self.mpu, (world_dir / length if length > 0 else local_axis)
        return Gf.Vec3d(0, 0, 0), local_axis

    def downstream(self, joint: Any) -> list[str]:
        """Links moved by this joint: its body1 and everything hanging below it."""
        from pxr import UsdPhysics

        b1 = _targets(UsdPhysics.Joint(joint).GetBody1Rel())
        if not b1:
            return []
        seen, todo = [], [b1[0]]
        while todo:
            path = todo.pop()
            if path in seen or path not in self.links:
                continue
            seen.append(path)
            todo.extend(child for child, _ in self.children.get(path, []))
        return seen

    def down(self) -> Any:
        from pxr import Gf

        return Gf.Vec3d(*(-1.0 if self.up == name else 0.0 for name in "XYZ"))


def _drive(joint: Any, kind: str) -> dict[str, Any] | None:
    from pxr import UsdPhysics

    if not joint.HasAPI(UsdPhysics.DriveAPI, kind):
        return None
    api = UsdPhysics.DriveAPI(joint, kind)
    return {"stiffness": _num(api.GetStiffnessAttr().Get()) or 0.0, "damping": _num(api.GetDampingAttr().Get()) or 0.0,
            "maxForce": _num(api.GetMaxForceAttr().Get()), "type": str(api.GetTypeAttr().Get() or "force")}


# --- 1. gains + unit scale -----------------------------------------------------------------------------------------


def _physics_steps_per_second(stage: Any) -> float:
    """physxScene:timeStepsPerSecond of the first PhysicsScene; PhysX's default is 60."""
    for prim in stage.Traverse():
        if prim.GetTypeName() == "PhysicsScene":
            value = prim.GetAttribute("physxScene:timeStepsPerSecond").Get() if prim.HasAttribute(
                "physxScene:timeStepsPerSecond") else None
            if value:
                return float(value)
            break
    return 60.0


def robot_gains_check(stage: Any, robot_root: Any = None) -> dict[str, Any]:
    """Read-only: are the robot's drive stiffness/damping believable? Per hinge/slider with a drive: how far gravity
    pulls it off its target in the worst pose (sag), how fast it responds (natural frequency), whether it wobbles
    (damping ratio), whether maxForce can even hold the weight, and a starting stiffness/damping (rule of thumb:
    within 1 deg / 2 mm, at least 5 Hz, critically damped) to try with robot_drive_gains. Also spots a whole robot
    that is ~100x / ~1000x too soft (a cm/mm-to-metre mistake from the CAD/URDF exporter, as on the SO-100 arm in
    the OpenUSD livestream). robot_root limits it to one robot."""
    from pxr import Gf, UsdPhysics

    robot = _Robot(stage, _start(stage, robot_root))
    deg = 180.0 / math.pi
    torque_si = robot.kpu * robot.mpu ** 2  # USD torque (kg*unit^2/s^2) -> N*m
    rows, findings, estimated = [], [], set()
    steps_per_s = _physics_steps_per_second(stage)
    for joint in robot.joints:
        hinge = joint.IsA(UsdPhysics.RevoluteJoint)
        if not hinge and not joint.IsA(UsdPhysics.PrismaticJoint):
            continue
        drive = _drive(joint, "angular" if hinge else "linear")
        name = joint.GetName()
        row: dict[str, Any] = {"joint": str(joint.GetPath()), "kind": "hinge" if hinge else "slider"}
        if drive is None:
            row["verdict"] = "no drive (free joint): nothing to tune"
            rows.append(row)
            continue
        row.update({"stiffness": drive["stiffness"], "damping": drive["damping"], "maxForce": drive["maxForce"]})
        links = robot.downstream(joint)
        point, axis = robot.joint_frame_m(joint)
        mass, inertia, moment = 0.0, 0.0, Gf.Vec3d(0, 0, 0)
        for path in links:
            kg, guess = robot.mass_kg(path)
            if guess:
                estimated.add(path)
            centre = robot.centre_m(path)
            mass += kg
            moment += centre * kg
            offset = centre - point
            perp = offset - axis * (offset * axis)
            inertia += kg * (perp * perp + robot.size_m(path) ** 2 / 12.0)
        row["moving_mass_kg"] = _r(mass)
        if mass <= 0:
            row["verdict"] = "nothing (no massive link) hangs on this joint: cannot judge"
            rows.append(row)
            continue
        down = robot.down()
        if hinge:
            com = moment / mass - point
            arm = (com - axis * (com * axis)).GetLength()
            g_perp = math.sqrt(max(0.0, 1.0 - (down * axis) ** 2))
            load = mass * G * arm * g_perp  # N*m, worst pose about this axis
            k = drive["stiffness"] * deg * torque_si  # N*m per rad
            c = drive["damping"] * deg * torque_si
            to_usd = deg * torque_si
            row["gravity_torque_Nm"] = _r(load)
        else:
            load = mass * G * abs(down * axis)  # N
            k = drive["stiffness"] * robot.kpu  # N/m (unit/unit cancels length)
            c = drive["damping"] * robot.kpu
            to_usd = robot.kpu
            inertia = mass
            row["gravity_force_N"] = _r(load)
        if k <= 0:
            row["verdict"] = ("stiffness 0: a velocity drive (holds a speed, not a position)"
                              if c > 0 else "stiffness and damping are 0: the motor does nothing")
            rows.append(row)
            continue
        sag = load / k
        row["sag"] = f"{_r(sag * deg, 2)} deg" if hinge else f"{_r(sag * 1000, 2)} mm"
        row["_sag"] = sag * deg if hinge else sag * 1000
        omega = math.sqrt(k / inertia) if inertia > 0 else None
        row["natural_frequency_hz"] = _r(omega / (2 * math.pi)) if omega else None
        zeta = c / (2 * math.sqrt(k * inertia)) if inertia > 0 else None
        row["damping_ratio"] = _r(zeta)
        notes, info = [], []
        limit = SAG_DEG_OK if hinge else SAG_MM_OK
        if row["_sag"] > limit:
            notes.append(f"too soft: gravity alone pulls it {row['sag']} off its target in the worst pose")
        # Rule of thumb: PhysX joint drives are implicit, and implicit stepping adds its own damping, ratio about
        # omega*dt/2. NVIDIA's so100.usd / so101 are tuned on that (authored ratio 0.007-0.1 at 60 steps/s).
        solver_zeta = omega / (2 * steps_per_s) if omega else 0.0
        if zeta is not None and omega:
            row["effective_damping_ratio"] = _r(zeta + solver_zeta)
        if zeta is not None and zeta < 0.1 and zeta + solver_zeta >= 0.1:
            info.append(f"low authored damping ratio {row['damping_ratio']}, but PhysX's implicit drive at "
                        f"{steps_per_s:g} steps/s adds about {_r(solver_zeta)}: settles on its own, fine")
        elif zeta is not None and zeta < 0.1:
            notes.append(f"barely damped (ratio {row['damping_ratio']}): it overshoots and wobbles")
        elif zeta is not None and zeta > 5:
            # NVIDIA's own robots (franka.usd: ratio 8-200) are tuned like this: smooth, no overshoot. Info only.
            info.append(f"heavily damped (ratio {row['damping_ratio']}): smooth and slow, the usual choice in sim")
        max_force = drive["maxForce"]
        if max_force is not None and max_force < 1e30:
            limit_si = max_force * (torque_si if hinge else robot.kpu * robot.mpu)
            if limit_si < load:
                notes.append(f"maxForce {max_force} is weaker than the weight it must hold "
                             f"({_r(load)} {'N*m' if hinge else 'N'}): the joint cannot hold itself up")
        # Suggested start (rule of thumb), back in this stage's USD units.
        k_hold = load / (math.radians(TARGET_SAG_DEG) if hinge else TARGET_SAG_MM / 1000)
        k_fast = inertia * (2 * math.pi * MIN_SUGGEST_HZ) ** 2
        # Never suggest a weaker spring than the one already there: a stiff but wobbly joint only needs damping.
        k_new = max(k_hold, k_fast, k) if row["_sag"] > limit else k
        c_new = max(2 * math.sqrt(k_new * inertia), c)
        if notes:  # only where something is wrong: a tuned joint keeps its own values
            row["suggested"] = {"stiffness": _r(k_new / to_usd), "damping": _r(c_new / to_usd)}
        row["verdict"] = "; ".join(notes + info) if notes or info else "believable"
        for note in notes:
            findings.append(f"{name}: {note}")
        rows.append(row)
    judged = [row for row in rows if "_sag" in row]
    scale = None
    if len(judged) >= 2:
        soft = [row for row in judged if row["_sag"] > (SAG_DEG_OK if row["kind"] == "hinge" else SAG_MM_OK)]
        if len(soft) >= 0.6 * len(judged):
            for factor in (10, 100, 1000, 10000):
                fixed = [row for row in judged if row["_sag"] / factor <= (SAG_DEG_OK if row["kind"] == "hinge" else SAG_MM_OK)]
                if len(fixed) >= 0.8 * len(judged):
                    scale = factor
                    break
    if scale:
        why = {100: "a centimetre-to-metre mix-up (100 = 1 m / 1 cm)", 1000: "a millimetre-to-metre mix-up (1000)",
               10: "a unit or exporter mistake", 10000: "a cm-to-m mix-up counted twice (lengths are squared in torques)"}
        findings.insert(0, f"The whole robot is about {scale}x too soft: {len(soft)} of {len(judged)} driven joints sag, "
                           f"and {scale}x stiffer fixes most of them. That pattern points to {why[scale]} in the CAD/URDF "
                           f"export, like the SO-100 arm in the video. Try robot_drive_gains(robot_root=..., scale={scale}) "
                           f"(multiplies every joint's own stiffness and damping; dry run first), then run this check "
                           f"again.")
    if robot.mpu != 1.0 and judged:
        findings.append(f"This stage is in {robot.mpu} m units. USD gains are in stage units (torque = kg*unit^2/s^2), "
                        f"so the same real motor needs a {_r(1 / robot.mpu ** 2)}x bigger number here than in a metre "
                        "stage. A robot copied between stages in different units keeps the number and changes strength.")
    for row in rows:
        row.pop("_sag", None)
    if estimated:
        findings.append(f"{len(estimated)} link(s) have no authored mass (e.g. {sorted(estimated)[0]}); their mass was "
                        "guessed from the bounding box at 1000 kg/m^3, so treat those numbers as rough.")
    if not rows:
        plain = "No hinge or slider joints found here: pass robot_root, or check the robot is loaded."
    elif findings:
        plain = f"{len(findings)} finding(s). First: {findings[0]}"
    else:
        plain = "Every driven joint holds against gravity and is reasonably damped."
    return {"ok": True, "read_only": True, "units": {"meters_per_unit": robot.mpu, "kilograms_per_unit": robot.kpu,
                                                     "up_axis": robot.up},
            "joints": rows, "findings": findings[:30], "rule_of_thumb": (
                f"sag over {SAG_DEG_OK} deg / {SAG_MM_OK} mm = too soft; suggested = hold within {TARGET_SAG_DEG} deg / "
                f"{TARGET_SAG_MM} mm, at least {MIN_SUGGEST_HZ} Hz, damping ratio 1. Gains are simulation knobs "
                "(PhysX: a spring + damper per joint), tune them and randomize them for sim-to-real."),
            "plain": plain}


# --- 2. articulation root ------------------------------------------------------------------------------------------


def robot_articulation_root_check(stage: Any, robot_root: Any = None) -> dict[str, Any]:
    """Read-only: is the articulation root (the marker that turns jointed parts into one PhysX robot) in a good place?
    Fine: the robot's top prim, its base link, or the fixed joint to the world (the URDF importer's root_joint, a
    fixed base, as in NVIDIA's UR10e). Flags a root on any other joint, on a child link instead of the base, on a
    prim with no links, two roots in one robot, joints with no root; notes self-collision. Each finding has the
    exact clicks to fix it."""
    from pxr import UsdPhysics

    start = _start(stage, robot_root)
    robot = _Robot(stage, start)
    roots = list(robot.roots)
    if robot_root:  # a root on an ancestor still governs this robot
        prim = start.GetParent()
        while prim and not prim.IsPseudoRoot():
            if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
                roots.insert(0, prim)
            prim = prim.GetParent()
    findings, rows, notes = [], [], []
    fix_clicks = ("Stage panel: select the prim with the root > Property panel > Physics > Articulation Root > click "
                  "the X to remove it. Then select the robot's top prim (or its base link) > + Add > Physics > "
                  "Articulation Root.")
    base_links = [path for path in robot.links if path not in robot.parent_of and path in robot.children]
    for root in roots:
        path = str(root.GetPath())
        attr = root.GetAttribute(SELF_COLLISION_ATTR)
        self_collision = bool(attr.Get()) if attr and attr.HasAuthoredValue() else True
        row = {"root": path, "type": root.GetTypeName() or "typeless",
               "self_collision": self_collision, "self_collision_authored": bool(attr and attr.HasAuthoredValue())}
        if root.IsA(UsdPhysics.Joint):
            joint = UsdPhysics.Joint(root)
            to_world = not _targets(joint.GetBody0Rel()) or not _targets(joint.GetBody1Rel())
            if root.IsA(UsdPhysics.FixedJoint) and to_world:
                # Checked 2026-12-03 on Isaac 6.1's assets: ur10e.usd and Isaac Lab's AutoMate franka_mimic.usd and
                # sockets all carry the root on root_joint (the URDF importer's fixed-base pattern), so it is valid.
                row["verdict"] = "on the fixed joint to the world: the standard fixed-base pattern, fine"
                notes.append(
                    f"{path}: the root sits on the fixed joint that bolts the robot to the world (what the URDF "
                    "importer makes for a static base). PhysX reads it as a fixed-base robot, and NVIDIA's own UR10e "
                    "and Isaac Lab AutoMate Franka files are built this way. In the SO-100 livestream (an older Isaac "
                    "Lab) the guests moved it to the base link; do the same only if Isaac Lab complains about the "
                    f"articulation root: {fix_clicks} Keep the fixed joint so the base stays bolted down in Isaac Sim.")
            else:
                row["verdict"] = "on a joint"
                findings.append(
                    f"{path} is a {row['type']}{' to the world' if to_world else ''} and carries the articulation "
                    "root, but only a fixed joint to the world may (a fixed-base robot); on any other joint PhysX "
                    f"builds the wrong tree. Fix: {fix_clicks}")
        else:
            below = [link for link in robot.links if link == path or link.startswith(path + "/")]
            if not below:
                row["verdict"] = "no links below"
                findings.append(f"{path} has the articulation root but no rigid-body links on or below it: PhysX finds "
                                f"no robot there. Fix: {fix_clicks}")
            elif path in robot.links and path in robot.parent_of:
                row["verdict"] = "on a child link"
                findings.append(f"{path} is a child link (its parent is {robot.parent_of[path]}), not the base. Put the "
                                f"root on the base link or the robot's top prim. Fix: {fix_clicks}")
            elif path in robot.links:
                row["verdict"] = "on the base link: good"
            else:
                row["verdict"] = "on the robot's top prim: good (PhysX finds the base link itself)"
        nested = [str(other.GetPath()) for other in roots
                  if other != root and str(other.GetPath()).startswith(path + "/")]
        if nested:
            findings.append(f"{path} has another articulation root below it ({nested[0]}): one robot chain may have "
                            "only one. Remove the inner one, or join arm + gripper with Tools > Robotics > Robot "
                            "Assembler (it keeps a single root).")
        rows.append(row)
    if not roots and robot.joints:
        findings.append(f"{len(robot.joints)} joint(s) but no articulation root: the parts simulate as loose bodies "
                        "held by joints (slower, can drift apart) and Isaac Lab cannot find the robot. Select the "
                        "robot's top prim > + Add > Physics > Articulation Root (or scene_add_articulation_root).")
    if any(row["self_collision"] for row in rows):
        notes.append("Self-collision is ON (PhysX's default when not authored): the robot's own parts can hit each "
                     "other. Run robot_collision_check: overlapping colliders + self-collision = the robot "
                     "'explodes' on the first frame.")
    plain = (f"{len(findings)} finding(s). First: {findings[0]}" if findings else
             (f"{len(rows)} articulation root(s), all well placed." if rows else "No joints or articulation roots here."))
    return {"ok": True, "read_only": True, "roots": rows, "base_links": base_links[:10], "findings": findings,
            "notes": notes, "plain": plain}


# --- 3. collision shapes + explode check ---------------------------------------------------------------------------


def _colliders(robot: _Robot, link_path: str) -> list[Any]:
    """Collider prims of a link: on it or below it, stopping at another rigid body."""
    from pxr import Usd, UsdPhysics

    out = []
    link = robot.links[link_path]
    it = iter(Usd.PrimRange(link, Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)))
    for prim in it:
        if prim != link and prim.HasAPI(UsdPhysics.RigidBodyAPI):
            it.PruneChildren()
            continue
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            enabled = UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get()
            if enabled is not False:
                out.append(prim)
    return out


def _approx(prim: Any) -> str:
    from pxr import UsdGeom, UsdPhysics

    if not prim.IsA(UsdGeom.Mesh):
        return f"exact {prim.GetTypeName().lower() or 'shape'}"
    if prim.HasAPI(UsdPhysics.MeshCollisionAPI):
        return str(UsdPhysics.MeshCollisionAPI(prim).GetApproximationAttr().Get() or "none")
    return "none"


def _fibonacci_directions(count: int) -> list[tuple[float, float, float]]:
    golden = math.pi * (3.0 - math.sqrt(5.0))
    out = []
    for i in range(count):
        y = 1.0 - 2.0 * (i + 0.5) / count
        radius = math.sqrt(1.0 - y * y)
        out.append((math.cos(golden * i) * radius, y, math.sin(golden * i) * radius))
    return out


# The 26 box/edge/corner directions keep boxes exact; 100 spread directions make round parts fit snugly.
_DIRECTIONS = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1) if (i, j, k) != (0, 0, 0)] \
    + _fibonacci_directions(100)
_SOLIDITY_SAMPLES = 2500


def _mesh_solidity(prim: Any) -> float | None:
    """Mesh volume / volume of its convex wrap (what a convex hull collider fills). ~1 = convex: the hull fits; low =
    concave (a U-shaped jaw, two prongs): the hull bridges the gap. The wrap is a 26-direction bounding polytope
    (126 directions, a little bigger than the true hull), its volume sampled at fixed pseudo-random points: a rough,
    stable number (a closed cylinder scores about 0.95).
    None for open or huge meshes, where the volume means nothing."""
    import random

    from pxr import UsdGeom

    mesh = UsdGeom.Mesh(prim)
    points, counts, indices = (mesh.GetPointsAttr().Get(), mesh.GetFaceVertexCountsAttr().Get(),
                               mesh.GetFaceVertexIndicesAttr().Get())
    if not points or not counts or not indices or len(indices) > 600_000:
        return None
    volume, cursor = 0.0, 0
    for count in counts:
        a = points[indices[cursor]]
        for i in range(1, count - 1):
            b, c = points[indices[cursor + i]], points[indices[cursor + i + 1]]
            volume += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                       + a[2] * (b[0] * c[1] - b[1] * c[0]))
        cursor += count
    volume = abs(volume) / 6.0
    xs, ys, zs = zip(*points)
    lo, hi = (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
    box = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
    if box <= 0 or volume <= 0:
        return None
    rng = random.Random(0)
    samples = [[lo[n] + rng.random() * (hi[n] - lo[n]) for n in range(3)] for _ in range(_SOLIDITY_SAMPLES)]
    try:
        import numpy as np  # Kit (Composer, Isaac) ships numpy: ~50x faster

        dirs = np.array(_DIRECTIONS, dtype=float)
        support = (np.array(points, dtype=float) @ dirs.T).max(axis=0)
        share = float(((np.array(samples) @ dirs.T) <= support).all(axis=1).mean())
    except ImportError:
        step = max(1, len(points) // 800)  # sampled points: the wrap shrinks a little, solidity errs high (safe)
        support = [max(p[0] * d[0] + p[1] * d[1] + p[2] * d[2] for p in points[::step]) for d in _DIRECTIONS]
        inside = sum(1 for s in samples[:1500]
                     if all(s[0] * d[0] + s[1] * d[1] + s[2] * d[2] <= h for d, h in zip(_DIRECTIONS, support)))
        share = inside / 1500
    wrap = box * share
    if wrap <= 0 or volume > wrap * 1.15:  # open or inside-out mesh: its "volume" is not a volume
        return None
    return min(1.0, volume / wrap)


def _sample_world(robot: _Robot, prim: Any) -> list[Any]:
    """Up to MAX_POINTS world points of a collider: mesh points, else the corners of its own box."""
    from pxr import Gf, UsdGeom

    matrix = robot.world(prim)
    if prim.IsA(UsdGeom.Mesh):
        points = UsdGeom.Mesh(prim).GetPointsAttr().Get() or []
        step = max(1, len(points) // MAX_POINTS)
        return [matrix.Transform(Gf.Vec3d(*points[i])) for i in range(0, len(points), step)]
    box = robot.bbox.ComputeUntransformedBound(prim).GetRange()
    if box.IsEmpty():
        return []
    return [matrix.Transform(box.GetCorner(i)) for i in range(8)] + [matrix.Transform(box.GetMidpoint())]


def _inside_fraction(robot: _Robot, points: list[Any], prim: Any) -> float:
    """Share of points inside prim's own (local-space, so oriented) bounding box."""
    box = robot.bbox.ComputeUntransformedBound(prim).GetRange()
    if box.IsEmpty() or not points:
        return 0.0
    inverse = robot.world(prim).GetInverse()
    lo, hi = box.GetMin(), box.GetMax()
    inside = 0
    for point in points:
        p = inverse.Transform(point)
        if lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1] and lo[2] <= p[2] <= hi[2]:
            inside += 1
    return inside / len(points)


def robot_collision_check(stage: Any, robot_root: Any = None) -> dict[str, Any]:
    """Read-only: the robot's collision shapes part by part (convexHull = cheap shrink-wrap, convexDecomposition =
    several hulls, sdf = exact grid, exact shapes), concave parts whose hull leaves big gaps, contact parts such as
    gripper fingers that need convexDecomposition/sdf (fix with scene_make_collider), parts with no collider, and the
    'exploding robot' check: colliders of two parts already overlapping at frame 0 while self-collision is on."""
    from pxr import Gf, UsdPhysics

    robot = _Robot(stage, _start(stage, robot_root))
    findings, rows, concave = [], [], []
    colliders: dict[str, list[Any]] = {}
    for path in list(robot.links)[:MAX_LINKS]:
        shapes = _colliders(robot, path)
        colliders[path] = shapes
        link_name = path.rsplit("/", 1)[-1]
        if not shapes:
            rows.append({"link": path, "colliders": 0, "verdict": "no collider: passes through everything"})
            findings.append(f"{link_name}: no collider, so it passes through objects (fine for hidden links only).")
            continue
        for shape in shapes:
            approx = _approx(shape)
            row = {"link": path, "collider": str(shape.GetPath()), "approximation": approx}
            fill = _mesh_solidity(shape) if approx in ("convexHull", "none", "boundingCube") else None
            row["solidity"] = _r(fill, 2) if fill is not None else None
            contact = bool(CONTACT_NAMES.search(path.rsplit("/", 1)[-1]))
            notes = []
            if approx == "none":
                notes.append("exact triangle mesh on a moving part: PhysX can only use it on static/kinematic bodies "
                             "and falls back to a convex hull")
            coarse = approx in ("boundingCube", "boundingSphere", "none") or (
                approx == "convexHull" and fill is not None and fill < CONTACT_FILL)
            if contact and coarse:
                notes.append(f"contact part with {approx}"
                             + (f" (the mesh fills only {round(fill * 100)}% of its convex wrap)" if fill else "")
                             + ": the hull fills in its dips, so it touches objects early and only roughly. Fine for "
                             "simple cubes (NVIDIA's Franka works like this); if grasps slip or stop short, use "
                             "convexDecomposition or sdf on this part only (scene_make_collider "
                             "approximation='convexDecomposition' or 'sdf')")
            elif contact and approx == "convexHull":
                row["note"] = "contact part, convex hull: fine for boxy parts; try convexDecomposition if grasps slip"
            elif fill is not None and fill < CONCAVE_FILL and approx == "convexHull":
                # Not a finding: convex hulls on arm links are the normal, fast choice (the livestream and NVIDIA's
                # Isaac Lab SO-101 do exactly this). It only matters if objects must touch this link.
                row["note"] = (f"concave (fills {round(fill * 100)}% of its convex wrap): fine for an arm link; "
                               "convexDecomposition only if objects must rest on or touch it")
                concave.append(link_name)
            row["verdict"] = "; ".join(notes) if notes else "fine"
            for note in notes:
                findings.append(f"{link_name}: {note}")
            rows.append(row)
    # Explode check.
    self_on = True
    for root in robot.roots:
        attr = root.GetAttribute(SELF_COLLISION_ATTR)
        if attr and attr.HasAuthoredValue():
            self_on = bool(attr.Get())
    joined: dict[frozenset, bool] = {}
    for joint in robot.joints:
        j = UsdPhysics.Joint(joint)
        b0, b1 = _targets(j.GetBody0Rel()), _targets(j.GetBody1Rel())
        if b0 and b1:
            joined[frozenset((b0[0], b1[0]))] = bool(j.GetCollisionEnabledAttr().Get())
    overlaps = []
    paths = [path for path in colliders if colliders[path]]
    boxes = {path: robot.box(robot.links[path]) for path in paths}
    samples = {str(shape.GetPath()): _sample_world(robot, shape) for path in paths for shape in colliders[path]}
    for i, a in enumerate(paths):
        for b in paths[i + 1:]:
            pair = frozenset((a, b))
            if pair in joined and not joined[pair]:
                continue  # jointed neighbours: PhysX skips them (joint collisionEnabled is false by default)
            if not self_on:
                continue
            if Gf.Range3d.GetIntersection(boxes[a], boxes[b]).IsEmpty():
                continue
            depth = 0.0
            for sa in colliders[a]:
                for sb in colliders[b]:
                    depth = max(depth, _inside_fraction(robot, samples[str(sa.GetPath())], sb),
                                _inside_fraction(robot, samples[str(sb.GetPath())], sa))
            if depth > 0.02:
                overlaps.append({"a": a, "b": b, "points_inside_pct": round(depth * 100, 1),
                                 "jointed_with_collision_on": pair in joined})
    overlaps.sort(key=lambda item: -item["points_inside_pct"])
    for item in overlaps[:10]:
        a, b = item["a"].rsplit("/", 1)[-1], item["b"].rsplit("/", 1)[-1]
        deep = item["points_inside_pct"] >= 10
        findings.append(f"{a} and {b} overlap at the start ({item['points_inside_pct']}% of one part's collider points "
                        f"lie inside the other's box) with self-collision on: "
                        + ("PhysX pushes them apart at huge speed on frame 1, the 'exploding robot'. " if deep else
                           "may jitter or get kicked on frame 1. ")
                        + "Fix: turn self-collision off on the articulation root (Property > Physics > Articulation "
                          "Root > untick Self Collisions Enabled), or shrink/split those colliders.")
    plain = (f"{len(findings)} finding(s). First: {findings[0]}" if findings
             else f"{len(rows)} collider(s) checked: shapes fit and nothing overlaps.")
    return {"ok": True, "read_only": True, "self_collision": self_on, "colliders": rows[:80],
            "overlaps": overlaps[:20], "findings": findings[:30],
            "concave_links": (f"{len(set(concave))} link(s) are concave under a convex hull "
                              f"({', '.join(sorted(set(concave))[:6])}): normal for arm links (the livestream keeps "
                              "convexHull on them too); upgrade one only if objects must touch it.") if concave else None,
            "note": ("Overlap uses each collider's own bounding box, an upper bound of its hull: a hit means 'look "
                     "here', check it in the viewport (eye icon > Show By Type > Physics > Colliders)."),
            "plain": plain}
