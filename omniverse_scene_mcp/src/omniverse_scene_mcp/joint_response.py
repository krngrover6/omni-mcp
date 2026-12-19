"""joint_step_response: MOVE one robot joint by a step and measure how it really responds (Isaac Sim, live).

Why (SO-100 sim-to-real livestream, 2026-12-03): robot_gains_check judges stiffness/damping by the numbers only. The
video tuned gains by watching the arm: does it overshoot, wobble, crawl, or never arrive? This measures exactly that,
like a control engineer's step test: rise time (10% -> 90% of the step), overshoot, settling time (stays within 2%
of the target), steady-state error, number of wobbles, and turns them into advice ("damping x2", "stiffness x4",
"blocked by a limit or gravity").

analyse_step() is pure maths (tested without Kit). joint_step_measure() is the Kit feature: the simulation must be
PAUSED; it sets the drive's targetPosition in the SESSION layer (never saved), steps PhysX frame by frame, reads the
joint's real position from the two bodies' poses, then puts the target back and stops the simulation (bodies return
to where they were). The router tool joint_step_response does play/pause/stop around it.
"""

from __future__ import annotations

import math
from typing import Any

MAX_FRAMES = 600


def analyse_step(samples: list[tuple[float, float]], step: float, unit: str = "deg") -> dict[str, Any]:
    """samples: [(seconds, joint position RELATIVE to the start)], step = commanded change. Pure maths."""
    if len(samples) < 5 or not step:
        return {"ok": False, "error": "need at least 5 samples and a non-zero step"}
    sign = 1.0 if step > 0 else -1.0
    norm = [(t, v * sign / abs(step)) for t, v in samples]  # 0 = start, 1 = target
    final = norm[-1][1]
    peak = max(v for _, v in norm)
    t10 = next((t for t, v in norm if v >= 0.1), None)
    t90 = next((t for t, v in norm if v >= 0.9), None)
    rise = (t90 - t10) if t10 is not None and t90 is not None else None
    overshoot = max(0.0, (peak - 1.0) * 100.0)
    band = 0.02
    outside = [t for t, v in norm if abs(v - 1.0) > band]
    settled = norm[-1][0] if not outside else None
    if outside and outside[-1] < norm[-1][0]:
        settled = next(t for t, _ in norm if t > outside[-1])
    # A wobble = a swing past the target and back, counted only when it leaves the 2% band (numerical jitter
    # around the target is not a wobble).
    swings, previous = 0, None
    for t, v in norm:
        if t90 is None or t < t90:
            continue
        side = 1 if v > 1.0 + band else -1 if v < 1.0 - band else 0
        if side and previous is not None and side != previous:
            swings += 1
        if side:
            previous = side
    wobbles = (swings + 1) // 2 if overshoot > band * 100 else 0
    error_pct = round((1.0 - final) * 100.0, 1)
    advice = []
    if final < 0.5:
        verdict = "Barely moves"
        advice.append("The joint hardly moved: stiffness is far too low for the load, or a joint limit / collision / "
                      "the arm's weight blocks it. Check limits and colliders (robot_collision_check), then try "
                      "stiffness x10 (robot_drive_gains scale=10). The unit trap: gains imported 100-1000x too small.")
    elif t90 is None:
        verdict = "Never arrives"
        advice.append(f"Stops {error_pct}% short of the target: too weak against gravity or friction. "
                      "Stiffness x4; if it is a heavy link, also check the mass.")
    elif overshoot > 25 or wobbles >= 3:
        verdict = "Wobbly (under-damped)"
        advice.append(f"Overshoots {overshoot:.0f}% and wobbles {wobbles}x: damping x2-x4 (keep stiffness). "
                      "A real servo barely overshoots.")
    elif overshoot > 8:
        verdict = "Slight overshoot"
        advice.append(f"Overshoot {overshoot:.0f}%: damping x1.5 makes it land cleanly.")
    elif rise is not None and rise > 0.6:
        verdict = "Slow (over-damped or weak)"
        advice.append(f"Takes {rise:.2f} s to rise: stiffness x2-x4, or damping x0.5 if it is very sluggish.")
    else:
        verdict = "Good"
        advice.append("Clean step: fast, little overshoot. Keep these gains.")
    if settled is None and verdict == "Good":
        verdict = "Not settled yet"
        advice = ["Still moving at the end of the test: run longer (frames=) to judge it."]
    if abs(error_pct) > 5 and t90 is not None:
        advice.append(f"Steady error {error_pct}%: gravity pulls it off target; more stiffness reduces it.")
    return {"ok": True, "verdict": verdict, "advice": advice,
            "rise_time_s": round(rise, 3) if rise is not None else None,
            "overshoot_pct": round(overshoot, 1), "settling_time_s": round(settled, 3) if settled is not None else None,
            "steady_error_pct": error_pct, "wobbles": wobbles,
            "final_position": round(final * abs(step) * sign, 3), "step": step, "unit": unit,
            "terms": "rise = 10%->90% of the step; overshoot = how far past the target; settling = stays within 2%."}


