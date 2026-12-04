"""asset_map: a picture of how a USD project's files hang together (sublayers, references, payloads, inherits).

Big projects (the digital-twin factory: Factory.usd -> FactoryProps.usd / ProductionLines.usd -> CL6_Line_My.usd ->
7 machines -> their Geometry/Material/Physics layers) are hard to see in the Layer panel, which only shows the
sublayer stack of the open scene. This reads the FILES only (no stage is composed, so it is fast even for big
payloads), follows every arc to the files it points at, and reports

- the tree: which file pulls in which, by which kind of arc, at which prim,
- each file's size, upAxis, metersPerUnit and defaultPrim, with a flag where units/up differ from the file that pulls it in and no unitsResolve fix is written
  (the units trap: a metre file inside a mm scene) or a referenced file has no defaultPrim (an empty frame),
- missing files and online (http/omniverse://) files.

dry_run=True returns the tree as text; dry_run=False also writes a self-contained HTML page (a black-and-white
friendly SVG drawing: solid line = sublayer, dashed = reference, dotted = payload, every line also labelled in words)
into a NEW file. Nothing in the project is changed.
"""

from __future__ import annotations

import html
import os
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_FILES = 400
_ARCS = (("references", "referenceList", "reference"), ("payload", "payloadList", "payload"),
         ("inherits", "inheritPathList", "inherit"), ("specializes", "specializesList", "specialize"))
_DASH = {"sublayer": "", "reference": "8 5", "payload": "2 4", "inherit": "12 4 2 4", "specialize": "12 4 2 4"}


def _items(list_op: Any) -> list[Any]:
    out = []
    for name in ("explicitItems", "prependedItems", "appendedItems", "addedItems"):
        out.extend(getattr(list_op, name, []) or [])
    return out


def _resolve(layer: Any, asset_path: str) -> str:
    if "://" in asset_path:
        return asset_path
    try:
        return os.path.normpath(layer.ComputeAbsolutePath(asset_path))
    except Exception:  # noqa: BLE001 - odd path: keep it as written
        return asset_path


def _file_info(path: str, layer: Any) -> dict[str, Any]:
    info: dict[str, Any] = {"file": os.path.basename(path) or path, "path": path}
    if "://" in path:
        info["remote"] = True
        return info
    if layer is None:
        info["missing"] = True
        return info
    info["size_kb"] = round(os.path.getsize(path) / 1024, 1) if os.path.isfile(path) else None
    root = layer.pseudoRoot
    for key in ("upAxis", "metersPerUnit"):
        if root.HasInfo(key):
            info[key] = root.GetInfo(key)
    info["defaultPrim"] = layer.defaultPrim or None
    return info


def _scan(path: str, open_layer: Any) -> tuple[Any, list[dict[str, Any]]]:
    """(layer, arcs) of one file: arcs = [{kind, target (resolved), written, at}]."""
    layer = open_layer(path)
    if layer is None:
        return None, []
    arcs: list[dict[str, Any]] = []
    for sub in layer.subLayerPaths:
        arcs.append({"kind": "sublayer", "target": _resolve(layer, sub), "written": sub, "at": "(layer stack)"})
    seen: set[tuple[str, str]] = set()

    def visit(spec_path: Any) -> None:
        spec = layer.GetObjectAtPath(spec_path)
        if spec is None or not hasattr(spec, "referenceList"):
            return
        for _key, attr, kind in _ARCS:
            if kind in ("inherit", "specialize"):
                continue  # internal paths, not files
            for item in _items(getattr(spec, attr)):
                asset = getattr(item, "assetPath", "")
                if not asset:
                    continue  # internal reference to a prim in the same file
                target = _resolve(layer, asset)
                at = str(spec_path).split("{")[0] if "{" in str(spec_path) else str(spec_path)
                if (kind, target + at) in seen:
                    continue
                seen.add((kind, target + at))
                where = f"{spec_path}" if "{" not in str(spec_path) else f"{spec_path} (inside a variant)"
                units_fix = any(name.endswith(":unitsResolve") for name in spec.properties.keys())
                arcs.append({"kind": kind, "target": target, "written": asset, "at": where,
                             "prim": str(item.primPath) if item.primPath else None, "units_fix": units_fix})

    layer.Traverse(layer.pseudoRoot.path, visit)
    return layer, arcs


