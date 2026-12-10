"""Live robot tests from NVIDIA's "Getting Started With Isaac Sim" 6.2 course (Isaac Sim open, simulation PAUSED).

- snap_limits_run (T6, course 04a2 / 04b5): NVIDIA's own Gain Tuner test (isaacsim.robot_setup.gain_tuner,
  SnapToLimitsTest) run step by step: every joint is sent to its lower limit, held, to its upper limit, held, then
  home. pass = both limits reached within the tolerance; blocked = stopped short and stayed still (gravity, own body,
  the floor); fail = still moving or wobbling at the end (gains). Same classes and thresholds as the Gain Tuner
  window, so the verdicts match what the course shows ("ALL JOINTS PASSED" at tolerance 0.06 rad).
- pose_errors_run (T8, course 05 / 07): sets a pose (joint -> degrees, or the drive targets already in the scene),
  lets the robot settle, then lists target vs actual angle for every joint, worst first (the course allows 3 deg).

Both put everything back: drive targets set in the SESSION layer are restored, the articulation is reset, and the
simulation is stopped (bodies return to their start). Nothing is saved. The router tools robot_snap_to_limits and
robot_pose_errors play and pause around them.

Pure helpers (summaries, group matching, plain verdicts) are tested without Kit.
"""

from __future__ import annotations

import fnmatch
import math
from typing import Any

MAX_STEPS = 30000  # 8+ minutes of simulated time at 60 Hz: far beyond the test's own timeouts
POSE_TOLERANCE_DEG = 3.0
AFTER_PLAY = ("Like any Play in Isaac, the file now shows as changed (joint states 0, physics-scene settings, render "
              "settings): Isaac writes these itself, not the test. Don't save them; close with Don't Save.")


# ------------------------------------------------------------------------------------------------------------ pure parts
def match_groups(names: list[str], groups: Any) -> tuple[list[list[str]], list[str]]:
    """groups: None (all joints together) or a list of name-pattern lists, e.g. [["left_*"], ["right_*"],
    ["neck*", "head*"]] (the course gives each leg its own Sequence number). Returns (groups of names, unmatched)."""
    if not groups:
        return [list(names)], []
    out, used = [], set()
    for group in groups:
        patterns = [group] if isinstance(group, str) else list(group)
        picked = [n for n in names if n not in used and any(fnmatch.fnmatchcase(n, p) for p in patterns)]
        used.update(picked)
        if picked:
            out.append(picked)
    return out, [n for n in names if n not in used]


def snap_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: per joint {'joint', 'status', ...}. The Gain Tuner's headline + plain words."""
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("pass", "blocked", "fail", "not driven")}
    if not rows:
        headline = "NO JOINTS TESTED"
    elif counts["fail"]:
        headline = "SOME JOINTS FAILED"
    elif counts["blocked"]:
        headline = "ALL GAINS OK - SOME JOINTS BLOCKED"
    elif counts["not driven"]:
        headline = "ALL DRIVEN JOINTS PASSED"
    else:
        headline = "ALL JOINTS PASSED"
    words = {
        "pass": "reached both limits",
        "blocked": "stopped short and stayed still: a load holds it back (gravity on the leg against the drive's "
                   "spring, its own body, the floor). Not a wobble: the gains move it, a stiffer drive or less load "
                   "gets it all the way",
        "fail": "still moving or wobbling at the end: the drive is too weak, switched off (stiffness 0) or badly damped: check the gains",
        "not driven": "no stiffness and no damping: nothing commands this joint, so it was skipped",
    }
    for row in rows:
        row["meaning"] = words.get(row["status"], "")
    return {"headline": headline, "counts": counts}


