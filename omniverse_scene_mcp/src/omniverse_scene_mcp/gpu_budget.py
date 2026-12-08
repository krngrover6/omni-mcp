"""scene_gpu_budget: will this scene fit on THIS computer's GPU, and what to cut first?

The GPU size is read from nvidia-smi (laptop: RTX 3060 Laptop 6 GB; the user's PC from ~2026-12-18: RTX 5070 Ti
16 GB), so the same tool is right on both machines; budget_gb overrides it.

Seen in this workspace: Composer and Isaac cannot run together on 6 GB, the digital-twin factory pulls in 482 MB of
files, the N_02 machine alone stores ~99 MB of duplicate geometry. This adds up an ESTIMATE of what the RTX renderer
needs on the GPU, from the scene itself:

- geometry: every mesh counted once (instance prototypes once, not per copy): vertex data (position, normal, UV) plus
  index buffer and the ray-tracing acceleration structure (BVH, rule of thumb ~64 bytes per triangle),
- textures: the PNG/JPEG maps the shaders use (texture_check's estimate: width x height x 4, +1/3 mipmaps),
- a base cost for the app itself (Kit + RTX with an empty stage, rule of thumb 1.5 GB on this laptop),

then says fits / tight / too big, which payloads cost the most (unloading them frees that much), and the fixes in
order. When nvidia-smi is there it also reports what the GPU uses RIGHT NOW (all programs together). Every number is
labelled as an estimate: real use depends on the renderer settings. Read-only.
"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

BASE_APP_MB = 1500.0  # Kit + RTX real-time with an empty stage on this laptop (rule of thumb)
# Calibration (2026-12-08): on the laptop, opening Nova in Composer raised GPU use ~620 MB while the rules of thumb
# said ~124 MB for its geometry + textures. gpu_calibrate measures that ratio per GPU and scene_gpu_budget uses it.
CALIBRATION_ENV = "OMNIVERSE_GPU_CALIBRATION_FILE"
MIN_SCENE_ESTIMATE_MB = 20.0  # smaller scenes drown in noise from other programs
MAX_SAMPLES = 40
BVH_BYTES_PER_TRIANGLE = 64
MAX_MESHES = 300_000


def _mesh_bytes(mesh: Any) -> tuple[int, int]:
    """(bytes, triangles) for one mesh: vertices x (pos 12 + normal 12 + uv 8) + triangles x (index 12 + BVH)."""
    from pxr import UsdGeom

    points = mesh.GetPointsAttr().Get()
    if not points:
        return 0, 0
    counts = mesh.GetFaceVertexCountsAttr().Get() or []
    indices = mesh.GetFaceVertexIndicesAttr().Get() or []
    triangles = sum(max(0, c - 2) for c in counts)
    vertices = len(points)
    face_varying = mesh.GetNormalsInterpolation() == UsdGeom.Tokens.faceVarying
    if not face_varying:
        for primvar in UsdGeom.PrimvarsAPI(mesh.GetPrim()).GetPrimvars():
            if primvar.GetInterpolation() == UsdGeom.Tokens.faceVarying:
                face_varying = True
                break
    if face_varying:
        vertices = max(vertices, len(indices))  # the renderer splits vertices where corners differ
    return vertices * 32 + triangles * (12 + BVH_BYTES_PER_TRIANGLE), triangles


def gpu_now() -> dict[str, Any] | None:
    """What the GPU uses right now (all programs), from nvidia-smi; None when it is not available."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4, check=False).stdout.strip().splitlines()
        name, total, used = [part.strip() for part in out[0].split(",")]
        return {"gpu": name, "total_mb": int(total), "used_mb": int(used), "free_mb": int(total) - int(used)}
    except Exception:  # noqa: BLE001 - no driver, odd output: just leave it out
        return None


def _calibration_path() -> Path:
    override = os.environ.get(CALIBRATION_ENV)
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "isaacsim-study" / "gpu_calibration.json"


