"""scene_report_card: one black-and-white HTML page about a scene, for handing it over or showing it to someone.

Puts the read-only reports together: file settings (units, up axis, defaultPrim, Composer's saved state and its
traps), a census (prims, meshes, materials, lights, instances), cameras, transform problems, possible clashes
between the top parts, how the root layer mixes workstreams, and the top-view floor plan (inline SVG).
Writes scene_reports/<file>_report.html. Read-only on the scene.
"""
from __future__ import annotations

import html
import os
import time
from pathlib import Path
from typing import Any

try:
    from pxr import Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Usd = UsdGeom = UsdShade = None

from . import composer_reports, layer_organize, measure_tools

WORKSPACE = Path(__file__).resolve().parents[3]
CSS = ("body{font-family:Arial,sans-serif;max-width:960px;margin:24px auto;color:#000;line-height:1.4}"
       "h1{font-size:22px;border-bottom:2px solid #000}h2{font-size:17px;margin-top:26px;border-bottom:1px solid #000}"
       "table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #000;padding:4px 6px;"
       "text-align:left;vertical-align:top}th{background:#eee}.ok{font-weight:700}.warn{font-weight:700}"
       "li{margin:3px 0}code{font-size:12px}svg{max-width:100%;height:auto;border:1px solid #000}")


def _e(x: Any) -> str:
    return html.escape(str(x))


def _census(stage: Any) -> dict[str, int]:
    c = {"prims": 0, "meshes": 0, "points": 0, "materials": 0, "lights": 0, "cameras": 0, "instances": 0,
         "payloads": 0}
    for p in stage.Traverse():
        c["prims"] += 1
        if p.IsA(UsdGeom.Mesh):
            c["meshes"] += 1
            pts = UsdGeom.Mesh(p).GetPointsAttr().Get()
            c["points"] += len(pts) if pts is not None else 0
        elif p.IsA(UsdShade.Material):
            c["materials"] += 1
        elif p.IsA(UsdGeom.Camera):
            c["cameras"] += 1
        elif "Light" in str(p.GetTypeName()):
            c["lights"] += 1
        if p.IsInstance():
            c["instances"] += 1
        if p.HasAuthoredPayloads():
            c["payloads"] += 1
    return c


def _table(rows: list[list[Any]], head: list[str]) -> str:
    out = ["<table><tr>" + "".join(f"<th>{_e(h)}</th>" for h in head) + "</tr>"]
    for r in rows:
        out.append("<tr>" + "".join(f"<td>{_e(v)}</td>" for v in r) + "</tr>")
    return "".join(out) + "</table>"


