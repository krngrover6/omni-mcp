"""NVIDIA "Getting Started With Isaac Sim" (6.2) course, step 3: SimReady validation and packaging, the remote Python
server check, camera maths and sensor mounts.

- simready_validate: the engine of Isaac's Window > SimReady Asset Validation, run on a SAVED file outside Kit with
  Isaac's own Python (simready_runner.py). Course numbers: ball.usda Props = Pass 33 / Fail 4; the duck with the Robot
  Assets profile = 48 rules. Every failed rule gets the course's group (fix now / packaging / accept) and plain words.
- simready_package: the course's own 04b6_package_duck.py (Asset Transformer "Isaac Sim Structure" + thumbnail) as a
  background job through course_run; then simready_validate on the package (the 41/7 -> 48/0 ladder).
- isaac_remote_check: is NVIDIA's remote Python server (isaacsim.code_editor.python_server, port 8226, the 04b agent
  route) answering? Runs NVIDIA's own skills/isaac-sim-remote health_check.py through isaacsim_send.py.
- camera_math: the course's lens and ray maths (focal from HFOV, apertures, VFOV, fx in pixels, nearest floor point,
  ball width in pixels, ground range from a box row).
- sensor_mount_check: every camera / IMU under a robot: which link it rides on, which joints move it, where it looks
  and what an IMU at rest should read (gravity in its own axes).
"""

from __future__ import annotations

import json
import math
import os
import socket
import subprocess
from pathlib import Path
from typing import Any

from .isaac_course import course_run, isaac_python, isaac_root, isaac_usd_env, microduck_root

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    Gf = Usd = UsdGeom = UsdPhysics = None

PROFILES = {"props": "Prop-Robotics-Isaac", "prop": "Prop-Robotics-Isaac", "robot": "Robot-Body-Isaac",
            "robot assets": "Robot-Body-Isaac", "robots": "Robot-Body-Isaac"}

# code -> (group, plain meaning). Groups as the course sorts them (04b5 for robots, 01b for props).
RULES = {
    "RC.001": ("packaging", "The asset folder should hold only the asset's own files (a work folder with other files fails)."),
    "RC.003": ("packaging", "The root file must be named after its folder (microduck/microduck.usda)."),
    "RC.004": ("packaging", "No thumbnail at .thumbs/256x256/<root file>.png."),
    "RC.005": ("packaging", "Physics should live in its own physics layer, not in the root file."),
    "RC.006": ("packaging", "Physics settings (e.g. a contact-report setting the MJCF importer adds) belong in the physics layer."),
    "ISA.001": ("packaging", "No payloads/ folder and _base.usd payload: the folder layout of a packaged Isaac asset."),
    "RC.008": ("fix now", "The robot type is 'Default': set it (the duck is a Humanoid)."),
    "RC.009": ("fix now", "The robot's root joint is missing or not set up as the schema expects."),
    "DJ.010": ("fix now", "The robot's links and joints lists are not prepended on the robot prim."),
    "VG.MESH.001": ("accept", "No mesh in the stage: an exact USD Sphere is a better collider than a mesh."),
    "RB.MB.001": ("accept", "Needs 2+ rigid bodies: a check for multi-part assets, not a one-piece prop."),
    "GSP.001": ("accept", "No grasp vector (where a gripper holds it): only needed for graspable assets."),
}


def _profile_id(profile: str) -> str:
    return PROFILES.get(str(profile).strip().lower(), str(profile).strip())


def _resolve_file(file: Any) -> Path:
    from .file_stage import resolve_scene_file  # noqa: PLC0415

    return Path(resolve_scene_file(str(file)))