def build_map(path: str, max_depth: int = 8) -> dict[str, Any]:
    from pxr import Sdf

    cache: dict[str, Any] = {}

    def open_layer(file_path: str) -> Any:
        if "://" in file_path:
            return None
        if file_path not in cache:
            try:
                cache[file_path] = Sdf.Layer.FindOrOpen(file_path) if os.path.isfile(file_path) else None
            except Exception:  # noqa: BLE001 - unreadable file counts as missing
                cache[file_path] = None
        return cache[file_path]

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    order: list[tuple[str, int, str | None, dict[str, Any] | None]] = []  # (path, depth, parent, edge) as drawn

    def walk(file_path: str, depth: int, parent: str | None, edge: dict[str, Any] | None) -> None:
        repeat = file_path in nodes
        order.append((file_path, depth, parent, edge))
        if repeat or len(nodes) >= MAX_FILES:
            return
        layer, arcs = _scan(file_path, open_layer)
        nodes[file_path] = _file_info(file_path, layer)
        nodes[file_path]["depth"] = depth
        if depth >= max_depth:
            nodes[file_path]["cut"] = bool(arcs)
            return
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for arc in arcs:
            key = (arc["kind"], arc["target"])
            if key in grouped:
                grouped[key]["uses"] += 1
                continue
            grouped[key] = {**arc, "uses": 1, "from": file_path}
        for arc in grouped.values():
            edges.append(arc)
            walk(arc["target"], depth + 1, file_path, arc)

    walk(os.path.normpath(path), 0, None, None)
    findings = []
    for node in nodes.values():
        if node.get("missing") and not node["path"].endswith(".metricsAssembler"):
            findings.append(f"MISSING: {node['path']} (something points at it but the file is not there).")
        elif node.get("missing"):
            node["missing"] = False
            node["app_helper"] = True  # Composer's Metrics Assembler writes this helper layer when it opens the file
    fixed, unfixed = [], []
    for edge in edges:
        source, target = nodes.get(edge["from"], {}), nodes.get(edge["target"], {})
        mine = target.get("metersPerUnit")
        theirs = source.get("metersPerUnit", 0.01)
        differs = []
        if mine is not None and abs(float(mine) - float(theirs)) > 1e-5 * max(abs(float(theirs)), 1e-9):
            differs.append("units")  # 0.0099999998 (a float) and 0.01 are the same unit
        if "upAxis" in target and target["upAxis"] != source.get("upAxis", "Y"):
            differs.append("up axis")
        if not differs or target.get("missing"):
            continue
        text = (f"{target['file']} ({', '.join(f'{w} {target.get(k)}' for w, k in (('units', 'metersPerUnit'), ('up', 'upAxis')) if k in target)}) "
                f"inside {source.get('file')} ({source.get('metersPerUnit', 0.01)}, {source.get('upAxis', 'Y')} up) "
                f"at {edge['at']}")
        if edge["kind"] == "sublayer":
            unfixed.append(text + ": a SUBLAYER is never rescaled; its prims use the stack's units.")
        elif edge.get("units_fix"):
            fixed.append(text)
        else:
            unfixed.append(text)
    if unfixed:
        findings.append(f"{len(unfixed)} link(s) cross units/up axis with no unitsResolve fix written (Composer adds "
                        "one when you drag a file in; a reference typed by hand gets none): " + "; ".join(unfixed[:4])
                        + ". Check with units_check.")
    for edge in edges:
        target = nodes.get(edge["target"], {})
        if edge["kind"] in ("reference", "payload") and not edge.get("prim") and not target.get("missing")                 and not target.get("remote") and not target.get("app_helper") and not target.get("defaultPrim"):
            findings.append(f"{target.get('file')} is {edge['kind']}d at {edge['at']} without a prim path but has "
                            "no defaultPrim: it shows up EMPTY.")
    remote = sorted({n["path"] for n in nodes.values() if n.get("remote")})
    return {"nodes": nodes, "edges": edges, "order": order, "findings": findings, "remote": remote,
            "units_fixed": fixed}


def _tree_text(result: dict[str, Any], limit: int = 120) -> list[str]:
    lines, seen = [], set()
    for path, depth, _parent, edge in result["order"][:limit]:
        node = result["nodes"].get(path, {"file": os.path.basename(path)})
        extra = []
        if node.get("size_kb") is not None:
            extra.append(f"{node['size_kb']} KB")
        if node.get("missing"):
            extra.append("MISSING")
        if node.get("app_helper"):
            extra.append("Composer units helper, made on open")
        if node.get("remote"):
            extra.append("online")
        how = ""
        if edge:
            uses = f" x{edge['uses']}, first" if edge["uses"] > 1 else ""
            how = f"[{edge['kind']}{uses} at {edge['at']}] "
        again = "  (already shown above)" if path in seen else ""
        seen.add(path)
        lines.append("  " * depth + how + node["file"] + (f" ({', '.join(extra)})" if extra else "") + again)
    if len(result["order"]) > limit:
        lines.append(f"... {len(result['order']) - limit} more line(s) in the HTML page")
    return lines


