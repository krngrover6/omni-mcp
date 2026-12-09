"""pc_benchmark helpers: keep benchmark runs (open time, FPS, GPU memory per scene) per computer and compare them.

The router tool pc_benchmark opens each scene in the live app, measures, and calls record_run; pc_benchmark_history
(local, read-only) shows the runs and, for every scene measured on two computers, how much faster the new one is.
Made for the move from the laptop (RTX 3060 Laptop 6 GB) to the RTX 5070 Ti PC (~2026-12-18): run it once on each
with the same scenes, then compare.
"""
from __future__ import annotations

import json
import os
import platform
import re
import statistics
import time
from pathlib import Path
from typing import Any

HISTORY_ENV = "OMNIVERSE_PC_BENCHMARK_FILE"
MAX_RUNS = 200


def history_path() -> Path:
    override = os.environ.get(HISTORY_ENV)
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "isaacsim-study" / "pc_benchmarks.json"


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(history_path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def summarize_fps(samples: list[Any]) -> dict[str, Any]:
    """Median / low (10th percentile) FPS from viewport samples; zeros and None (paused viewport) left out."""
    values = sorted(float(v) for v in samples if isinstance(v, (int, float)) and v > 0)
    if not values:
        return {"median_fps": None, "low_fps": None, "samples": 0}
    low = values[max(0, int(len(values) * 0.1) - 1)] if len(values) >= 10 else values[0]
    return {"median_fps": round(statistics.median(values), 1), "low_fps": round(low, 1), "samples": len(values)}


CAP_SETTING = "/app/runLoops/main/rateLimitEnabled"
_ONLINE = re.compile(r"@((?:https?|omniverse)://[^@]+)@")
_LOCAL_LAYER = re.compile(r"@(\.{0,2}/?[^@:]+\.usda)@")


_SAVED_CAPS: dict[str, Any] = {}
VSYNC_SETTING = "/app/vsync"


def _loop_caps(settings: Any) -> dict[str, dict[str, Any]]:
    loops = settings.get("/app/runLoops") or {}
    return {name: {"rate_limit": value.get("rateLimitEnabled"), "hz": value.get("rateLimitFrequency")}
            for name, value in (loops.items() if isinstance(loops, dict) else []) if isinstance(value, dict)}


def frame_cap(enabled: Any = None, restore: Any = False, dry_run: Any = True) -> dict[str, Any]:
    """Kit: the app's frame caps. Kit runs several loops (main, present, rendering_N), each with its own rate limit,
    plus vsync; any of them can hold the viewport at 30/60 FPS (seen live: lifting only main's cap left Composer at
    29.7 FPS). enabled=None reads them all; enabled=False lifts every cap and vsync (remembering them), restore=True
    puts back exactly what was there. Runtime settings only: never saved, gone after a restart. Setting needs
    dry_run=False; reading never does."""
    try:
        import carb.settings
    except ImportError:
        return {"ok": False, "error": "Needs the live app (Composer or Isaac Sim)."}
    settings = carb.settings.get_settings()
    loops = _loop_caps(settings)
    vsync = settings.get(VSYNC_SETTING)
    before = {"was_enabled": settings.get(CAP_SETTING), "frequency_hz": settings.get(
        "/app/runLoops/main/rateLimitFrequency"), "loops": loops, "vsync": vsync}
    if enabled is False or restore is True:
        if dry_run is not False:
            return {"ok": True, "dry_run": True, **before, "would": "restore" if restore is True else "lift caps"}
        if restore is True:
            for key, value in _SAVED_CAPS.items():
                settings.set(key, value)
            restored = len(_SAVED_CAPS)
            _SAVED_CAPS.clear()
            return {"ok": True, "restored": restored, **before, "loops": _loop_caps(settings)}
        for name, cap in loops.items():
            if cap["rate_limit"]:
                key = f"/app/runLoops/{name}/rateLimitEnabled"
                _SAVED_CAPS.setdefault(key, True)
                settings.set(key, False)
        if vsync:
            _SAVED_CAPS.setdefault(VSYNC_SETTING, vsync)
            settings.set(VSYNC_SETTING, False)
        return {"ok": True, **before, "lifted": sorted(_SAVED_CAPS), "loops": _loop_caps(settings)}
    return {"ok": True, **before}


def online_assets(scene: str, depth: int = 2) -> list[str]:
    """Asset paths that load over the internet (https / omniverse://), in the scene file and the local .usda
    files it points to (sublayers, references; `depth` levels). Text files only; binary .usd/.usdc are skipped.
    Seen 2026-12-09: nova_opt.usda took 229 s to open while offline because nova_mat.usda loads Carpaint_02.mdl
    from NVIDIA's S3."""
    found: list[str] = []
    seen: set[str] = set()
    todo = [(os.path.normpath(scene), 0)]
    while todo:
        path, level = todo.pop()
        if path in seen or not path.lower().endswith(".usda") or not os.path.isfile(path):
            continue
        seen.add(path)
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found.extend(m for m in _ONLINE.findall(text) if m not in found)
        if level < depth:
            todo.extend((os.path.normpath(os.path.join(os.path.dirname(path), m)), level + 1)
                        for m in _LOCAL_LAYER.findall(text))
    return found[:20]


def capped(median_fps: Any, cap_hz: Any) -> bool:
    return isinstance(median_fps, (int, float)) and isinstance(cap_hz, (int, float)) and cap_hz > 0 and \
        median_fps >= 0.9 * cap_hz


def computer_id(gpu: str | None) -> str:
    return f"{platform.node()} / {gpu or 'unknown GPU'}"


def record_run(run: dict[str, Any]) -> dict[str, Any]:
    """Append one run (one scene on this computer) and return it with its comparison."""
    runs = _load()
    run = {**run, "computer": run.get("computer") or computer_id(run.get("gpu")),
           "date": run.get("date") or time.strftime("%Y-%m-%d %H:%M")}
    runs.append(run)
    path = history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(runs[-MAX_RUNS:], indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return {**run, "compared": compare_scene(runs, run)}


def _scene_key(scene: str) -> str:
    return os.path.basename(str(scene)).lower()


def compare_scene(runs: list[dict[str, Any]], run: dict[str, Any]) -> list[dict[str, Any]]:
    """This run against the latest run of the same scene (same file name) on every OTHER computer."""
    latest: dict[str, dict[str, Any]] = {}
    for other in runs:
        if other is run or _scene_key(other.get("scene", "")) != _scene_key(run.get("scene", "")):
            continue
        if other.get("computer") == run.get("computer"):
            continue
        latest[other["computer"]] = other
    rows = []
    for computer, other in latest.items():
        row: dict[str, Any] = {"other_computer": computer, "other_date": other.get("date")}
        if run.get("open_seconds") and other.get("open_seconds"):
            row["opens_faster_x"] = round(other["open_seconds"] / run["open_seconds"], 2)
        if run.get("median_fps") and other.get("median_fps"):
            row["fps_higher_x"] = round(run["median_fps"] / other["median_fps"], 2)
        if run.get("gpu_rise_mb") is not None and other.get("gpu_rise_mb") is not None:
            row["gpu_rise_mb_here_vs_there"] = [run["gpu_rise_mb"], other["gpu_rise_mb"]]
        parts = []
        if "opens_faster_x" in row:
            parts.append(f"opens {row['opens_faster_x']}x {'faster' if row['opens_faster_x'] >= 1 else 'slower'}")
        if "fps_higher_x" in row:
            parts.append(f"{row['fps_higher_x']}x the FPS")
        row["plain"] = f"vs {computer}: " + (", ".join(parts) if parts else "no comparable numbers")
        rows.append(row)
    return rows


def pc_benchmark_history(scene: str = "") -> dict[str, Any]:
    """Read-only: every pc_benchmark run kept on this workspace (per computer and scene: open seconds, FPS, GPU
    memory) and, for each scene measured on two computers, how much faster the newer one is. scene filters by file
    name."""
    runs = [r for r in _load() if not scene or _scene_key(r.get("scene", "")) == _scene_key(scene)]
    if not runs:
        return {"ok": True, "read_only": True, "runs": [], "file": str(history_path()),
                "plain": "No benchmark runs yet: pc_benchmark(scenes=[...], dry_run=False) with the app open."}
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        latest[(run.get("computer", "?"), _scene_key(run.get("scene", "")))] = run
    comparisons = []
    scenes = sorted({key[1] for key in latest})
    for name in scenes:
        per = [r for (c, s), r in latest.items() if s == name]
        if len(per) >= 2:
            per.sort(key=lambda r: r.get("date", ""))
            comparisons.extend(compare_scene(per, per[-1]))
    table = [{key: run.get(key) for key in ("date", "computer", "scene", "prims", "open_seconds", "median_fps",
                                            "low_fps", "gpu_rise_mb", "gpu_used_mb", "gpu_total_mb")}
             for run in sorted(latest.values(), key=lambda r: (r.get("scene", ""), r.get("date", "")))]
    return {"ok": True, "read_only": True, "runs": table, "comparisons": comparisons, "file": str(history_path()),
            "plain": (" | ".join(c["plain"] for c in comparisons) if comparisons else
                      f"{len(table)} run(s) on {len({r['computer'] for r in table})} computer(s); run the same "
                      "scenes on the other computer to compare.")}