def simready_validate(file: str, profile: str = "robot", version: Any = None, failures_only: bool = True,
                      isaac: Any = None, timeout_s: float = 600.0) -> dict[str, Any]:
    """Validate a SAVED USD file with a SimReady profile, like Window > SimReady Asset Validation in Isaac Sim 6.2.
    profile: "robot" (= Robot Assets, Robot-Body-Isaac), "props" (= Props, Prop-Robotics-Isaac) or any profile id.
    version: None = the window's default (newest). Read-only. Each failed rule comes with the course's group:
    'fix now' (real problem), 'packaging' (how a finished asset is packaged: expected for a work file) or 'accept'
    (does not apply to this kind of asset)."""
    try:
        path = _resolve_file(file)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    root = isaac_root(isaac)
    if root is None or not (root / "exts" / "isaacsim.asset.validation").is_dir():
        return {"ok": False, "error": "No Isaac Sim 6.2+ with isaacsim.asset.validation found next to the workspace."}
    runner = Path(__file__).with_name("simready_runner.py").resolve()
    args = [str(isaac_python(root)), str(runner), root.as_posix(), path.as_posix(), _profile_id(profile)]
    if version:
        args.append(str(version))
    env = isaac_usd_env(root, os.environ)  # Isaac's own Python + Isaac's own USD
    try:
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=float(timeout_s), env=env, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Validation took longer than {timeout_s} s."}
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("SIMREADY_JSON ")), None)
    if line is None:
        return {"ok": False, "error": "The validator printed no result.", "output_tail": (done.stdout + done.stderr)[-1500:]}
    data = json.loads(line.split(" ", 1)[1])
    if not data.get("ok"):
        return data | {"file": str(path)}
    counts: dict[str, int] = {}
    for row in data["rows"]:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        group, meaning = RULES.get(row["code"], ("fix now" if row["status"] != "Pass" else "", ""))
        row["group"], row["meaning"] = group, meaning or row.get("guidance", "")[:200]
    failed = [r for r in data["rows"] if r["status"] in ("Fail", "Error", "Warning")]
    groups: dict[str, list[str]] = {}
    for row in failed:
        groups.setdefault(row["group"], []).append(row["code"])
    shown = failed if failures_only else data["rows"]
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    real = groups.get("fix now", [])
    return {
        "ok": True, "read_only": True, "file": str(path), "profile": data["profile"], "version": data["version"],
        "versions": data["versions"], "rules": len(data["rows"]), "summary": counts, "groups": groups,
        "rows": [{k: r[k] for k in ("code", "name", "status", "group", "meaning", "feature", "findings", "doc")}
                 for r in shown],
        "features": data["features"], "seconds": data["seconds"],
        "note": "Validated the SAVED file (like the window's 'Use Path'). Unsaved edits in an open stage are not "
                "included. Use Path also avoids the viewport cameras that break the single-root-prim rule.",
        "plain": f"{data['profile']} {data['version']}: {summary} of {len(data['rows'])} rules. "
                 + (f"Fix now: {', '.join(real)}. " if real else "Nothing in the 'fix now' group. ")
                 + (f"Packaging (expected for a work file): {', '.join(groups['packaging'])}. " if groups.get("packaging") else "")
                 + (f"Accept for this asset: {', '.join(groups['accept'])}." if groups.get("accept") else ""),
    }


def simready_package(source: str, package_dir: str, dry_run: bool = True, isaac: Any = None) -> dict[str, Any]:
    """Package a validated robot as a SimReady asset with the course's own 04b6_package_duck.py (Asset Transformer
    'Isaac Sim Structure' preset, Physics=physx default variant, 256x256 thumbnail). The source file is not changed.
    dry_run=True shows the command; dry_run=False starts it in the background (course_run). When course_run_status
    says it finished, run simready_validate(<package_dir>/<name>.usda, 'robot'): the course goes 41/7 -> 48/0."""
    script = microduck_root(None) / "robot-import" / "scripts" / "04b6_package_duck.py"
    src, out = Path(str(source)).expanduser(), Path(str(package_dir)).expanduser()
    warnings = []
    if not src.is_file():
        warnings.append(f"Source not found: {src}")
    if out.exists() and any(out.iterdir()):
        warnings.append(f"{out} already has files: RC.001 (clean folder) fails if old files stay. Use an empty folder.")
    if not script.is_file():
        return {"ok": False, "written": False, "warnings": warnings,
                "error": f"Course script not found: {script} (course_setup_check)"}
    command = f'./python.sh "{script.as_posix()}" "{src.as_posix()}" "{out.as_posix()}"'
    result = course_run(command, dry_run=dry_run or bool(warnings), isaac=isaac)
    result["warnings"] = warnings
    root_file = out / f"{out.name}.usda"
    result["then"] = f"simready_validate(file='{root_file.as_posix()}', profile='robot')"
    return result


