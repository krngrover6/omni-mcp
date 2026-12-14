"""prim_compare: two prims side by side; scene_outline: a readable tree of the scene written to a Markdown file.

prim_compare(a, b): every resolved value that differs between two prims (attributes, relationships such as the
    material binding, type, kind, variant selections, arcs, applied APIs), with the layer that wins for each side.
    Optionally walks matching children too (a/Wheel vs b/Wheel). Answers "why does this copy look different?".
scene_outline(root, depth): the hierarchy as an indented list with type, kind, instance / payload / reference
    markers, variant selections and child counts; long runs of similar children are folded ("... 54 more
    MetalFencing_A2"). Writes scene_outlines/<file>_outline.md (write=False = text only). Good for notes and
    handing a scene over to a colleague.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

try:
    from pxr import Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Usd = UsdGeom = UsdShade = None

WORKSPACE = Path(__file__).resolve().parents[3]
SKIP_ATTRS = {"extent"}  # follows the geometry; differences are shown through the geometry itself


def _short(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    text = str(value)
    return text if len(text) <= 70 else text[:67] + "..."


def _winner(prop: Any) -> str | None:
    stack = prop.GetPropertyStack(Usd.TimeCode.Default())
    if not stack:
        return None
    layer = stack[0].layer
    return os.path.basename(layer.realPath or layer.identifier)


def _facts(prim: Any) -> dict[str, Any]:
    mat, _r = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    q = prim.GetPrimIndex() if hasattr(prim, "GetPrimIndex") else None
    arcs = []
    if q is not None:
        for node in q.rootNode.children:
            arcs.append(f"{str(node.arcType).rsplit('.', 1)[-1].replace('ArcType', '').lower()} "
                        f"{os.path.basename(node.layerStack.identifier.rootLayer.realPath or '') or '(this file)'}")
    return {"type": str(prim.GetTypeName()), "kind": Usd.ModelAPI(prim).GetKind() or "",
            "active": prim.IsActive(), "instanceable": prim.IsInstanceable(),
            "material": str(mat.GetPath()) if mat else "",
            "apis": " ".join(sorted(prim.GetAppliedSchemas())),
            "variants": {n: prim.GetVariantSet(n).GetVariantSelection()
                         for n in prim.GetVariantSets().GetNames()},
            "arcs": arcs}


def _rel(value: Any, root: str) -> Any:
    """A path inside the compared copy, written relative to it (<self>/Looks/Red), so two copies that each use
    their OWN material compare as equal."""
    if isinstance(value, str) and root and value.startswith(root):
        return "<self>" + value[len(root):]
    return value


def _diff_one(a: Any, b: Any, time: Any, root_a: str = "", root_b: str = "", top: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    fa, fb = _facts(a), _facts(b)
    fa["material"], fb["material"] = _rel(fa["material"], root_a), _rel(fb["material"], root_b)
    if not top:
        fa.pop("arcs"), fb.pop("arcs")  # children inherit the top's arcs; shown once at the top
    for key in fa:
        if fa[key] != fb[key]:
            rows.append({"what": key, "a": _short(fa[key]), "b": _short(fb[key])})
    names = sorted(set(a.GetPropertyNames()) | set(b.GetPropertyNames()))
    for name in names:
        if name in SKIP_ATTRS:
            continue
        pa, pb = a.GetProperty(name), b.GetProperty(name)
        if pa and isinstance(pa, Usd.Relationship) or pb and isinstance(pb, Usd.Relationship):
            ta = [str(t) for t in pa.GetTargets()] if pa else None
            tb = [str(t) for t in pb.GetTargets()] if pb else None
            # targets inside each prim are expected to differ by prefix: compare relative to the prim
            rel_a = [_rel(t, root_a or str(a.GetPath())) for t in ta] if ta else ta
            rel_b = [_rel(t, root_b or str(b.GetPath())) for t in tb] if tb else tb
            if rel_a != rel_b:
                rows.append({"what": name, "a": rel_a, "b": rel_b,
                             "a_from": _winner(pa) if pa else None, "b_from": _winner(pb) if pb else None})
            continue
        va = pa.Get(time) if pa else None
        vb = pb.Get(time) if pb else None
        if va is None and vb is None:
            continue
        if va != vb:
            row = {"what": name, "a": _short(va), "b": _short(vb)}
            if pa and pa.HasAuthoredValue():
                row["a_from"] = _winner(pa)
            if pb and pb.HasAuthoredValue():
                row["b_from"] = _winner(pb)
            rows.append(row)
    return rows


def prim_compare(stage: Any, a: Any, b: Any, children: Any = True, limit: Any = 80) -> dict[str, Any]:
    """Compare two prims (e.g. two wheels or two copies of a machine): every resolved value that differs, plus
    type/kind/material/variants/arcs/APIs, and which layer wins on each side. children=True also compares
    children with the same relative path (a/Rim vs b/Rim). World position is ignored for the top pair (they are
    expected to stand in different places). Read-only."""
    pa, pb = stage.GetPrimAtPath(str(a)), stage.GetPrimAtPath(str(b))
    if not pa or not pb:
        return {"ok": False, "error": f"No prim at {a if not pa else b!r}"}
    time = Usd.TimeCode.Default()
    out_rows = []
    ra, rb = str(pa.GetPath()), str(pb.GetPath())
    first = _diff_one(pa, pb, time, ra, rb)
    top = [r for r in first if not r["what"].startswith("xformOp")]
    moved = any(r["what"].startswith("xformOp") for r in first)
    for r in top:
        out_rows.append({"prim": ".", **r})
    only_a, only_b = [], []
    if children:
        rel_a = {str(p.GetPath())[len(str(pa.GetPath())):]: p for p in Usd.PrimRange(pa, Usd.TraverseInstanceProxies())
                 if p != pa}
        rel_b = {str(p.GetPath())[len(str(pb.GetPath())):]: p for p in Usd.PrimRange(pb, Usd.TraverseInstanceProxies())
                 if p != pb}
        only_a = sorted(set(rel_a) - set(rel_b))
        only_b = sorted(set(rel_b) - set(rel_a))
        for rel in sorted(set(rel_a) & set(rel_b)):
            for r in _diff_one(rel_a[rel], rel_b[rel], time, ra, rb, top=False):
                out_rows.append({"prim": rel, **r})
                if len(out_rows) >= 2000:
                    break
    lim = max(1, int(limit))
    same = not out_rows and not only_a and not only_b
    return {"ok": True, "read_only": True, "a": str(pa.GetPath()), "b": str(pb.GetPath()),
            "differences": out_rows[:lim], "difference_count": len(out_rows),
            "only_in_a": only_a[:20], "only_in_b": only_b[:20],
            "top_transforms_differ": moved,
            "plain": ("They are the same (apart from where they stand)." if same and moved else
                      "They are the same." if same else
                      f"{len(out_rows)} difference(s)"
                      + (f", {len(only_a)} child prim(s) only in a" if only_a else "")
                      + (f", {len(only_b)} only in b" if only_b else "") + "."),
            "words": "'from' = the layer whose value wins for that side (the file to edit if you want to change "
                     "it)."}


def _label(prim: Any) -> str:
    bits = [prim.GetName() or "/"]
    t = str(prim.GetTypeName())
    if t:
        bits.append(f"({t})")
    kind = Usd.ModelAPI(prim).GetKind()
    if kind:
        bits.append(f"[{kind}]")
    if prim.IsInstance():
        bits.append("{instance}")
    if prim.HasAuthoredPayloads():
        bits.append("{payload" + ("" if prim.IsLoaded() else ", unloaded") + "}")
    if prim.HasAuthoredReferences():
        bits.append("{reference}")
    sel = {n: prim.GetVariantSet(n).GetVariantSelection() for n in prim.GetVariantSets().GetNames()}
    if sel:
        bits.append("variants " + ", ".join(f"{k}={v}" for k, v in sel.items()))
    if not prim.IsActive():
        bits.append("(inactive)")
    elif prim.IsA(UsdGeom.Imageable) and UsdGeom.Imageable(prim).GetVisibilityAttr().Get() == "invisible":
        bits.append("(hidden)")
    return " ".join(bits)


def _stem(name: str) -> str:
    return re.sub(r"[_\d]+$", "", name) or name


def scene_outline(stage: Any, root_path: Any = None, depth: Any = 4, fold_after: Any = 3,
                  write: Any = True, out_name: Any = None) -> dict[str, Any]:
    """Readable tree of the scene (default: from the defaultPrim, 4 levels): name (type) [kind] {instance /
    payload / reference} variants, hidden/inactive marks, and folded runs of look-alike children. Writes
    scene_outlines/<file>_outline.md (write=False = text only). Read-only on the scene."""
    start = (stage.GetPrimAtPath(root_path) if isinstance(root_path, str)
             else stage.GetDefaultPrim() or stage.GetPseudoRoot())
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    max_depth = max(1, int(depth))
    fold = max(1, int(fold_after))
    lines: list[str] = []
    counts = {"prims": 0, "folded": 0}

    def walk(prim: Any, level: int) -> None:
        counts["prims"] += 1
        kids = list(prim.GetChildren())
        tail = f"  - {len(kids)} children" if kids and level >= max_depth else ""
        lines.append("  " * level + "- " + _label(prim) + tail)
        if level >= max_depth:
            return
        groups: dict[str, list[Any]] = {}
        for kid in kids:
            groups.setdefault(_stem(kid.GetName()) + "|" + str(kid.GetTypeName()), []).append(kid)
        for _key, members in groups.items():
            for kid in members[:fold]:
                walk(kid, level + 1)
            if len(members) > fold:
                counts["folded"] += len(members) - fold
                lines.append("  " * (level + 1) + f"- ... {len(members) - fold} more like "
                             f"{members[0].GetName()} ({members[0].GetTypeName() or 'typeless'})")

    walk(start, 0)
    root = stage.GetRootLayer()
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    header = [f"# Outline of {os.path.basename(root.realPath or root.identifier)}",
              f"Units: {mpu} m per unit, up axis {UsdGeom.GetStageUpAxis(stage)}, defaultPrim "
              f"{root.defaultPrim or 'none'}. Shown from {start.GetPath()} to depth {max_depth}.",
              "Marks: (Type) [kind] {instance}{payload}{reference}, variants name=choice, (hidden), (inactive).", ""]
    text = "\n".join(header + lines) + "\n"
    out: dict[str, Any] = {"ok": True, "read_only": True, "root": str(start.GetPath()), "lines": len(lines),
                           "prims_listed": counts["prims"], "folded": counts["folded"],
                           "preview": "\n".join(lines[:40])}
    if write is not False:
        folder = WORKSPACE / "scene_outlines"
        folder.mkdir(exist_ok=True)
        stem = str(out_name or os.path.splitext(os.path.basename(root.realPath or "scene"))[0] or "scene")
        path = folder / ("".join(c if c.isalnum() or c in "-_" else "_" for c in stem) + "_outline.md")
        path.write_text(text, encoding="utf-8")
        out["file"] = str(path)
    out["plain"] = (f"{counts['prims']} prim(s) listed, {counts['folded']} look-alike(s) folded"
                    + (f"; saved to {out['file']}" if "file" in out else "") + ".")
    return out
