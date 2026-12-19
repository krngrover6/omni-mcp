"""NVIDIA course "Getting Started With Isaac Sim" (6.2), Module 5 (software in the loop): T32 + T33.

T33 sil_results: one plain summary of any SIL results folder or file the course makes: sim_demo.py walk tests
(result.json [+ trace.json], judged like walk_verdict.py), the sweep CSVs (envelope / friction / walk speed),
delivery_check files (sweep_table.py) and follow_check.json files. Read-only, pure Python.
T32 policy_inspect: what a walking policy ONNX file expects (inputs, outputs, metadata, joint order) and how
its joint order maps onto a robot's joints by name. Reads the file with the `onnx` package in Isaac 6.2's
Python (the router's Python has no onnx), nothing is run.
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
ISAAC_PY = WORKSPACE / "isaacsim-6.2.0" / ("python.bat" if os.name == "nt" else "python.sh")
PASS_FRACTION, LATE_START_S, WALK_S = 0.8, 5.0, 30.0      # walk_verdict.py's rule
DEFAULT_COMMAND = 0.25


# ---------------------------------------------------------------- T33
def walk_verdict(result_path: Path, command: float = DEFAULT_COMMAND) -> dict:
    """walk_verdict.py: PASS = no fall in the 30 s walk and mean forward speed after 5 s >= 80% of the command."""
    folder = result_path.parent
    m = re.search(r"vx([\d.]+)", folder.name)
    vx = float(m[1].rstrip(".")) if m else command
    r = json.loads(result_path.read_text())
    fell, speed, true_m = r.get("fell_at"), r.get("mean_body_vx_after_5s"), None
    trace = folder / "trace.json"
    if trace.is_file():
        rows = [x for x in json.loads(trace.read_text()) if x["t"] <= WALK_S]
        fell = next((x["t"] for x in rows if x["gz"] > -0.5 or x["z"] < 0.06), None)
        end = fell if fell is not None else WALK_S
        late = [x for x in rows if LATE_START_S < x["t"] <= end]
        speed = sum(x["vbx"] for x in late) / len(late) if late else None
        if late:
            true_m = round(math.hypot(late[-1]["x"] - late[0]["x"], late[-1]["y"] - late[0]["y"]), 2)
    passed = fell is None and speed is not None and speed >= PASS_FRACTION * vx
    return {"run": folder.name, "command": vx, "friction": r.get("friction"), "seed": r.get("seed"),
            "fell_at": fell, "speed": None if speed is None else round(speed, 3), "pass": passed,
            "why": "" if passed else ("fell" if fell is not None else "too slow"),
            "implied_m": round(vx * (WALK_S - LATE_START_S), 2), "true_m": true_m}


def _group(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(tuple(r.get(k) for k in keys), []).append(r)
    out = []
    for key, rs in sorted(groups.items(), key=lambda kv: tuple(-1 if v is None else v for v in kv[0])):
        speeds = [r["speed"] for r in rs if r.get("speed") is not None]
        out.append({**dict(zip(keys, key)), "runs": len(rs), "passed": sum(bool(r.get("pass")) for r in rs),
                    "fell": sum(r.get("fell_at") is not None for r in rs),
                    "mean_speed": round(statistics.mean(speeds), 3) if speeds else None})
    return out


def _num(v: str):
    if v in ("", None):
        return None
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v)
    except ValueError:
        return v


def read_sweep_csv(path: Path) -> dict:
    rows = [{k: _num(v) for k, v in row.items()} for row in csv.DictReader(path.open())]
    if not rows:
        return {"file": path.name, "rows": 0}
    cols = list(rows[0])
    keys = tuple(c for c in ("engine", "command_mps", "speed_mps", "vel_delay", "friction") if c in cols)
    has_pass = "pass" in cols
    norm = [{**r, "speed": r.get("mean_speed_mps"), "fell_at": r.get("fall_time_s") if r.get("fell") else None,
             "pass": bool(r.get("pass"))} for r in rows]
    for r in norm:
        if r.get("fell") and r["fell_at"] is None:
            r["fell_at"] = "?"
    table = _group(norm, keys)
    if not has_pass:
        for row in table:
            row.pop("passed")
    fell = sum(r["fell"] for r in table)
    return {"file": path.name, "kind": "sweep_csv", "rows": len(rows), "grouped_by": list(keys), "table": table,
            "plain": (f"{path.name}: {sum(r['passed'] for r in table)} of {len(rows)} runs pass, {fell} fell"
                      if has_pass else f"{path.name}: {len(rows)} runs, {fell} fell (no pass column: falls only)")}


def _delivery(files: list[Path]) -> dict:
    """sweep_table.py: one row per ball game + 'delivered N/M, falls F, median sim_s'."""
    rows = []
    for p in files:
        r = json.loads(p.read_text())
        m = re.search(r"_(\d+)\.json$", p.name)
        rows.append({"seed": int(m[1]) if m else None, "reason": r["reason"], "sim_s": r["sim_s"],
                     "fell_at": r.get("fell_at"), "state": r["game"]["state"], "kicks": r["game"].get("kicks"),
                     "ball_to_person_m": r.get("ball_to_person_m")})
    rows.sort(key=lambda x: (x["seed"] is None, x["seed"]))
    ok = [x for x in rows if x["reason"] == "delivered"]
    falls = sum(x["fell_at"] is not None for x in rows)
    med = statistics.median(x["sim_s"] for x in ok) if ok else None
    reasons: dict[str, int] = {}
    for x in rows:
        reasons[x["reason"]] = reasons.get(x["reason"], 0) + 1
    return {"kind": "ball_games", "rows": rows, "reasons": reasons,
            "plain": f"delivered {len(ok)}/{len(rows)}, falls {falls}, median sim_s of deliveries {med}"}


def _follow(files: list[Path]) -> dict:
    rows = [{"run": p.parent.name, **{k: v for k, v in json.loads(p.read_text()).items()
                                      if not isinstance(v, (list, dict))}} for p in files]
    falls = sum(r.get("fell_at") is not None for r in rows)
    band = [r["in_band_pct"] for r in rows if r.get("in_band_pct") is not None]
    return {"kind": "follow_runs", "rows": rows,
            "plain": f"{len(rows)} follow runs, falls {falls}"
                     + (f", in 0.5-1.2 m band {statistics.mean(band):.0f}% of the time on average" if band else "")}


def sil_results(path: str, command: float = DEFAULT_COMMAND) -> dict:
    """T33, read-only: summarise a SIL results folder or file (walk tests, sweep CSVs, ball games, follow runs)."""
    root = Path(os.path.expanduser(path))
    if not root.exists():
        return {"ok": False, "error": f"Not found: {root}"}
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    out: dict = {"ok": True, "path": str(root), "parts": []}
    walks = [p for p in files if p.name == "result.json"]
    if walks:
        rows = [walk_verdict(p, command) for p in walks]
        by_folder: dict[str, list[dict]] = {}
        for p, r in zip(walks, rows):
            parent = p.parent.parent
            by_folder.setdefault(str(parent.relative_to(root)) if parent != root.parent and root.is_dir()
                                 and parent.is_relative_to(root) else parent.name, []).append(r)
        for name, rs in by_folder.items():
            table = _group(rs, ("command", "friction"))
            traced = sum((root / name / r["run"] / "trace.json").is_file() for r in rs) if root.is_dir() else 0
            out["parts"].append({"folder": name or ".", "kind": "walk_tests", "runs": len(rs), "table": table,
                                 "failed": [r for r in rs if not r["pass"]][:10],
                                 "plain": f"{name or '.'}: {sum(r['pass'] for r in rs)} of {len(rs)} walks pass "
                                          f"(no fall, >= 80% of the commanded speed after 5 s), "
                                          f"{sum(r['fell_at'] is not None for r in rs)} fell",
                                 "note": "" if traced == len(rs) else
                                         (f"{len(rs) - traced} of {len(rs)} runs have no trace.json: judged from "
                                          "result.json alone, so a run can differ from the course's verdict (which "
                                          "uses the trace); a CSV of the same sweep, if present, is authoritative")})
    for p in files:
        if p.suffix == ".csv":
            out["parts"].append(read_sweep_csv(p))
    games, follows = [], []
    for p in files:
        if p.suffix != ".json" or p.name in ("result.json", "trace.json"):
            continue
        if p.name == "follow_check.json":
            follows.append(p)
            continue
        try:
            d = json.loads(p.read_text())
        except (ValueError, OSError):
            continue
        if isinstance(d, dict) and "reason" in d and isinstance(d.get("game"), dict):
            games.append(p)
    if games:
        out["parts"].append(_delivery(games))
    if follows:
        out["parts"].append(_follow(follows))
    if not out["parts"]:
        return {"ok": False, "error": f"No SIL result files (result.json, *.csv, delivery or follow checks) in {root}"}
    out["plain"] = " | ".join(part["plain"] for part in out["parts"])
    return out


# ---------------------------------------------------------------- T32
_READ_ONNX = r'''
import json, sys
import onnx
m = onnx.load(sys.argv[1], load_external_data=False)
def dims(v):
    return [d.dim_value if d.HasField("dim_value") else (d.dim_param or "?") for d in v.type.tensor_type.shape.dim]
init = {i.name for i in m.graph.initializer}
print(json.dumps({"inputs": [{"name": i.name, "shape": dims(i)} for i in m.graph.input if i.name not in init],
                  "outputs": [{"name": o.name, "shape": dims(o)} for o in m.graph.output],
                  "metadata": {p.key: p.value for p in m.metadata_props},
                  "opset": [o.version for o in m.opset_import][:1], "producer": m.producer_name,
                  "nodes": len(m.graph.node)}))
'''


def _read_onnx(path: Path) -> dict:
    if not ISAAC_PY.is_file():
        return {"error": f"Isaac 6.2's Python not found at {ISAAC_PY} (it has the onnx package)"}
    import tempfile  # noqa: PLC0415

    script = Path(tempfile.gettempdir()) / "omni_mcp_read_onnx.py"
    script.write_text(_READ_ONNX)
    proc = subprocess.run((["cmd", "/c"] if os.name == "nt" else []) + [str(ISAAC_PY), str(script), str(path)], capture_output=True, text=True,
                          timeout=180, cwd=str(ISAAC_PY.parent))
    line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("{")), None)
    if not line:
        return {"error": "could not read the file with onnx: " + (proc.stderr.strip().splitlines() or ["?"])[-1]}
    return json.loads(line)


def joint_mapping(policy_joints: list[str], robot_joints: list[str]) -> dict:
    """Policy order vs robot order by NAME: which index each joint has on both sides."""
    rows, same = [], 0
    for k, name in enumerate(policy_joints):
        idx = robot_joints.index(name) if name in robot_joints else None
        same += idx == k
        rows.append({"policy_index": k, "joint": name, "robot_index": idx,
                     "note": "missing on the robot" if idx is None else ("same index" if idx == k else "moved")})
    extra = [j for j in robot_joints if j not in policy_joints]
    return {"rows": rows, "same_index": same, "missing_on_robot": [r["joint"] for r in rows if r["robot_index"] is None],
            "robot_only": extra,
            "plain": (f"{same} of {len(policy_joints)} joints keep their index; map by NAME, never by position"
                      if same < len(policy_joints) else "same order on both sides")}


def policy_inspect(onnx: str, robot_joints: list[str] | None = None, robot_usd: str | None = None) -> dict:
    """T32, read-only: inputs/outputs, metadata (observation groups, joint names + defaults, velocity delay)
    and, given the robot's joint names (or its USD), the mapping by name."""
    path = Path(os.path.expanduser(onnx))
    if not path.is_file():
        return {"ok": False, "error": f"Not found: {path}",
                "hint": "duck_walk.onnx / kick_right.onnx are not published yet (course_models_status)."}
    info = _read_onnx(path)
    if "error" in info:
        return {"ok": False, **info}
    meta = info.get("metadata", {})
    names = [n for n in meta.get("joint_names", "").split(",") if n]
    defaults = [float(x) for x in meta.get("default_joint_pos", "").split(",") if x.strip()]
    out = {"ok": True, "file": str(path), "mb": round(path.stat().st_size / 1e6, 2),
           "inputs": info["inputs"], "outputs": info["outputs"], "nodes": info["nodes"], "opset": info["opset"],
           "observation_groups": [s.strip() for s in meta.get("observation_names", "").split(",") if s.strip()],
           "command_groups": [s.strip() for s in meta.get("command_names", "").split(",") if s.strip()],
           "vel_delay_steps": meta.get("vel_delay_steps"),
           "joints": [{"index": k, "name": n, "default_rad": defaults[k] if k < len(defaults) else None}
                      for k, n in enumerate(names)],
           "other_metadata": {k: v[:200] for k, v in meta.items() if k not in
                              ("joint_names", "default_joint_pos", "observation_names", "command_names",
                               "vel_delay_steps")}}
    size = lambda io: io["shape"][-1] if io["shape"] else "?"  # noqa: E731
    out["plain"] = (f"{' + '.join(str(size(i)) for i in info['inputs'])} inputs -> "
                    f"{' + '.join(str(size(o)) for o in info['outputs'])} outputs"
                    + (f"; {len(names)} joints in policy order" if names else "; no joint names stored"))
    if robot_usd and not robot_joints:
        robot_joints = _usd_joint_names(robot_usd)
    if robot_joints and names:
        out["mapping"] = joint_mapping(names, robot_joints)
        out["plain"] += "; " + out["mapping"]["plain"]
    return out


def _usd_joint_names(usd: str) -> list[str]:
    """Revolute/prismatic joint prim names in traversal order (the order Isaac's articulation usually reports)."""
    from pxr import Usd, UsdPhysics
    stage = Usd.Stage.Open(os.path.expanduser(usd))
    return [p.GetName() for p in stage.Traverse()
            if p.IsA(UsdPhysics.RevoluteJoint) or p.IsA(UsdPhysics.PrismaticJoint)]