def _load_calibration() -> dict[str, Any]:
    try:
        data = json.loads(_calibration_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_calibration(data: dict[str, Any]) -> None:
    path = _calibration_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


SLOPE_RANGE = (0.5, 3.0)


def calibration_factor(gpu_name: str | None) -> dict[str, Any] | None:
    """This GPU's model from gpu_calibrate samples: real rise = overhead_mb + slope x estimated scene MB.
    A plain ratio was WRONG (found 2026-12-08): Nova's one sample (124 MB estimated, 624 MB real) made x5, which put
    the factory at 24 GB although it opened on this 6 GB laptop; most of that rise is a fixed per-scene cost
    (shaders, render buffers). One sample (or samples of similar size) -> slope 1 + median overhead; samples that
    differ in size by 3x or more -> a least-squares slope (kept within 0.5..3) and the median remaining overhead."""
    if not gpu_name:
        return None
    samples = [s for s in _load_calibration().get("samples", [])
               if s.get("gpu") == gpu_name and s.get("estimate_mb") and s.get("rise_mb") is not None]
    if not samples:
        return None
    xs = [float(s["estimate_mb"]) for s in samples]
    ys = [float(s["rise_mb"]) for s in samples]
    slope = 1.0
    if len(samples) >= 2 and max(xs) >= 3 * min(xs):
        mean_x, mean_y = statistics.fmean(xs), statistics.fmean(ys)
        spread = sum((x - mean_x) ** 2 for x in xs)
        if spread > 0:
            slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / spread
        slope = min(max(slope, SLOPE_RANGE[0]), SLOPE_RANGE[1])
    overhead = max(0.0, statistics.median(y - slope * x for x, y in zip(xs, ys)))
    return {"overhead_mb": round(overhead), "slope": round(slope, 2), "samples": len(samples), "gpu": gpu_name,
            "model": "real rise = overhead_mb + slope x estimated scene MB"}


def _scene_estimate_mb(stage: Any) -> float:
    raw = scene_gpu_budget(stage, budget_gb=64, calibrated=False)
    return float(raw["parts_mb"]["geometry"]) + float(raw["parts_mb"]["textures"])


def gpu_calibrate(stage: Any, step: str = "show", note: str = "") -> dict[str, Any]:
    """Teach scene_gpu_budget what THIS GPU really uses, in two steps with the app open:
    1) step='empty' with an EMPTY stage open (File > New): remembers the GPU use now (the app's own base),
    2) open the real scene, wait until it is drawn, step='scene': measured rise = GPU use now - the empty one,
       compared with the rules-of-thumb estimate for this scene -> a factor saved per GPU (median of samples).
    step='show' lists the samples. Close other GPU programs (games, browsers with video) in between, or the rise
    is wrong. Writes only the calibration file (isaacsim-study/gpu_calibration.json), never the scene."""
    data = _load_calibration()
    samples = data.setdefault("samples", [])
    step = str(step or "show").lower()
    measured = gpu_now()
    if step == "show":
        factors = {}
        for s in samples:
            factors.setdefault(s.get("gpu"), []).append(s.get("factor"))
        return {"ok": True, "read_only": True, "file": str(_calibration_path()), "samples": samples[-10:],
                "factors": {g: calibration_factor(g) for g in factors},
                "baseline": data.get("baseline"),
                "plain": (f"{len(samples)} sample(s). " if samples else "No samples yet. ") +
                         "Calibrate: step='empty' on an empty stage, then open the scene and step='scene'."}
    if not measured:
        return {"ok": False, "error": "nvidia-smi is not available here, so the GPU use cannot be measured"}
    if step == "empty":
        data["baseline"] = {"gpu": measured["gpu"], "used_mb": measured["used_mb"], "at": time.strftime("%Y-%m-%d %H:%M"),
                            "note": note}
        _save_calibration(data)
        return {"ok": True, "baseline": data["baseline"], "file": str(_calibration_path()),
                "plain": f"Empty-stage GPU use remembered: {measured['used_mb']} MB. Now open the real scene, wait "
                         "until it is drawn, then call gpu_calibrate(step='scene')."}
    if step != "scene":
        return {"ok": False, "error": "step must be 'empty', 'scene' or 'show'"}
    baseline = data.get("baseline")
    if not baseline or baseline.get("gpu") != measured["gpu"]:
        return {"ok": False, "error": "No empty-stage measurement for this GPU yet: open an empty stage and call "
                                      "gpu_calibrate(step='empty') first"}
    estimate = _scene_estimate_mb(stage)
    rise = measured["used_mb"] - int(baseline["used_mb"])
    if estimate < MIN_SCENE_ESTIMATE_MB:
        return {"ok": False, "error": f"This scene is too small to calibrate on (~{estimate:.0f} MB estimated): use "
                                      f"one over {MIN_SCENE_ESTIMATE_MB:.0f} MB"}
    if rise <= 0:
        return {"ok": False, "error": f"GPU use did not rise ({baseline['used_mb']} -> {measured['used_mb']} MB): "
                                      "is the scene drawn, or did another program close in between?"}
    layer = stage.GetRootLayer()
    sample = {"gpu": measured["gpu"], "scene": layer.GetDisplayName(), "estimate_mb": round(estimate, 1),
              "rise_mb": rise, "factor": round(rise / estimate, 2), "at": time.strftime("%Y-%m-%d %H:%M"),
              "note": note}
    samples.append(sample)
    data["samples"] = samples[-MAX_SAMPLES:]
    _save_calibration(data)
    factor = calibration_factor(measured["gpu"])
    return {"ok": True, "sample": sample, "factor_now": factor, "file": str(_calibration_path()),
            "plain": f"{sample['scene']}: estimated {estimate:.0f} MB, the GPU really rose {rise} MB (x{sample['factor']}). "
                     f"scene_gpu_budget now adds {factor['overhead_mb']} MB fixed + x{factor['slope']} of the scene "
                     f"({factor['samples']} sample(s))."}


def scene_gpu_budget(stage: Any, budget_gb: Any = None, root_path: Any = None,
                     calibrated: bool = True) -> dict[str, Any]:
    """Read-only: estimated GPU memory of the scene (geometry counted once per instance prototype + BVH, textures,
    the app's own base cost) against this computer's GPU (read from nvidia-smi; budget_gb overrides, else 6), the payloads that cost the most (unload them to free
    that much), and the fixes in order. Adds what nvidia-smi measures right now when available."""
    from pxr import Usd, UsdGeom

    measured = gpu_now()
    try:
        budget_mb = max(1.0, float(budget_gb)) * 1024
    except (TypeError, ValueError):
        budget_mb = float(measured["total_mb"]) if measured else 6144.0
    root = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) and root_path.startswith("/") \
        else stage.GetPseudoRoot()
    if not root:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    geometry, triangles, meshes = 0, 0, 0
    biggest: list[tuple[int, str, int]] = []
    per_payload: dict[str, int] = {}
    payload_roots = [p for p in Usd.PrimRange(root) if p.HasAuthoredPayloads()]
    unloaded = [str(p.GetPath()) for p in payload_roots if not p.IsLoaded()]

    def owner(path: str) -> str | None:
        best = None
        for p in payload_roots:
            text = str(p.GetPath())
            if (path == text or path.startswith(text + "/")) and (best is None or len(text) > len(best)):
                best = text
        return best

    ranges = [Usd.PrimRange(root)] + [Usd.PrimRange(proto) for proto in stage.GetPrototypes()]
    for prim_range in ranges:  # instance proxies are skipped by default: their prototype is counted once above
        for prim in prim_range:
            if not prim.IsA(UsdGeom.Mesh):
                continue
            meshes += 1
            if meshes > MAX_MESHES:
                break
            size, tris = _mesh_bytes(UsdGeom.Mesh(prim))
            geometry += size
            triangles += tris
            path = str(prim.GetPath())
            biggest.append((size, path, tris))
            payload = owner(path) if not prim.IsInPrototype() else None
            if payload:
                per_payload[payload] = per_payload.get(payload, 0) + size
    biggest.sort(reverse=True)
    try:
        from .asset_audit import texture_check

        textures = texture_check(stage, budget_mb / 1024)
        texture_mb = float(textures.get("gpu_estimate_mb", 0))
        texture_top = textures.get("biggest", [])[:5]
        missing_textures = len(textures.get("missing", []))
    except Exception:  # noqa: BLE001 - textures are one part; geometry still counts
        texture_mb, texture_top, missing_textures = 0.0, [], 0
    geometry_mb = geometry / 1e6
    calibration = calibration_factor(measured["gpu"] if measured else None) if calibrated is not False else None
    slope = calibration["slope"] if calibration else 1.0
    overhead = calibration["overhead_mb"] if calibration else 0.0
    total = BASE_APP_MB + overhead + (geometry_mb + texture_mb) * slope
    share = total / budget_mb
    verdict = ("fits" if share < 0.7 else "tight" if share < 0.9 else "too big")
    fixes = []
    payload_rows = sorted(per_payload.items(), key=lambda kv: -kv[1])[:6]
    if payload_rows and share >= 0.7:
        fixes.append(f"Unload what you are not working on: {payload_rows[0][0]} alone is ~{payload_rows[0][1] / 1e6:.0f}"
                     " MB (scene_unload_payloads, preview first).")
    if geometry_mb > 300:
        fixes.append("Share repeated parts: instance_opportunities finds identical meshes stored again and again.")
    if texture_mb > budget_mb * 0.25:
        fixes.append("Textures take a big share: downsize the biggest maps (2K instead of 4K = a quarter of the memory).")
    if triangles > 20_000_000:
        fixes.append("Over 20 million triangles: decimate CAD parts (Scene Optimizer, on a saved copy: risky_step_check "
                     "first).")
    if not fixes:
        fixes.append("Nothing to cut: the scene fits comfortably.")
    plain = (f"Estimate ~{total / 1024:.1f} GB of {budget_mb / 1024:.0f} GB ({share * 100:.0f}%): {verdict}. "
             f"Geometry ~{geometry_mb:.0f} MB ({triangles / 1e6:.1f} M triangles in {meshes} meshes), textures "
             f"~{texture_mb:.0f} MB, the app itself ~{BASE_APP_MB / 1024:.1f} GB.")
    if calibration:
        plain += (f" Plus {overhead} MB fixed per-scene cost, scene part x{slope}, from {calibration['samples']} real "
                  f"measurement(s) on this GPU "
                  "(gpu_calibrate).")
    if unloaded:
        plain += f" {len(unloaded)} payload(s) are unloaded and not counted (loading them adds more)."
    if measured:
        plain += (f" Right now the GPU uses {measured['used_mb']} of {measured['total_mb']} MB (all programs).")
    return {"ok": True, "read_only": True, "verdict": verdict, "estimate_mb": round(total),
            "budget_mb": round(budget_mb), "share_pct": round(share * 100),
            "parts_mb": {"app_base": round(BASE_APP_MB), "geometry": round(geometry_mb),
                         "textures": round(texture_mb)},
            "calibration": calibration or "none yet: gpu_calibrate(step='empty'), open the scene, step='scene'",
            "triangles": triangles, "meshes": meshes, "instance_prototypes": len(stage.GetPrototypes()),
            "biggest_meshes": [{"path": p, "mb": round(s / 1e6, 1), "triangles": t} for s, p, t in biggest[:8]],
            "payloads_by_cost": [{"payload": p, "mb": round(s / 1e6, 1)} for p, s in payload_rows],
            "unloaded_payloads": unloaded[:20], "biggest_textures": texture_top,
            "missing_textures": missing_textures, "gpu_now": measured, "fixes": fixes, "plain": plain,
            "how_sure": "An estimate from rules of thumb (vertex 32 B, triangle 12 B + 64 B BVH, app base 1.5 GB)"
                        + (", plus this GPU's measured per-scene cost. " if calibration else ". ") +
                        "Path tracing, many lights and physics need more; compare with gpu_now while the scene is open."}
