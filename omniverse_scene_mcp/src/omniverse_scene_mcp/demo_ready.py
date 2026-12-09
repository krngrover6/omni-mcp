"""demo_ready_check: one read-only verdict before you SHOW a saved scene to someone (BMW, an interview, a class).

The traps it collects were all hit for real in this workspace:
- files loaded from the internet (nova_opt took 229 s to open offline: Carpaint_02.mdl on NVIDIA's S3),
- missing files and absolute paths (break when the folder moves or is zipped),
- a file of other units / up axis pulled in with no unitsResolve fix (the course machine 1.7 km tall),
- a reference with no prim path to a file without defaultPrim (shows up EMPTY),
- more GPU memory than the computer has (the Factory ~6.5 GB on a 6 GB laptop).

Each finding says how bad it is (blocker = the demo can visibly fail, risk = it may, note = cosmetic) and which tool
fixes it. Nothing is changed and no network is used.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

_ORDER = {"blocker": 0, "risk": 1, "note": 2}


def _add(findings: list[dict[str, Any]], severity: str, what: str, fix: str) -> None:
    findings.append({"severity": severity, "what": what, "fix": fix})


def demo_ready_check(scene: str, budget_gb: Any = None, gpu: Any = True) -> dict[str, Any]:
    """Read-only, offline: is this saved scene safe to show? Checks internet-loaded files, missing/absolute paths,
    units/up-axis crossings without a fix, empty references and (gpu=True) the GPU memory estimate. Returns a
    verdict (ready / risky / not_ready) and findings in order, each with the tool that fixes it."""
    from .asset_map import build_map
    from .file_stage import SceneFileError, readonly_stage, resolve_scene_file
    from .offline_pack import offline_pack
    from .show_deliver import asset_paths_report

    try:
        path = resolve_scene_file(scene)
    except SceneFileError as error:
        return {"ok": False, "error": str(error)}
    findings: list[dict[str, Any]] = []
    checked: list[str] = []

    online = offline_pack(path)  # dry run: offline
    if online.get("ok"):
        checked.append("internet files")
        remote = online.get("remote") or []
        if remote:
            names = ", ".join(os.path.basename(r["url"]) for r in remote[:4])
            _add(findings, "risk", f"{len(remote)} file(s) load from the internet ({names}"
                 f"{'...' if len(remote) > 4 else ''}): without Wi-Fi the scene opens very slowly and those parts "
                 "look blank/grey.", "offline_pack(scene) preview, then dry_run=False while online")
        if online.get("nucleus_paths"):
            _add(findings, "risk", f"{len(online['nucleus_paths'])} omniverse:// (Nucleus) path(s): need that server.",
                 "asset_collect while connected")

    paths = asset_paths_report(path)
    if paths.get("ok"):
        checked.append("asset paths")
        problems = paths.get("problems") or []
        missing = [p for p in problems if p["problem"] == "missing on disk"]
        absolute = [p for p in problems if p["problem"] == "absolute path"]
        usd_missing = [p for p in missing if p["path"].lower().endswith((".usd", ".usda", ".usdc", ".usdz"))]
        tex_missing = [p for p in missing if p not in usd_missing]
        if usd_missing:
            _add(findings, "blocker", f"{len(usd_missing)} USD file(s) missing on disk, e.g. {usd_missing[0]['path']} "
                 f"(in {usd_missing[0]['layer']}): that part will not show.", "asset_repoint / put the file back")
        if tex_missing:
            layers = sorted({p["layer"] for p in tex_missing})
            _add(findings, "risk", f"{len(tex_missing)} texture/MDL file(s) missing on disk in {len(layers)} file(s) "
                 f"({', '.join(layers[:4])}{'...' if len(layers) > 4 else ''}), e.g. {tex_missing[0]['path']}: those "
                 "parts show plain/untextured (and a red error line in the app's console).",
                 "missing_file_finder (finds same-named files in the project and repoints them); texture_check")
        if absolute:
            _add(findings, "note", f"{len(absolute)} absolute path(s) (C:/...): fine on this computer, break when the "
                 "project is moved or zipped.", "asset_paths_fix")

    try:
        tree = build_map(path)
        checked.append("units and references")
        for text in tree.get("findings", []):
            if text.startswith("MISSING"):
                continue  # already counted by asset_paths_report
            if "EMPTY" in text:
                _add(findings, "blocker", text, "give the referenced file a defaultPrim, or write the prim path")
            elif "unitsResolve" in text:
                _add(findings, "blocker", text, "units_check, then match_units")
            else:
                _add(findings, "note", text, "asset_map")
    except Exception as error:  # noqa: BLE001 - one check failing must not hide the others
        _add(findings, "note", f"Units/reference check skipped: {type(error).__name__}: {error}", "asset_map")

    if gpu is not False:
        try:
            from .gpu_budget import scene_gpu_budget

            with readonly_stage(path) as stage:
                budget = scene_gpu_budget(stage, budget_gb=budget_gb)
            if budget.get("ok"):
                checked.append("GPU memory")
                share = budget.get("share_pct", 0)
                line = (f"GPU estimate {budget['estimate_mb'] / 1024:.1f} GB of {budget['budget_mb'] / 1024:.1f} GB "
                        f"({share}%).")
                if share >= 100:
                    _add(findings, "blocker", line + " The app may stutter, drop to low quality or crash.",
                         "scene_gpu_budget: unload the costliest payloads first")
                elif share >= 80:
                    _add(findings, "risk", line + " Little room left (the viewport, other apps).",
                         "scene_gpu_budget")
        except Exception as error:  # noqa: BLE001
            _add(findings, "note", f"GPU estimate skipped: {type(error).__name__}: {error}", "scene_gpu_budget")

    findings.sort(key=lambda f: _ORDER[f["severity"]])
    worst = findings[0]["severity"] if findings else None
    verdict = "not_ready" if worst == "blocker" else "risky" if worst == "risk" else "ready"
    plain = {"ready": "Ready to show.",
             "risky": "Works here, but can go wrong in front of people: fix the risks first if you can.",
             "not_ready": "Something will visibly fail: fix the blockers first."}[verdict]
    return {"ok": True, "read_only": True, "scene": Path(path).name, "verdict": verdict, "plain": plain,
            "findings": findings[:20], "checked": checked,
            "also_do": "Open it once on the demo computer beforehand, Wi-Fi off, and look at the viewport."}