def pose_table(targets_deg: dict[str, float], actual_deg: dict[str, float],
               tolerance_deg: float = POSE_TOLERANCE_DEG) -> dict[str, Any]:
    """Target vs actual per joint, worst first, with the course's 3-degree rule."""
    rows = []
    for name, target in targets_deg.items():
        if name not in actual_deg:
            rows.append({"joint": name, "target_deg": round(target, 2), "actual_deg": None, "error_deg": None,
                         "ok": False, "note": "not in the articulation"})
            continue
        error = abs(actual_deg[name] - target)
        rows.append({"joint": name, "target_deg": round(target, 2), "actual_deg": round(actual_deg[name], 2),
                     "error_deg": round(error, 2), "ok": error <= tolerance_deg})
    rows.sort(key=lambda r: float("inf") if r["error_deg"] is None else r["error_deg"], reverse=True)
    bad = [r["joint"] for r in rows if not r["ok"]]
    worst = next((r for r in rows if r["error_deg"] is not None), None)
    return {"rows": rows, "within_tolerance": not bad, "outside": bad, "tolerance_deg": tolerance_deg,
            "largest": worst,
            "plain": (f"Every joint within {tolerance_deg:g} deg; largest {worst['error_deg']} deg at {worst['joint']}."
                      if worst and not bad else
                      f"{len(bad)} joint(s) more than {tolerance_deg:g} deg off: {', '.join(bad[:6])}." if bad else
                      "No joint could be read.")}


# ------------------------------------------------------------------------------------------------------------ Kit parts
def _articulation_root(stage: Any, robot: Any) -> Any:
    from pxr import Usd, UsdPhysics

    start = stage.GetPrimAtPath(str(robot)) if robot else stage.GetPseudoRoot()
    if not start:
        return None
    for prim in Usd.PrimRange(start):
        if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
            return prim
    return None