def scene_report_card(stage: Any, title: Any = None, out_name: Any = None, write: Any = True) -> dict[str, Any]:
    """One black-and-white HTML page about the scene: file settings and their traps, census, cameras, transform
    problems, possible clashes of the top parts, workstreams mixed in the root layer, and the top-view floor plan.
    Writes scene_reports/<file>_report.html (write=False = summary only). Read-only on the scene."""
    t0 = time.time()
    root = stage.GetRootLayer()
    fname = os.path.basename(root.realPath or root.identifier)
    info = composer_reports.composer_file_info(stage)
    census = _census(stage)
    cams = composer_reports.camera_report(stage)
    xf = composer_reports.transform_audit(stage, limit=10)
    clash = measure_tools.scene_clash_check(stage)
    org = layer_organize.layer_organize_plan(stage)
    plan = measure_tools.scene_floor_plan(stage, write=False)
    svg = ""
    if plan.get("ok"):
        tmp = measure_tools.WORKSPACE
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                measure_tools.WORKSPACE = Path(d)
                drawn = measure_tools.scene_floor_plan(stage, out_name="card")
                if drawn.get("svg"):
                    svg = Path(drawn["svg"]).read_text(encoding="utf-8")
        finally:
            measure_tools.WORKSPACE = tmp
    labels = info["labels"]
    findings = list(info.get("findings", []))
    for c in cams.get("cameras", []):
        findings += [f"Camera {c['path']}: {n}" for n in c["notes"]]
    if xf.get("totals"):
        findings.append("Transforms: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in xf["totals"].items()))
    overlaps = [c for c in clash.get("clashes", []) if c["result"] == "overlap"]
    if overlaps:
        findings.append(f"{len(overlaps)} pair(s) of top parts overlap (possible clash; see the table).")
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{_e(title or fname)}</title>"
             f"<style>{CSS}</style></head><body>",
             f"<h1>{_e(title or 'Scene report')}: {_e(fname)}</h1>",
             f"<p>Made {time.strftime('%Y-%m-%d %H:%M')} from the saved/opened stage. Read-only: nothing in the "
             f"scene was changed.</p>",
             "<h2>1. Basics</h2>",
             _table([["Units", f"{labels['units']} ({labels['meters_per_unit']} m per unit)"],
                     ["Up axis", labels["up_axis"]], ["defaultPrim", labels["default_prim"] or "none"],
                     ["Time", f"{labels['time']['start']} to {labels['time']['end']} at "
                              f"{labels['time']['time_codes_per_second']} per second"],
                     ["Sublayers", ", ".join(os.path.basename(s) for s in info.get("sublayers", [])) or "none"]],
                    ["Item", "Value"]),
             "<h2>2. What is in it</h2>",
             _table([[k, f"{v:,}"] for k, v in census.items()], ["Count", "Number"]),
             "<h2>3. Things to check</h2>",
             ("<ul>" + "".join(f"<li>{_e(f)}</li>" for f in findings) + "</ul>") if findings
             else "<p class='ok'>Nothing to fix was found by these checks.</p>"]
    if cams.get("cameras"):
        parts += ["<h2>4. Cameras</h2>", _table(
            [[c["path"], c["focal_length"], f"{c['fov_deg'][0]} deg", f"{c['clipping_m'][0]} to {c['clipping_m'][1]} m",
              "yes" if c["depth_of_field"] else "no"] for c in cams["cameras"]],
            ["Camera", "Focal length", "Horizontal view", "Clipping", "Depth of field"])]
    if clash.get("clashes"):
        parts += [f"<h2>5. Top parts that touch or overlap ({_e(clash['level'])})</h2>", _table(
            [[c["a"], c["b"], c["result"], f"{c.get('depth', c.get('gap'))['mm']} mm"] for c in clash["clashes"][:20]],
            ["Part A", "Part B", "Result", "Depth"])]
    if org.get("workstreams"):
        parts += ["<h2>6. What the root layer holds (by workstream)</h2>", f"<p>{_e(org['plain'])}</p>", _table(
            [[w["workstream"], w["opinions"], w["prims_defined"], w["suggested_layer"]] for w in org["workstreams"]],
            ["Workstream", "Values written", "Prims defined", "Could live in"])]
    if plan.get("ok"):
        parts += ["<h2>7. Top view</h2>", f"<p>{_e(plan['plain'])}</p>", svg]
    parts.append("<p style='margin-top:30px;font-size:12px'>Made by the Omniverse scene MCP (scene_report_card)."
                 "</p></body></html>")
    out: dict[str, Any] = {"ok": True, "read_only": True, "file": fname, "findings": findings, "census": census,
                           "seconds": round(time.time() - t0, 1)}
    if write is not False:
        folder = WORKSPACE / "scene_reports"
        folder.mkdir(exist_ok=True)
        stem = str(out_name or os.path.splitext(fname)[0] or "scene")
        path = folder / ("".join(c if c.isalnum() or c in "-_" else "_" for c in stem) + "_report.html")
        path.write_text("".join(parts), encoding="utf-8")
        out["html"] = str(path)
    out["plain"] = (f"{fname}: {census['prims']:,} prims, {len(findings)} thing(s) to check"
                    + (f"; page saved to {out['html']}" if "html" in out else "") + ".")
    return out