def _svg(result: dict[str, Any]) -> str:
    box_w, box_h, gap_x, gap_y = 230, 46, 70, 16
    rows = result["order"]
    width = (max(depth for _p, depth, _pa, _e in rows) + 1) * (box_w + gap_x) + 20
    height = len(rows) * (box_h + gap_y) + 20
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Arial, sans-serif" font-size="12">']
    pos: dict[int, tuple[int, int]] = {}
    for index, (path, depth, _parent, _edge) in enumerate(rows):
        pos[index] = (10 + depth * (box_w + gap_x), 10 + index * (box_h + gap_y))
    parent_row: dict[int, int] = {}
    stack: list[tuple[int, int]] = []
    for index, (_path, depth, _parent, _edge) in enumerate(rows):
        while stack and stack[-1][1] >= depth:
            stack.pop()
        if stack:
            parent_row[index] = stack[-1][0]
        stack.append((index, depth))
    for index, (path, depth, _parent, edge) in enumerate(rows):
        if index not in parent_row or edge is None:
            continue
        px, py = pos[parent_row[index]]
        x, y = pos[index]
        sx, sy = px + 18, py + box_h
        mid_y = y + box_h / 2
        dash = _DASH.get(edge["kind"], "")
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<path d="M{sx},{sy} V{mid_y} H{x}" fill="none" stroke="#000" stroke-width="1.4"{dash_attr}/>')
        label = edge["kind"] + (f" x{edge['uses']}" if edge["uses"] > 1 else "")
        parts.append(f'<text x="{sx + 6}" y="{mid_y - 4}" font-size="10">{html.escape(label)}</text>')
    seen: set[str] = set()
    for index, (path, depth, _parent, _edge) in enumerate(rows):
        node = result["nodes"].get(path, {"file": os.path.basename(path)})
        x, y = pos[index]
        repeat = path in seen
        seen.add(path)
        stroke = ' stroke-dasharray="3 3"' if repeat else ""
        border = 3 if node.get("missing") else 1.2
        parts.append(f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="6" fill="#fff" stroke="#000" '
                     f'stroke-width="{border}"{stroke}/>')
        name = node["file"] if len(node["file"]) <= 34 else node["file"][:31] + "..."
        parts.append(f'<text x="{x + 8}" y="{y + 18}" font-weight="bold">{html.escape(name)}</text>')
        if node.get("missing"):
            sub = "MISSING FILE"
        elif node.get("app_helper"):
            sub = "Composer units helper (made on open)"
        elif node.get("remote"):
            sub = "online file (not read)"
        elif repeat:
            sub = "shown above"
        else:
            bits = []
            if node.get("size_kb") is not None:
                bits.append(f"{node['size_kb']:g} KB")
            if "metersPerUnit" in node:
                bits.append(f"mpu {node['metersPerUnit']:g}")
            if "upAxis" in node:
                bits.append(f"{node['upAxis']} up")
            sub = ", ".join(bits)
        parts.append(f'<text x="{x + 8}" y="{y + 35}" font-size="11">{html.escape(sub)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _page(result: dict[str, Any], source: str) -> str:
    rows = []
    for node in result["nodes"].values():
        rows.append("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in (
            node["file"], node.get("size_kb", ""), node.get("metersPerUnit", ""), node.get("upAxis", ""),
            node.get("defaultPrim") or "", "MISSING" if node.get("missing") else "online" if node.get("remote")
            else "", node["path"])) + "</tr>")
    links = []
    for edge in result["edges"]:
        links.append("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in (
            os.path.basename(edge["from"]), edge["kind"], edge["uses"], edge["at"], edge["written"])) + "</tr>")
    findings = "".join(f"<li>{html.escape(f)}</li>" for f in result["findings"]) or "<li>No problems found.</li>"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Asset map: {html.escape(os.path.basename(source))}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:20px;color:#000;background:#fff}}