def _setup(robot: Any) -> dict[str, Any]:
    """Common checks: stage, articulation root, paused simulation. Returns {'error': ...} or the pieces."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return {"error": "omni.usd is not importable (run inside Isaac Sim)"}
    stage = usd.get_context().get_stage()
    root = _articulation_root(stage, robot) if stage else None
    if root is None:
        return {"error": f"No prim with ArticulationRootAPI under {robot or 'the stage'}"}
    state = extras.simulation_status()
    if not state.get("paused") or state.get("playing"):
        return {"error": "The simulation must be PAUSED (sim_play, then sim_pause); the router tool does this.",
                "root": str(root.GetPath())}
    return {"extras": extras, "stage": stage, "root": root}


def _articulation(path: str, extras: Any) -> Any:
    from isaacsim.core.experimental.prims import Articulation

    art = Articulation(path)
    if not art.is_physics_tensor_entity_valid():
        extras.simulation_step(1)  # the physics view appears after the first step
    if not art.is_physics_tensor_entity_valid():
        raise RuntimeError("The articulation has no physics view (is the robot simulated? press Play once)")
    return art


def snap_limits_run(robot: Any = None, tolerance_rad: float = 0.01, hold_s: float = 1.0, groups: Any = None,
                    joints: Any = None, dry_run: bool = True) -> dict[str, Any]:
    """Kit, simulation PAUSED: NVIDIA's Snap to Limits test (Gain Tuner) on the robot's articulation."""
    import numpy as np

    if isinstance(tolerance_rad, bool) or not isinstance(tolerance_rad, (int, float)) or not 0 < tolerance_rad < 1:
        return {"ok": False, "error": "tolerance_rad must be between 0 and 1 rad (course: 0.06)"}
    if isinstance(hold_s, bool) or not isinstance(hold_s, (int, float)) or not 0.1 <= hold_s <= 10:
        return {"ok": False, "error": "hold_s must be 0.1-10 seconds"}
    parts = _setup(robot)
    if "error" in parts:
        return {"ok": False, **parts}
    extras, root = parts["extras"], parts["root"]
    plan = {"articulation_root": str(root.GetPath()), "tolerance_rad": float(tolerance_rad),
            "tolerance_deg": round(math.degrees(tolerance_rad), 2), "hold_s": hold_s, "groups": groups}
    try:
        manager = extras._kit_module("omni.kit.app").get_app().get_extension_manager()
        if not manager.is_extension_enabled("isaacsim.robot_setup.gain_tuner"):
            manager.set_extension_enabled_immediate("isaacsim.robot_setup.gain_tuner", True)
            plan["enabled_extension"] = "isaacsim.robot_setup.gain_tuner"
        from isaacsim.robot_setup.gain_tuner.snap_to_limits import SnapToLimitsTest

        art = _articulation(str(root.GetPath()), extras)
        names = list(art.dof_names)
        kp, kd = (np.asarray(g.numpy())[0] for g in art.get_dof_gains())
    except Exception as exc:  # noqa: BLE001
        extras.simulation_stop()
        return {"ok": False, "plan": plan, "error": f"{type(exc).__name__}: {exc}"}
    wanted = names if not joints else [n for n in names if any(fnmatch.fnmatchcase(n, p) for p in
                                                               ([joints] if isinstance(joints, str) else joints))]
    modes = {i: (0 if kp[i] else 1 if kd[i] else 2) for i in range(len(names))}
    driven = [n for n in wanted if modes[names.index(n)] == 0]
    grouped, unmatched = match_groups(driven, groups)
    plan |= {"joints": len(wanted), "position_driven": len(driven), "sequences": grouped,
             "not_in_any_group": unmatched}
    if dry_run is not False:
        extras.simulation_stop()
        return {"ok": True, "dry_run": True, "plan": plan,
                "note": "Preview only (the simulation was stopped again). dry_run=False runs the test: about "
                        "3-25 s of simulated time per sequence."}
    indices = [names.index(n) for n in driven]
    test = SnapToLimitsTest()
    params = {"tolerance": float(tolerance_rad), "hold_duration": float(hold_s),
              "sequence": [{"joint_indices": np.array([names.index(n) for n in g], dtype=np.int32)} for g in grouped]}
    rate = extras._tcps(extras._timeline()) or 60.0
    steps, result, notes = 0, None, []
    try:
        test.setup(art, indices, modes, params)
        test._step = 1.0 / rate
        gen = test.run()
        next(gen)
        while steps < MAX_STEPS:
            stepped = extras.simulation_step(1)
            if not stepped.get("ok", True):
                notes.append(str(stepped.get("message") or stepped)[:200])
                break
            steps += 1
            test._step = 1.0 / rate
            try:
                next(gen)
            except StopIteration as done:
                result = done.value
                break
        else:
            notes.append(f"Stopped after {MAX_STEPS} steps.")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"{type(exc).__name__}: {exc}")
    finally:
        extras.simulation_stop()
    if result is None or not getattr(result, "joint_metrics", None):
        return {"ok": False, "plan": plan, "steps": steps, "error": "The test did not finish.", "notes": notes}
    rows = []
    for index, metric in result.joint_metrics.items():
        name = names[int(index)]
        row = {"joint": name, "status": metric["status"],
               "lower_deg": round(math.degrees(metric["lower_limit"]), 2),
               "upper_deg": round(math.degrees(metric["upper_limit"]), 2)}
        for side in ("lower", "upper"):
            err = metric[f"{side}_position_error"]
            row[f"{side}_error_deg"] = round(math.degrees(err), 2) if math.isfinite(err) else None
            row[f"{side}_reached"] = bool(metric[f"{side}_reached"])
            row[f"{side}_blocked"] = bool(metric[f"{side}_blocked"])
        rows.append(row)
    rows += [{"joint": n, "status": "not driven"} for n in wanted if n not in driven]
    order = {"fail": 0, "blocked": 1, "not driven": 2, "pass": 3}
    rows.sort(key=lambda r: (order.get(r["status"], 9), r["joint"]))
    summary = snap_summary(rows)
    return {"ok": True, "dry_run": False, "plan": plan, **summary, "rows": rows, "steps": steps,
            "simulated_s": round(steps / rate, 1), "notes": notes,
            "put_back": "Articulation reset, simulation stopped. Nothing saved.", "after_play": AFTER_PLAY,
            "plain": f"{summary['headline']} ({summary['counts']['pass']} pass, {summary['counts']['blocked']} "
                     f"blocked, {summary['counts']['fail']} fail) at tolerance {tolerance_rad:g} rad "
                     f"({math.degrees(tolerance_rad):.1f} deg), {round(steps / rate, 1)} s simulated."}


def pose_errors_run(robot: Any = None, pose: Any = None, settle_s: float = 2.0,
                    tolerance_deg: float = POSE_TOLERANCE_DEG, dry_run: bool = True) -> dict[str, Any]:
    """Kit, simulation PAUSED: set pose (joint -> degrees; None = the drive targets already in the scene) in the
    session layer, simulate settle_s, list target vs actual per joint, worst first; put everything back."""
    import numpy as np
    from pxr import Usd, UsdPhysics

    if isinstance(settle_s, bool) or not isinstance(settle_s, (int, float)) or not 0.2 <= settle_s <= 30:
        return {"ok": False, "error": "settle_s must be 0.2-30 seconds"}
    if pose is not None and (not isinstance(pose, dict) or not all(isinstance(v, (int, float)) for v in pose.values())):
        return {"ok": False, "error": "pose must be {joint name: degrees}"}
    parts = _setup(robot)
    if "error" in parts:
        return {"ok": False, **parts}
    extras, stage, root = parts["extras"], parts["stage"], parts["root"]
    scope = stage.GetPrimAtPath(str(robot)) if robot else stage.GetPseudoRoot()
    joints = {p.GetName(): p for p in Usd.PrimRange(scope) if p.IsA(UsdPhysics.RevoluteJoint)
              and p.HasAPI(UsdPhysics.DriveAPI, "angular")}
    unknown = sorted(set(pose or {}) - set(joints))
    targets = {n: float(pose[n]) for n in pose if n in joints} if pose else \
        {n: float(UsdPhysics.DriveAPI(p, "angular").GetTargetPositionAttr().Get() or 0.0) for n, p in joints.items()}
    rate = extras._tcps(extras._timeline()) or 60.0
    plan = {"articulation_root": str(root.GetPath()), "joints": len(targets), "settle_s": settle_s,
            "steps": int(round(settle_s * rate)), "pose": "given" if pose else "drive targets in the scene",
            "unknown_joints": unknown}
    if dry_run is not False:
        extras.simulation_stop()
        return {"ok": True, "dry_run": True, "plan": plan, "targets_deg": targets}
    session = stage.GetSessionLayer()
    saved: list[tuple[Any, bool, Any]] = []
    notes: list[str] = []
    try:
        if pose:
            with Usd.EditContext(stage, session):
                for name, deg in targets.items():
                    attr = UsdPhysics.DriveAPI(joints[name], "angular").GetTargetPositionAttr()
                    spec = session.GetAttributeAtPath(attr.GetPath())
                    saved.append((attr.GetPath(), spec is not None,
                                  spec.default if spec is not None and spec.HasDefaultValue() else None))
                    attr.Set(float(deg))
        art = _articulation(str(root.GetPath()), extras)
        names = list(art.dof_names)
        if pose:  # the tensor view may already hold the old targets: send the new ones too (radians)
            idx = [names.index(n) for n in targets if n in names]
            art.set_dof_position_targets(np.radians([targets[names[i]] for i in idx]), dof_indices=idx)
        for _ in range(plan["steps"]):
            stepped = extras.simulation_step(1)
            if not stepped.get("ok", True):
                notes.append(str(stepped.get("message") or stepped)[:200])
                break
        actual = {n: float(v) for n, v in zip(names, np.degrees(np.asarray(art.get_dof_positions().numpy())[0]))}
        velocity = {n: float(v) for n, v in zip(names, np.degrees(np.asarray(art.get_dof_velocities().numpy())[0]))}
    except Exception as exc:  # noqa: BLE001
        extras.simulation_stop()
        return {"ok": False, "plan": plan, "error": f"{type(exc).__name__}: {exc}", "notes": notes}
    finally:
        for path, had, old in saved:
            spec = session.GetAttributeAtPath(path)
            if spec is None:
                continue
            if had and old is not None:
                spec.default = old
            elif had:
                spec.ClearDefaultValue()
            else:
                session.GetPrimAtPath(path.GetPrimPath()).RemoveProperty(spec)
        extras.simulation_stop()
    table = pose_table(targets, actual, float(tolerance_deg))
    moving = [n for n in targets if abs(velocity.get(n, 0.0)) > 5.0]
    if moving:
        notes.append(f"Still moving after {settle_s:g} s (> 5 deg/s): {', '.join(moving[:6])}. Try a longer settle_s.")
    return {"ok": True, "dry_run": False, "plan": plan, **table, "notes": notes,
            "put_back": "Pose targets restored, simulation stopped. Nothing saved.", "after_play": AFTER_PLAY}
