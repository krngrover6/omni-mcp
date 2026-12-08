"""physics_drift_test: drive a vehicle straight for N frames and MEASURE how far it drifts sideways and turns.

Why (Isaac Toyota WASD car, 2026-11-20 .. 12-02): the car pulled left with W only. vehicle_symmetry_check found
possible causes (wheels ~12 mm off-centre, no centre of mass on the body) but only a measurement says which fix
helps. This runs the same straight drive every time and remembers each run, so "set the centre of mass, run again"
shows "drift 0.42 m -> 0.05 m" instead of a guess.

Kit only (Isaac Sim): it reuses kit_live_extras.simulation_step (PhysX update_simulation + update_transformations
each frame, like PhysX's Step button), so poses are in USD while it measures. Safety: the simulation must be PAUSED
first (sim_play, then sim_pause, as separate calls: then Stop restores every body); drive speeds given in `drives`
are set temporarily in the session layer (never saved) and put back; at the end the simulation is stopped, which
puts the car back where it started. Runs are remembered in isaacsim-study/drift_tests.json.

analyse_track() is pure maths (tested without Kit).
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

HISTORY = Path(__file__).resolve().parents[3] / "isaacsim-study" / "drift_tests.json"
MAX_FRAMES = 1200
SAMPLE_EVERY = 10


AUTO_HEIGHT_STEPS_M = (0.0, -0.1, 0.1)


def auto_fix_points(symmetry: dict[str, Any]) -> dict[str, Any]:
    """From a vehicle_symmetry_check result: centre-of-mass points (WORLD metres) to try, the suggested one at 3
    heights. The caller converts them into the body's own axes (centerOfMass is local; the Toyota lesson)."""
    if not isinstance(symmetry, dict) or not symmetry.get("ok"):
        return {"ok": False, "error": (symmetry or {}).get("error") if isinstance(symmetry, dict) else
                "vehicle_symmetry_check failed"}
    suggested = symmetry.get("suggested_centre_of_mass") or {}
    world = suggested.get("world_m")
    up = str(symmetry.get("up_axis") or "Z")
    if not isinstance(world, list) or len(world) != 3:
        return {"ok": False, "error": "vehicle_symmetry_check found no main body / wheel pairs to centre on"}
    up_index = "XYZ".index(up) if up in "XYZ" else 2
    points = []
    for step in AUTO_HEIGHT_STEPS_M:
        point = list(world)
        point[up_index] = round(point[up_index] + step, 4)
        label = "suggested centre of mass" if step == 0 else f"suggested centre of mass {step:+.1f} m"
        points.append((label, point))
    return {"ok": True, "points": points,
            "note": (f"Built from vehicle_symmetry_check: over the wheel pairs' middle ({suggested.get('why')}), "
                     f"tried at 3 heights; values converted into the body's own axes.")}


def _yaw_deg(matrix_rows: list[list[float]], up: str) -> float:
    """Heading (degrees) of the body's local X axis around the up axis."""
    x_axis = matrix_rows[0][:3]
    if up == "Z":
        return math.degrees(math.atan2(x_axis[1], x_axis[0]))
    return math.degrees(math.atan2(-x_axis[2], x_axis[0]))  # Y up: heading in the X-Z plane