def _rotation_about(delta: Any, axis: Any) -> float:
    from pxr import Gf

    rotation = delta.ExtractRotation()
    angle = rotation.GetAngle()
    if abs(angle) < 1e-9:
        return 0.0
    direction = rotation.GetAxis()
    return angle * (1.0 if Gf.Dot(direction, axis) >= 0 else -1.0)


def joint_step_measure(joint: str, step: float = 30.0, frames: int = 180, dry_run: bool = True) -> dict[str, Any]:
    """Kit, simulation PAUSED: step the joint's drive target by `step` (degrees for revolute, stage units for
    prismatic), simulate `frames`, measure the response (analyse_step), put the target back, stop the simulation."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

    if isinstance(frames, bool) or not isinstance(frames, int) or not 20 <= frames <= MAX_FRAMES:
        return {"ok": False, "error": f"frames must be 20-{MAX_FRAMES}"}
    if isinstance(step, bool) or not isinstance(step, (int, float)) or not step:
        return {"ok": False, "error": "step must be a non-zero number (degrees for a hinge)"}
    stage = usd.get_context().get_stage()
    prim = stage.GetPrimAtPath(joint) if stage and isinstance(joint, str) and joint.startswith("/") else None
    if not prim and stage and isinstance(joint, str) and joint and "/" not in joint:
        # a bare name as robot_joint_table lists it ('panda_joint1'; seen 2026-12-19: refused as 'No joint at')
        hits = [p for p in stage.Traverse() if p.GetName() == joint and p.IsA(UsdPhysics.Joint)]
        if len(hits) > 1:
            return {"ok": False, "error": f"{len(hits)} joints are named {joint!r}: give the full path",
                    "candidates": [str(p.GetPath()) for p in hits[:10]]}
        prim = hits[0] if hits else None
        joint = str(prim.GetPath()) if prim else joint
    if not prim:
        return {"ok": False, "error": f"No joint at {joint!r} (give its path or its name from robot_joint_table)"}
    revolute = prim.IsA(UsdPhysics.RevoluteJoint)
    if not revolute and not prim.IsA(UsdPhysics.PrismaticJoint):
        return {"ok": False, "error": f"{joint} is not a revolute or prismatic joint"}
    kind = "angular" if revolute else "linear"
    if not prim.HasAPI(UsdPhysics.DriveAPI, kind):
        return {"ok": False, "error": f"{joint} has no {kind} drive: nothing would move it"}
    drive = UsdPhysics.DriveAPI(prim, kind)
    target_attr = drive.GetTargetPositionAttr()
    start_target = float(target_attr.Get() or 0.0)
    gains = {"stiffness": drive.GetStiffnessAttr().Get(), "damping": drive.GetDampingAttr().Get()}
    j = UsdPhysics.Joint(prim)
    bodies = [j.GetBody0Rel().GetTargets(), j.GetBody1Rel().GetTargets()]
    body0 = stage.GetPrimAtPath(bodies[0][0]) if bodies[0] else None
    body1 = stage.GetPrimAtPath(bodies[1][0]) if bodies[1] else None
    if body1 is None:
        return {"ok": False, "error": f"{joint} has no body1: cannot see it move"}
    lower = getattr(UsdPhysics.RevoluteJoint(prim) if revolute else UsdPhysics.PrismaticJoint(prim),
                    "GetLowerLimitAttr")().Get()
    upper = getattr(UsdPhysics.RevoluteJoint(prim) if revolute else UsdPhysics.PrismaticJoint(prim),
                    "GetUpperLimitAttr")().Get()
    new_target = start_target + float(step)
    warnings = []
    if lower is not None and upper is not None and lower <= upper and not lower <= new_target <= upper \
            and abs(lower) < 1e30:
        warnings.append(f"The new target {new_target:g} is outside the joint limits [{lower:g}, {upper:g}]: it will "
                        "stop at the limit (the test then shows 'never arrives').")
    state = extras.simulation_status()
    plan = {"joint": joint, "drive": kind, "target_now": start_target, "target_test": new_target, "frames": frames,
            "gains": gains, "simulation_now": "paused" if state.get("paused") else
            "playing" if state.get("playing") else "stopped"}
    if not state.get("paused") or state.get("playing"):
        return {"ok": False, "plan": plan, "error": "The simulation must be PAUSED (sim_play, then sim_pause). "
                                                    "joint_step_response does this for you."}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan, "warnings": warnings}
    axis_token = j.GetPrim().GetAttribute("physics:axis").Get() or "X"
    axis_local = Gf.Vec3d(*{"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[str(axis_token)])
    rot0 = j.GetLocalRot0Attr().Get() or Gf.Quatf(1, 0, 0, 0)
    axis = Gf.Rotation(Gf.Quatd(rot0)).TransformDir(axis_local)

    def relative() -> Any:
        cache = UsdGeom.XformCache(Usd.TimeCode.Default())
        w1 = cache.GetLocalToWorldTransform(body1)
        w0 = cache.GetLocalToWorldTransform(body0) if body0 else Gf.Matrix4d(1)
        return w1 * w0.GetInverse()

    session = stage.GetSessionLayer()
    spec = session.GetAttributeAtPath(target_attr.GetPath())
    had_spec, old_value = spec is not None, (spec.default if spec is not None and spec.HasDefaultValue() else None)
    rate = extras._tcps(extras._timeline()) or 60.0
    samples: list[tuple[float, float]] = []
    notes: list[str] = []
    try:
        start = relative().RemoveScaleShear()
        with Usd.EditContext(stage, session):
            target_attr.Set(new_target)
        samples.append((0.0, 0.0))
        for frame in range(1, frames + 1):
            result = extras.simulation_step(1)
            if not result.get("ok", True):
                notes.append(str(result.get("message") or result)[:200])
                break
            # Row vectors (Gf): body1 -> body0 is M; M(t) = M(0) * D, so D = M(0)^-1 * M(t) is the joint's own
            # motion expressed in body0's frame, where the joint axis (localRot0) lives.
            delta = (start.GetInverse() * relative()).RemoveScaleShear()
            if revolute:
                value = _rotation_about(delta, axis)
            else:
                value = Gf.Dot((relative().ExtractTranslation() - start.ExtractTranslation()), axis)
            samples.append((frame / rate, value))
    finally:
        spec = session.GetAttributeAtPath(target_attr.GetPath())
        if spec is not None:
            if had_spec and old_value is not None:
                spec.default = old_value
            elif had_spec:
                spec.ClearDefaultValue()
            else:
                session.GetPrimAtPath(spec.path.GetPrimPath()).RemoveProperty(spec)
        extras.simulation_stop()
    analysis = analyse_step(samples, float(step), "deg" if revolute else "stage units")
    curve = [{"t": round(t, 3), "pos": round(v, 3)} for t, v in samples[:: max(1, len(samples) // 20)]]
    return {**analysis, "dry_run": False, "written": False, "plan": plan, "warnings": warnings, "curve": curve,
            "notes": notes, "put_back": "Drive target restored and simulation stopped. Nothing saved."}