def isaac_remote_check(port: int = 8226, run_health: bool = True, isaac: Any = None) -> dict[str, Any]:
    """Read-only. Is NVIDIA's remote Python server (isaacsim.code_editor.python_server, the course's 04b agent route)
    listening on 127.0.0.1:<port>? If so, runs NVIDIA's skills/isaac-sim-remote/scripts/health_check.py through
    isaacsim_send.py (it only reads: version, stage, timeline). The server has NO authentication: keep it on
    127.0.0.1. It is a different door from our bridge (9911); both can run together."""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=2):
            listening = True
    except OSError:
        listening = False
    result: dict[str, Any] = {"ok": True, "port": int(port), "listening": listening,
                              "security": "No authentication: anyone on this PC can run Python in Isaac through it. "
                                          "Bind it to 127.0.0.1 only and turn it off when the agent lesson is done."}
    if not listening:
        result["plain"] = (f"Cannot connect to 127.0.0.1:{port}: Isaac Sim is closed or the extension "
                           "isaacsim.code_editor.python_server is off.")
        result["next_step"] = ("Start Isaac 6.2, then Window > Extensions, search 'python_server', enable "
                               "isaacsim.code_editor.python_server (or extension_toggle on it), and check again.")
        return result
    root = isaac_root(isaac)
    scripts = root / "skills" / "isaac-sim-remote" / "scripts" if root else None
    if not run_health or scripts is None or not (scripts / "isaacsim_send.py").is_file():
        result["plain"] = f"Something answers on 127.0.0.1:{port}." + ("" if run_health else " Health check skipped.")
        return result
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    import sys  # noqa: PLC0415

    try:
        done = subprocess.run([sys.executable, "-I", str(scripts / "isaacsim_send.py"), "--port", str(port), "--file",
                               str(scripts / "health_check.py")], capture_output=True, text=True, timeout=60,
                              encoding="utf-8", errors="replace", env=env, stdin=subprocess.DEVNULL)
        text = (done.stdout + done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        text = f"health check did not finish: {exc}"
    result["health_output"] = text[-2000:]
    result["healthy"] = "Health: OK" in text
    result["plain"] = "Health: OK, the agent route works." if result["healthy"] else "The server answered, but the health check did not say OK: read health_output."
    return result


def camera_math(hfov_deg: Any = None, focal_mm: Any = None, h_aperture_mm: float = 20.955, width_px: Any = None,
                height_px: Any = None, cam_height_m: Any = None, pitch_down_deg: float = 0.0,
                object_size_m: Any = None, distance_m: Any = None, box_row_px: Any = None,
                target_height_m: float = 0.0) -> dict[str, Any]:
    """The course's camera maths in one call (modules 2-5). Give what you know:
    - hfov_deg + h_aperture_mm -> focal_mm (62 deg, 20.955 -> 17.437); or focal_mm -> hfov_deg (62.0014)
    - width_px/height_px -> vertical aperture (1920x1080 -> 11.787), vfov (37.3), fx in pixels (640 px wide -> 532.6)
    - cam_height_m (+ pitch_down_deg) -> bottom edge angle + nearest floor point (0.256 m -> 0.76 m; 20 deg -> 0.32 m)
    - object_size_m + distance_m -> width in pixels (0.12 m at 1 m in 1280 px -> 128 px)
    - box_row_px + cam_height_m + pitch_down_deg (+ target_height_m) -> ground range (row 223.5 in 640x360, 4.12 deg,
      0.248 m, ball centre 0.0485 m -> 1.290 m), and how much 1 deg of pitch error moves it.
    Pure maths, no scene needed (sensor_mount_check reads a real camera's field of view)."""
    steps, out = [], {}
    h_ap = float(h_aperture_mm)
    if focal_mm is None and hfov_deg is not None:
        focal_mm = (h_ap / 2) / math.tan(math.radians(float(hfov_deg)) / 2)
        steps.append(f"focal = ({h_ap} / 2) / tan({hfov_deg} / 2) = {focal_mm:.3f} mm")
    if focal_mm is None:
        return {"ok": False, "error": "Give hfov_deg or focal_mm."}
    focal_mm = float(focal_mm)
    hfov = math.degrees(2 * math.atan(h_ap / 2 / focal_mm))
    steps.append(f"HFOV = 2 x atan({h_ap} / 2 / {focal_mm:.3f}) = {hfov:.4f} deg")
    out |= {"focal_mm": round(focal_mm, 3), "h_aperture_mm": h_ap, "hfov_deg": round(hfov, 4)}
    v_ap = None
    if width_px and height_px:
        v_ap = h_ap * float(height_px) / float(width_px)
        steps.append(f"vertical aperture = {h_ap} x {height_px} / {width_px} = {v_ap:.3f} mm")
    if v_ap:
        vfov = math.degrees(2 * math.atan(float(v_ap) / 2 / focal_mm))
        steps.append(f"VFOV = 2 x atan({float(v_ap):.3f} / 2 / {focal_mm:.3f}) = {vfov:.2f} deg")
        out |= {"v_aperture_mm": round(float(v_ap), 3), "vfov_deg": round(vfov, 3)}
    fx = None
    if width_px:
        fx = (float(width_px) / 2) / math.tan(math.radians(hfov) / 2)
        steps.append(f"fx = ({width_px} / 2) / tan({hfov:.2f} / 2) = {fx:.1f} px")
        out["fx_px"] = round(fx, 1)
    if cam_height_m is not None and "vfov_deg" in out:
        bottom = out["vfov_deg"] / 2 + float(pitch_down_deg)
        if bottom <= 0:
            out["nearest_floor_m"] = None
            steps.append("The bottom edge looks level or up: the floor is never in view.")
        else:
            floor = float(cam_height_m) / math.tan(math.radians(bottom))
            steps.append(f"bottom edge = {out['vfov_deg'] / 2:.1f} + {float(pitch_down_deg):g} = {bottom:.1f} deg below "
                         f"level; floor point = {cam_height_m} / tan {bottom:.1f} = {floor:.2f} m ahead")
            out |= {"bottom_edge_deg": round(bottom, 2), "nearest_floor_m": round(floor, 2)}
    if object_size_m is not None and distance_m is not None:
        if fx is None:
            return {"ok": False, "error": "object width in pixels needs width_px"}
        px = fx * float(object_size_m) / float(distance_m)
        steps.append(f"width = {fx:.0f} x {object_size_m} / {distance_m} = {px:.0f} px")
        out["object_width_px"] = round(px, 1)
    if box_row_px is not None:
        if fx is None or not height_px or cam_height_m is None:
            return {"ok": False, "error": "ground range needs width_px, height_px and cam_height_m"}
        below = float(box_row_px) - float(height_px) / 2
        ray = math.degrees(math.atan(below / fx))
        total = ray + float(pitch_down_deg)
        drop = float(cam_height_m) - float(target_height_m)
        steps.append(f"ray = atan({below:g} / {fx:.1f}) = {ray:.2f} deg; + pitch {float(pitch_down_deg):g} = {total:.2f} deg")
        if total <= 0:
            out["ground_range_m"] = None
            steps.append("The ray points level or up: it never meets the floor.")
        else:
            rng = drop / math.tan(math.radians(total))
            plus = drop / math.tan(math.radians(total + 1))
            steps.append(f"range = ({cam_height_m} - {target_height_m}) / tan {total:.2f} = {rng:.3f} m")
            out |= {"ray_deg": round(ray, 2), "ground_range_m": round(rng, 3),
                    "range_if_pitch_1deg_more_m": round(plus, 3),
                    "pitch_sensitivity": f"1 deg more pitch than assumed -> {rng - plus:.3f} m shorter ({(rng - plus) / rng:.0%})"}
    return {"ok": True, **out, "steps": steps}


def _rigid_ancestor(prim: Any) -> Any:
    while prim and prim.GetPath() != prim.GetPath().absoluteRootPath:
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            return prim
        prim = prim.GetParent()
    return None


def _axis_name(vec: Any) -> str:
    names = ["+X", "+Y", "+Z", "-X", "-Y", "-Z"]
    axes = [Gf.Vec3d(1, 0, 0), Gf.Vec3d(0, 1, 0), Gf.Vec3d(0, 0, 1), Gf.Vec3d(-1, 0, 0), Gf.Vec3d(0, -1, 0), Gf.Vec3d(0, 0, -1)]
    best = max(range(6), key=lambda i: Gf.Dot(vec, axes[i]))
    return names[best] if Gf.Dot(vec, axes[best]) > 0.9 else "tilted " + names[best]


def sensor_mount_check(stage: Any, robot: Any = None, gravity: float = 9.81) -> dict[str, Any]:
    """Read-only. Every Camera and IMU (IsaacImuSensor) under the robot: the link (rigid body) it rides on, the
    joints between that link and the base (they move the sensor), where a camera looks in the world (USD cameras look
    down their -Z) and what an IMU at rest should read: gravity's reaction, +9.81 along the world's up, written in the
    IMU's own axes (course 06: trunk z 9.81, head x 9.81 because the head IMU is mounted sideways). Pose = the stage's
    current (default) pose."""
    root = stage.GetPrimAtPath(str(robot)) if robot else stage.GetDefaultPrim() or stage.GetPseudoRoot()
    if not root:
        return {"ok": False, "error": f"No prim {robot}"}
    up_axis = UsdGeom.GetStageUpAxis(stage)
    world_up = Gf.Vec3d(0, 0, 1) if up_axis == "Z" else Gf.Vec3d(0, 1, 0)
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    parents: dict[str, tuple[str, str]] = {}  # child body -> (parent body, joint)
    for prim in Usd.PrimRange(stage.GetPseudoRoot()):
        if prim.IsA(UsdPhysics.Joint) and not prim.IsA(UsdPhysics.FixedJoint):
            joint = UsdPhysics.Joint(prim)
            b0, b1 = joint.GetBody0Rel().GetTargets(), joint.GetBody1Rel().GetTargets()
            if b0 and b1:
                parents[str(b1[0])] = (str(b0[0]), prim.GetName())
    rows, findings = [], []
    for prim in Usd.PrimRange(root):
        kind = "camera" if prim.IsA(UsdGeom.Camera) else "imu" if prim.GetTypeName() == "IsaacImuSensor" else None
        if kind is None:
            continue
        link = _rigid_ancestor(prim)
        chain, body = [], str(link.GetPath()) if link else None
        while body in parents and len(chain) < 64:
            body, joint = parents[body]
            chain.append(joint)
        world = cache.GetLocalToWorldTransform(prim)
        rot = world.ExtractRotationMatrix()
        x_axis, y_axis, z_axis = (Gf.Vec3d(rot.GetRow(i)).GetNormalized() for i in range(3))
        row = {"sensor": str(prim.GetPath()), "kind": kind, "link": str(link.GetPath()) if link else None,
               "moved_by_joints": list(reversed(chain)), "position_m": [round(v, 4) for v in world.ExtractTranslation()]}
        if link is None:
            findings.append(f"{prim.GetPath()} is not under any rigid body: it will stay put while the robot moves.")
        if kind == "camera":
            look, up = -z_axis, y_axis
            row |= {"looks_along_world": _axis_name(look), "image_up_world": _axis_name(up),
                    "look_vector": [round(v, 3) for v in look]}
            hfov = None
            cam = UsdGeom.Camera(prim)
            if cam.GetFocalLengthAttr().Get():
                hfov = math.degrees(2 * math.atan(cam.GetHorizontalApertureAttr().Get() / 2 / cam.GetFocalLengthAttr().Get()))
            row["hfov_deg"] = round(hfov, 2) if hfov else None
            if Gf.Dot(up, world_up) < 0:
                findings.append(f"{prim.GetPath()}: the image is upside down (its +Y points down).")
        else:
            reading = [round(gravity * Gf.Dot(axis, world_up), 2) for axis in (x_axis, y_axis, z_axis)]
            row |= {"expected_at_rest_m_s2": {"x": reading[0], "y": reading[1], "z": reading[2]},
                    "up_is_imu_axis": _axis_name(Gf.Vec3d(Gf.Dot(x_axis, world_up), Gf.Dot(y_axis, world_up),
                                                          Gf.Dot(z_axis, world_up)))}
        rows.append(row)
    if not rows:
        findings.append("No Camera or IsaacImuSensor prims under the robot (course 06: run 06_add_sensors.py).")
    return {"ok": True, "read_only": True, "robot": str(root.GetPath()), "up_axis": up_axis, "sensors": rows,
            "findings": findings or ["Every sensor rides on a link."],
            "note": "Expected IMU values are for the robot standing still in this pose; read the real ones with the "
                    "course's 06_read_imus.py while Play runs."}
