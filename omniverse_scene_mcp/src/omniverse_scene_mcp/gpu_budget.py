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

import shutil
import subprocess
from typing import Any

BASE_APP_MB = 1500.0  # Kit + RTX real-time with an empty stage on this laptop (rule of thumb)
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


def scene_gpu_budget(stage: Any, budget_gb: Any = None, root_path: Any = None) -> dict[str, Any]:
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
    total = BASE_APP_MB + geometry_mb + texture_mb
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
    if unloaded:
        plain += f" {len(unloaded)} payload(s) are unloaded and not counted (loading them adds more)."
    if measured:
        plain += (f" Right now the GPU uses {measured['used_mb']} of {measured['total_mb']} MB (all programs).")
    return {"ok": True, "read_only": True, "verdict": verdict, "estimate_mb": round(total),
            "budget_mb": round(budget_mb), "share_pct": round(share * 100),
            "parts_mb": {"app_base": round(BASE_APP_MB), "geometry": round(geometry_mb),
                         "textures": round(texture_mb)},
            "triangles": triangles, "meshes": meshes, "instance_prototypes": len(stage.GetPrototypes()),
            "biggest_meshes": [{"path": p, "mb": round(s / 1e6, 1), "triangles": t} for s, p, t in biggest[:8]],
            "payloads_by_cost": [{"payload": p, "mb": round(s / 1e6, 1)} for p, s in payload_rows],
            "unloaded_payloads": unloaded[:20], "biggest_textures": texture_top,
            "missing_textures": missing_textures, "gpu_now": measured, "fixes": fixes, "plain": plain,
            "how_sure": "An estimate from rules of thumb (vertex 32 B, triangle 12 B + 64 B BVH, app base 1.5 GB). "
                        "Path tracing, many lights and physics need more; compare with gpu_now while the scene is open."}