def analyse_track(samples: list[dict[str, Any]], up: str = "Z", mpu: float = 1.0) -> dict[str, Any]:
    """samples: [{'frame': n, 'position': [x, y, z], 'rows': 4x4 world matrix rows}] in stage units.
    'Straight ahead' is the body's heading at the START (whichever of its own ground-plane axes, +/-, the car moved
    along: cars are modelled facing X or Y), which is what a driver aims along; sideways = distance off that line at the end, max_sideways = the most along the way."""
    if len(samples) < 2:
        return {"ok": False, "error": "need at least two samples"}
    ground = (0, 1) if up == "Z" else (0, 2)
    p0, p1 = samples[0]["position"], samples[-1]["position"]
    dx = (p1[ground[0]] - p0[ground[0]]) * mpu
    dy = (p1[ground[1]] - p0[ground[1]]) * mpu
    travelled = math.hypot(dx, dy)
    # "Straight ahead" = the body's start axis the car actually moved along. Cars are modelled facing X, Y or Z, and
    # imports are often rotated (Sketchfab Y-up model under a rotateX 90: forward = local Z, found live on the
    # Toyota), so try all 3 local axes, skip the ones pointing mostly up, take the one best lined up with the travel.
    rows0 = samples[0]["rows"]
    candidates = []
    for index in range(3):
        full = math.sqrt(sum(rows0[index][k] ** 2 for k in range(3)))
        ax, ay = rows0[index][ground[0]], rows0[index][ground[1]]
        length = math.hypot(ax, ay)
        if full > 1e-12 and length > 0.7 * full:  # lies (mostly) flat on the ground
            candidates.append((index, ax / length, ay / length))
    if not candidates:
        return {"ok": False, "error": "none of the body's axes lies flat on the ground: cannot tell its heading"}
    axis_index, fx, fy = max(candidates, key=lambda c: abs(dx * c[1] + dy * c[2]))
    axis_name = "XYZ"[axis_index]

    def _heading(rows: list[list[float]]) -> float:
        return math.degrees(math.atan2(rows[axis_index][ground[1]], rows[axis_index][ground[0]]))

    turn = (_heading(samples[-1]["rows"]) - _heading(rows0) + 180.0) % 360.0 - 180.0
    if up != "Z":
        turn = -turn  # X-Z plane seen from +Y: keep + = turning left, as before
    forward = dx * fx + dy * fy
    flipped = forward < 0
    if flipped:  # the car drives along the axis's minus side: flip the reference so 'forward' is positive
        fx, fy, forward = -fx, -fy, -forward
    sideways = -dx * fy + dy * fx  # + = to the left of the start heading (right-handed, up axis towards you)
    max_side = 0.0
    for sample in samples:
        sx = (sample["position"][ground[0]] - p0[ground[0]]) * mpu
        sy = (sample["position"][ground[1]] - p0[ground[1]]) * mpu
        side = -sx * fy + sy * fx
        if abs(side) > abs(max_side):
            max_side = side
    height_change = ((p1[2] if up == "Z" else p1[1]) - (p0[2] if up == "Z" else p0[1])) * mpu
    per_metre = sideways / forward if forward > 0.05 else None
    if forward < 0.05:
        verdict = "The body hardly moved forward: are the drives turning the wheels (sign, speed, stiffness 0)?"
    elif abs(per_metre) < 0.01 and abs(turn) < 1.0:
        verdict = "Drives straight: under 1 cm sideways per metre and under 1 degree of turn."
    else:
        side_word = "LEFT" if sideways > 0 else "RIGHT"
        verdict = (f"Pulls {side_word}: {abs(sideways):.3f} m sideways after {forward:.2f} m "
                   f"({abs(per_metre) * 100:.1f} cm per metre), heading turned {turn:+.1f} deg.")
    return {"ok": True, "forward_axis": ("-" if flipped else "+") + axis_name + " (the body's own axis it drove along)",
            "forward_m": round(forward, 3), "sideways_m": round(sideways, 3),
            "max_sideways_m": round(max_side, 3), "drift_cm_per_m": round(per_metre * 100, 2) if per_metre else None,
            "heading_change_deg": round(turn, 2), "height_change_m": round(height_change, 3),
            "travelled_m": round(travelled, 3), "verdict": verdict,
            "sign_note": "sideways + = left of the start heading, - = right (looking down the up axis)."}


def _history() -> list[dict[str, Any]]:
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _remember(entry: dict[str, Any]) -> dict[str, Any] | None:
    runs = _history()
    previous = next((r for r in reversed(runs) if r.get("body") == entry["body"]), None)
    runs.append(entry)
    try:
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        HISTORY.write_text(json.dumps(runs[-50:], indent=1), encoding="utf-8")
    except OSError:
        pass
    return previous


# ------------------------------------------------------------------------------- try a fix without saving it
# physics_drift_compare (router) sets a fix BEFORE play (PhysX reads masses, centres of mass and joint frames when the
# simulation starts), measures, then puts everything back. These two Kit features do the setting and putting back.

_TRIES: dict[str, dict[str, Any]] = {}
_MASS_ATTRS = {"physics:mass", "physics:centerOfMass", "physics:density", "physics:diagonalInertia",
               "physics:principalAxes"}


def _typed(attr: Any, value: Any) -> Any:
    """value converted to the attribute's own USD type (lists -> Gf vectors, numbers -> float/int)."""
    python_class = attr.GetTypeName().type.pythonClass
    if python_class is None:
        return value
    if isinstance(value, (list, tuple)):
        return python_class(*value)
    return python_class(value)