table{{border-collapse:collapse;margin:8px 0 20px}}td,th{{border:1px solid #000;padding:3px 6px;font-size:12px;
text-align:left}}.wrap{{overflow:auto;border:1px solid #000;padding:6px}}</style></head><body>
<h1>Asset map: {html.escape(os.path.basename(source))}</h1>
<p>Made {datetime.now():%Y-%m-%d %H:%M} from <code>{html.escape(source)}</code>. Read from the files only: nothing
was changed.</p>
<p><b>How to read it:</b> each box is one file (size, metersPerUnit, up axis). A line goes from a file to a file it
pulls in. <b>Solid line</b> = sublayer (stacked in the same place), <b>dashed</b> = reference (shown inside a prim),
<b>dotted</b> = payload (a reference you can unload). Every line also says its kind in words. A box with a dashed
border was already shown higher up; a thick border = missing file.</p>
<h2>Things to check</h2><ul>{findings}</ul>
<h2>Drawing</h2><div class="wrap">{_svg(result)}</div>
<h2>Files</h2><table><tr><th>File</th><th>KB</th><th>metersPerUnit</th><th>Up</th><th>defaultPrim</th>
<th>Note</th><th>Path</th></tr>{''.join(rows)}</table>
<h2>Links</h2><table><tr><th>From</th><th>Kind</th><th>Times</th><th>At prim</th><th>Written as</th></tr>
{''.join(links)}</table></body></html>"""


def asset_map(path: str, out_html: Any = None, max_depth: Any = 8, dry_run: Any = True) -> dict[str, Any]:
    """Read the files of a USD project (no stage is built) and map how they hang together: which file pulls in which
    by sublayer / reference / payload, at which prim, each file's size, units, up axis and defaultPrim, plus problems
    (missing files, units/up differing from the file that pulls it in with no unitsResolve fix, a referenced file with no defaultPrim). dry_run=False also
    writes a black-and-white friendly HTML drawing to out_html (default: <workspace>/asset_maps/<name>_map.html),
    never over an existing file."""
    try:
        from pxr import Sdf  # noqa: F401
    except ImportError:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    if not isinstance(path, str) or Path(path).suffix.lower() not in (".usd", ".usda", ".usdc") \
            or not os.path.isfile(path):
        return {"ok": False, "error": f"path must be an existing .usd/.usda/.usdc file, not {path!r}"}
    try:
        depth = max(1, min(int(max_depth), 20))
    except (TypeError, ValueError):
        depth = 8
    result = build_map(path, depth)
    nodes = result["nodes"]
    total_kb = sum(n.get("size_kb") or 0 for n in nodes.values())
    kinds: dict[str, int] = {}
    for edge in result["edges"]:
        kinds[edge["kind"]] = kinds.get(edge["kind"], 0) + 1
    missing = [n["path"] for n in nodes.values() if n.get("missing")]
    plain = (f"{os.path.basename(path)} pulls in {len(nodes) - 1} other file(s) ("
             + ", ".join(f"{count} {kind} link(s)" for kind, count in sorted(kinds.items())) +
             (f"), {total_kb / 1024:.1f} MB in all." if total_kb >= 1024 else f"), {total_kb:.1f} KB in all.")
             if len(nodes) > 1 else
             f"{os.path.basename(path)} pulls in no other files.")
    if missing:
        plain += f" {len(missing)} file(s) MISSING."
    if result["findings"] and not missing:
        plain += f" {len(result['findings'])} thing(s) to check."
    if len(nodes) >= MAX_FILES:
        plain += f" Stopped at {MAX_FILES} files."
    answer: dict[str, Any] = {"ok": True, "plain": plain, "files": len(nodes), "links": kinds,
                              "total_mb": round(total_kb / 1024, 2), "findings": result["findings"][:30],
                              "missing": missing[:30], "online_files": result["remote"][:20],
                              "units_fixed_by_unitsResolve": len(result["units_fixed"]),
                              "tree": _tree_text(result)}
    if dry_run is not False:
        return {**answer, "dry_run": True, "written": False,
                "next_step": "asset_map(path=..., dry_run=False) writes the HTML drawing."}
    if out_html is None:
        root = Path(__file__).resolve().parents[3] / "asset_maps"
        out = root / f"{Path(path).stem}_map.html"
    else:
        out = Path(str(out_html))
    if out.suffix.lower() not in (".html", ".htm"):
        return {**answer, "ok": False, "error": "out_html must end in .html"}
    if out.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = out.with_name(f"{out.stem}_{stamp}{out.suffix}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_page(result, os.path.abspath(path)), encoding="utf-8")
    return {**answer, "dry_run": False, "written": True, "html": str(out),
            "next_step": "Open the HTML file in a browser (it prints well in black and white)."}