def session_try_apply(values: Any) -> dict[str, Any]:
    """Kit: set {'/prim.attribute': value} in the SESSION layer (never saved), remembering the exact old session
    state so session_try_restore(token) puts it back. A physics:mass / physics:centerOfMass on a prim without MassAPI
    applies MassAPI (session layer only). Each attribute must exist on the prim, except those MassAPI attributes."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    from pxr import Sdf, Usd, UsdPhysics

    if not isinstance(values, dict) or not values or len(values) > 40:
        return {"ok": False, "error": "values must be {'/prim/path.attribute': value} with 1-40 entries"}
    stage = usd.get_context().get_stage()
    if stage is None:
        return {"ok": False, "error": "No open stage"}
    session = stage.GetSessionLayer()
    plan = []
    for key, value in values.items():
        path = Sdf.Path(key) if isinstance(key, str) else Sdf.Path()
        if not path.IsPropertyPath():
            return {"ok": False, "error": f"{key!r} is not '/prim/path.attribute'"}
        prim = stage.GetPrimAtPath(path.GetPrimPath())
        if not prim:
            return {"ok": False, "error": f"No prim at {path.GetPrimPath()}"}
        name = path.name
        attr = prim.GetAttribute(name)
        needs_mass_api = False
        if not attr:
            if name not in _MASS_ATTRS:
                return {"ok": False, "error": f"{prim.GetPath()} has no attribute {name!r}"}
            needs_mass_api = not prim.HasAPI(UsdPhysics.MassAPI)
        plan.append((prim, name, value, needs_mass_api))
    token = f"try{len(_TRIES) + 1}_{int(time.time())}"
    record: dict[str, Any] = {"attrs": [], "api": []}
    applied = []
    try:
        with Usd.EditContext(stage, session):
            for prim, name, value, needs_mass_api in plan:
                if needs_mass_api:
                    spec = session.GetPrimAtPath(prim.GetPath())
                    old_api = spec.GetInfo("apiSchemas") if spec is not None and spec.HasInfo("apiSchemas") else None
                    record["api"].append((str(prim.GetPath()), spec is not None, old_api))
                    UsdPhysics.MassAPI.Apply(prim)
                attr = prim.GetAttribute(name)
                old_spec = session.GetAttributeAtPath(attr.GetPath())
                old_value = old_spec.default if old_spec is not None and old_spec.HasDefaultValue() else None
                record["attrs"].append((str(attr.GetPath()), old_spec is not None, old_value))
                before = attr.Get()
                attr.Set(_typed(attr, value))
                applied.append({"attribute": str(attr.GetPath()), "was": _plain(before), "now": _plain(attr.Get())})
    except Exception as exc:  # noqa: BLE001 - put back what was set before the failure
        _TRIES[token] = record
        session_try_restore(token)
        return {"ok": False, "error": f"Could not set the values: {type(exc).__name__}: {exc}"[:400]}
    _TRIES[token] = record
    return {"ok": True, "token": token, "applied": applied, "layer": "session (never saved)"}


def session_try_restore(token: Any) -> dict[str, Any]:
    """Kit: undo session_try_apply exactly (old session values back, specs it created removed)."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    from pxr import Sdf

    record = _TRIES.pop(token, None) if isinstance(token, str) else None
    if record is None:
        return {"ok": False, "error": f"Unknown token {token!r} (already restored, or the bridge was reloaded)"}
    stage = usd.get_context().get_stage()
    session = stage.GetSessionLayer()
    restored = 0
    for path, existed, old_value in reversed(record["attrs"]):
        spec = session.GetAttributeAtPath(Sdf.Path(path))
        if spec is None:
            continue
        if existed and old_value is not None:
            spec.default = old_value
        elif existed:
            spec.ClearDefaultValue()
        else:
            session.GetPrimAtPath(spec.path.GetPrimPath()).RemoveProperty(spec)
        restored += 1
    for prim_path, existed, old_api in reversed(record["api"]):
        spec = session.GetPrimAtPath(Sdf.Path(prim_path))
        if spec is None:
            continue
        if old_api is not None:
            spec.SetInfo("apiSchemas", old_api)
        else:
            spec.ClearInfo("apiSchemas")
        if not existed and not spec.properties and not spec.nameChildren and not [
                k for k in spec.ListInfoKeys() if k not in ("specifier", "typeName")]:
            parent = spec.nameParent or session.pseudoRoot
            del parent.nameChildren[spec.name]
    return {"ok": True, "restored": restored}


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    try:
        return [round(float(v), 6) for v in value]
    except TypeError:
        return str(value)


def compare_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank measured runs (first = baseline): smaller |drift| and |heading change| is better. Pure maths."""
    def badness(run: dict[str, Any]) -> float | None:
        drift, turn = run.get("drift_cm_per_m"), run.get("heading_change_deg")
        if drift is None or turn is None:
            return None
        return abs(drift) + abs(turn) * 0.5  # 1 deg of heading change ~ as bad as 0.5 cm/m of side drift
    base = runs[0] if runs else {}
    base_bad = badness(base)
    rows = []
    for run in runs:
        bad = badness(run)
        row = {"name": run.get("name"), "drift_cm_per_m": run.get("drift_cm_per_m"),
               "heading_change_deg": run.get("heading_change_deg"), "forward_m": run.get("forward_m"),
               "verdict": run.get("verdict") or run.get("error")}
        if bad is not None and base_bad not in (None, 0) and run is not base:
            row["better_than_baseline_pct"] = round((base_bad - bad) / base_bad * 100, 1)
        rows.append(row)
    scored = [(badness(r), r) for r in runs[1:] if badness(r) is not None]
    best = min(scored, key=lambda pair: pair[0], default=None)
    if len(runs) == 1 and base_bad is not None:
        plain = f"Measured as it is (no fixes given): {base.get('verdict')}"
    elif best is None or base_bad is None:
        plain = "Not comparable: a run failed or the car hardly moved."
    elif best[0] < base_bad * 0.8:
        plain = (f"Best fix: {best[1].get('name')} (drift {base.get('drift_cm_per_m')} -> "
                 f"{best[1].get('drift_cm_per_m')} cm/m, heading {base.get('heading_change_deg')} -> "
                 f"{best[1].get('heading_change_deg')} deg). Make it permanent yourself in the Property panel, then save.")
    else:
        plain = "No fix helped by more than 20%: the cause is probably elsewhere (tyre colliders, friction, drives)."
    return {"table": rows, "best": best[1].get("name") if best and best[0] < (base_bad or 0) * 0.8 else None,
            "plain": plain, "scoring": "badness = |drift cm/m| + 0.5 x |heading change deg|; lower is better."}


def physics_drift_test(body: str, drives: Any = None, frames: int = 240, label: str = "",
                       dry_run: bool = True) -> dict[str, Any]:
    """Isaac Sim, live: drive the vehicle straight for `frames` frames and MEASURE sideways drift (m and cm per
    metre), heading change and height change of `body` (the chassis prim). drives = {joint path: target speed in
    deg/s} sets angular drive targetVelocity temporarily (session layer, put back after), e.g. the rear wheel
    joints; omit it if something else already drives the car. Needs a PAUSED simulation (sim_play, then sim_pause).
    Stops the simulation at the end, which puts the car back. Each run is remembered: the next run on the same body
    shows the change (label= names the run, e.g. 'centre of mass set')."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    if isinstance(frames, bool) or not isinstance(frames, int) or not 30 <= frames <= MAX_FRAMES:
        return {"ok": False, "error": f"frames must be a whole number from 30 to {MAX_FRAMES}"}
    from pxr import Sdf, Usd, UsdGeom, UsdPhysics

    stage = usd.get_context().get_stage()
    if stage is None:
        return {"ok": False, "error": "No open stage"}
    prim = stage.GetPrimAtPath(body) if isinstance(body, str) and body.startswith("/") else None
    if not prim or not prim.IsA(UsdGeom.Xformable):
        return {"ok": False, "error": f"body must be the vehicle's chassis prim path, not {body!r}"}
    plan_drives = []
    for path, speed in (drives or {}).items() if isinstance(drives, dict) else []:
        joint = stage.GetPrimAtPath(path)
        if not joint or not joint.HasAPI(UsdPhysics.DriveAPI, "angular"):
            return {"ok": False, "error": f"{path} has no angular drive (DriveAPI:angular)"}
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or abs(speed) > 100000:
            return {"ok": False, "error": f"target speed for {path} must be a number of deg/s"}
        attr = UsdPhysics.DriveAPI(joint, "angular").GetTargetVelocityAttr()
        plan_drives.append({"joint": path, "now": attr.Get(), "set": float(speed)})
    if drives is not None and not isinstance(drives, dict):
        return {"ok": False, "error": "drives must be {joint path: target speed in deg/s}"}
    state = extras.simulation_status()
    plan = {"body": body, "frames": frames, "drives": plan_drives, "label": label,
            "simulation_now": "playing" if state.get("playing") else "paused" if state.get("paused")
            else "stopped" if state.get("stopped") else state.get("message")}
    if not state.get("paused") or state.get("playing") or state.get("stopped"):
        return {"ok": False, "written": False, "plan": plan,
                "error": "The simulation must be PAUSED first: call sim_play, then sim_pause (two separate calls), "
                         "then run this. That way the final Stop puts the car back exactly."}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan,
                "note": "Preview: dry_run=False steps the simulation, measures, puts the drive speeds back and "
                        "stops the simulation (the car returns to its start). Nothing is saved."}
    up = str(UsdGeom.GetStageUpAxis(stage))
    mpu = float(UsdGeom.GetStageMetersPerUnit(stage))
    session = stage.GetSessionLayer()
    written: list[tuple[str, bool, Any]] = []  # (attribute path, spec existed before, its old session value)

    def sample(frame: int) -> dict[str, Any]:
        matrix = UsdGeom.XformCache(Usd.TimeCode.Default()).GetLocalToWorldTransform(prim)
        return {"frame": frame, "position": list(matrix.ExtractTranslation()),
                "rows": [list(matrix.GetRow(i)) for i in range(4)]}

    samples, step_notes = [], []
    try:
        with Usd.EditContext(stage, session):
            for row in plan_drives:
                attr = UsdPhysics.DriveAPI(stage.GetPrimAtPath(row["joint"]), "angular").GetTargetVelocityAttr()
                old_spec = session.GetAttributeAtPath(attr.GetPath())
                old_value = old_spec.default if old_spec is not None and old_spec.HasDefaultValue() else None
                written.append((str(attr.GetPath()), old_spec is not None, old_value))
                attr.Set(row["set"])
        samples.append(sample(0))
        done = 0
        while done < frames:
            chunk = min(SAMPLE_EVERY, frames - done)
            result = extras.simulation_step(chunk)
            if not result.get("ok", True) or result.get("via") not in (None, "physx"):
                step_notes.append(result.get("message") or str(result)[:200])
                if not result.get("ok", True):
                    break
            done += chunk
            samples.append(sample(done))
    finally:
        for path, existed, old_value in written:  # put the drive speeds back exactly as they were
            spec = session.GetAttributeAtPath(Sdf.Path(path))
            if spec is None:
                continue
            if existed and old_value is not None:
                spec.default = old_value
            elif existed:
                spec.ClearDefaultValue()
            else:
                session.GetPrimAtPath(spec.path.GetPrimPath()).RemoveProperty(spec)
        stopped = extras.simulation_stop()
    analysis = analyse_track(samples, up, mpu)
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "body": body, "label": label, "frames": frames,
             "drives": {r["joint"]: r["set"] for r in plan_drives}, **{k: analysis.get(k) for k in (
                 "forward_m", "sideways_m", "drift_cm_per_m", "heading_change_deg")}}
    previous = _remember(entry) if analysis.get("ok") else None
    result = {"ok": analysis.get("ok", False), "dry_run": False, "written": False, "plan": plan, **analysis,
              "frames_stepped": samples[-1]["frame"] if samples else 0,
              "track": [{"frame": s["frame"], "position_m": [round(v * mpu, 3) for v in s["position"]]}
                        for s in samples[:: max(1, len(samples) // 12)]],
              "stopped": bool(stopped.get("ok", True)),
              "note": "Drive speeds put back and simulation stopped (the car is back at its start). Nothing saved."}
    if step_notes:
        result["step_notes"] = step_notes[:5]
    if previous and analysis.get("ok"):
        before, now = previous.get("drift_cm_per_m"), analysis.get("drift_cm_per_m")
        result["compared_with_last_run"] = {
            "last_run": previous.get("label") or previous.get("at"), "drift_cm_per_m_before": before,
            "drift_cm_per_m_now": now,
            "heading_change_before": previous.get("heading_change_deg"), "heading_change_now": analysis.get(
                "heading_change_deg"),
            "plain": (f"Drift {before} -> {now} cm per metre" if before is not None and now is not None
                      else "Not comparable (the car hardly moved in one of the runs).")}
    return result
