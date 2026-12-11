"""Measuring and clash checking for any scene (Composer or Isaac Sim), read-only.

scene_measure(a, b=None): the size of one prim, or the distance between two: centre-to-centre, the gap between
their boxes along each world axis (negative = they overlap that much), the closest box-to-box gap, all in stage
units, mm and m. Like Composer's Measure tool, but as numbers you can paste in a report.

scene_clash_check(root, min_gap, level): which parts overlap (or sit closer than min_gap): every pair of world
bounding boxes, worst overlap first. For component-level pairs it then looks at the meshes inside both parts: if
no mesh box of one touches a mesh box of the other, the pair is downgraded to "boxes only" (an L-shaped part's box
covers empty space). Box-based on purpose: fast on big scenes; it says "possible clash", never "they collide".
Isaac use: parts that overlap at Play are pushed apart by physics ("explode").
"""
from __future__ import annotations

import math
from typing import Any

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover
    Gf = Usd = UsdGeom = UsdPhysics = None

MAX_ITEMS = 6000
MAX_REPORT = 60


def _cache() -> Any:
    return UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render],
                             useExtentsHint=True)


def _units(stage: Any) -> tuple[float, str]:
    mpu = UsdGeom.GetStageMetersPerUnit(stage)
    name = {1.0: "m", 0.01: "cm", 0.001: "mm"}.get(round(mpu, 6), f"x{mpu} m")
    return mpu, name


def _fmt(value: float, mpu: float, unit: str) -> dict[str, float | str]:
    return {"units": round(value, 4), "unit": unit, "mm": round(value * mpu * 1000, 2), "m": round(value * mpu, 5)}


def _box(cache: Any, prim: Any) -> Any:
    rng = cache.ComputeWorldBound(prim).ComputeAlignedRange()
    return None if rng.IsEmpty() else rng


def scene_measure(stage: Any, a: str, b: Any = None) -> dict[str, Any]:
    """Size of prim a (world box), or a vs b: centre distance, per-axis gap (negative = overlap) and the closest
    gap between their boxes, in stage units + mm + m. Read-only."""
    if not isinstance(a, str) or not stage.GetPrimAtPath(a):
        return {"ok": False, "error": f"No prim at {a!r}"}
    if b is not None and (not isinstance(b, str) or not stage.GetPrimAtPath(b)):
        return {"ok": False, "error": f"No prim at {b!r}"}
    mpu, unit = _units(stage)
    cache = _cache()
    ba = _box(cache, stage.GetPrimAtPath(a))
    if ba is None:
        return {"ok": False, "error": f"{a} has no geometry to measure (empty box)"}
    up = UsdGeom.GetStageUpAxis(stage)
    size = ba.GetSize()
    out: dict[str, Any] = {"ok": True, "read_only": True, "stage_units": unit, "up_axis": up, "a": a,
                           "a_size": {ax: _fmt(size[i], mpu, unit) for i, ax in enumerate("xyz")},
                           "a_box": [list(map(lambda v: round(v, 4), ba.GetMin())),
                                     list(map(lambda v: round(v, 4), ba.GetMax()))]}
    if b is None:
        out["plain"] = (f"{a.rsplit('/', 1)[-1]} is " + " x ".join(f"{size[i] * mpu:.3f}" for i in range(3))
                        + f" m (x, y, z; {up} is up).")
        return out
    bb = _box(cache, stage.GetPrimAtPath(b))
    if bb is None:
        return {"ok": False, "error": f"{b} has no geometry to measure (empty box)"}
    ca, cb = ba.GetMidpoint(), bb.GetMidpoint()
    centre = (cb - ca).GetLength()
    gaps = {}
    sq = 0.0
    for i, ax in enumerate("xyz"):
        g = max(bb.GetMin()[i] - ba.GetMax()[i], ba.GetMin()[i] - bb.GetMax()[i])
        gaps[ax] = _fmt(g, mpu, unit)
        if g > 0:
            sq += g * g
    overlap = all(gaps[ax]["units"] < 0 for ax in "xyz")
    closest = math.sqrt(sq)
    out.update({"b": b, "b_size": {ax: _fmt(bb.GetSize()[i], mpu, unit) for i, ax in enumerate("xyz")},
                "centre_distance": _fmt(centre, mpu, unit), "gap_per_axis": gaps,
                "closest_box_gap": _fmt(closest, mpu, unit), "boxes_overlap": overlap})
    if overlap:
        depth = min(-gaps[ax]["units"] for ax in "xyz")
        out["plain"] = (f"The boxes overlap (by at least {depth * mpu * 1000:.1f} mm on the shallowest axis): "
                        "possible clash. Boxes are rough for curved or L-shaped parts; check in the viewport.")
    else:
        out["plain"] = (f"Closest gap between the boxes: {closest * mpu * 1000:.1f} mm; centres "
                        f"{centre * mpu:.3f} m apart.")
    return out


def _items(stage: Any, start: Any, level: str) -> tuple[list[Any], str]:
    comps, meshes = [], []
    if level in ("auto", "children"):
        # the parts you placed: the children of the root (a lone /World is stepped into). CL6_Line_My -> its 7
        # machines (seen 2026-12-11: machine roots carry no kind, so "components" found 568 CAD parts inside N_05).
        # only children that hold geometry count (a /Render scope or a light is not a part)
        def geo_kids(p: Any) -> list[Any]:
            return [c for c in p.GetFilteredChildren(Usd.TraverseInstanceProxies()) if _has_geometry(c)]
        top = start
        kids = geo_kids(top)
        while len(kids) == 1:
            top = kids[0]
            kids = geo_kids(top)
        if level == "children" or 2 <= len(kids) <= MAX_ITEMS:
            return kids[:MAX_ITEMS], f"children of {top.GetPath()}"
    if level == "colliders":
        cols = [p for p in Usd.PrimRange(start, Usd.TraverseInstanceProxies())
                if p.HasAPI(UsdPhysics.CollisionAPI) and _collision_on(p)]
        return cols[:MAX_ITEMS], "colliders"
    if level == "component":
        # Only the model hierarchy's components, and stop at each (Guide 19 ch. 9). CAD files often mark parts
        # INSIDE a component as components too (seen 2026-12-11: 568 "components" inside N_05): those are parts.
        it = iter(Usd.PrimRange(start, Usd.TraverseInstanceProxies()))
        for prim in it:
            if Usd.ModelAPI(prim).IsKind("component"):
                comps.append(prim)
                it.PruneChildren()
    for prim in Usd.PrimRange(start, Usd.TraverseInstanceProxies()):
        if prim.IsA(UsdGeom.Gprim):
            meshes.append(prim)
        if len(meshes) > MAX_ITEMS * 4:
            break
    if level == "component" and comps:
        return comps[:MAX_ITEMS], "component"
    return meshes[:MAX_ITEMS], "geometry"


def _has_geometry(prim: Any) -> bool:
    for p in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
        if p.IsA(UsdGeom.Gprim) or p.IsA(UsdGeom.PointInstancer):
            return True
    return False


def _collision_on(prim: Any) -> bool:
    attr = UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr()
    return attr.Get() is not False


def _body(prim: Any) -> Any:
    """The rigid body a collider moves with (closest ancestor with RigidBodyAPI), or None = static."""
    p = prim
    while p and not p.IsPseudoRoot():
        if p.HasAPI(UsdPhysics.RigidBodyAPI):
            return p
        p = p.GetParent()
    return None


def _physics_exclusions(stage: Any) -> tuple[set, set, str]:
    """Body pairs PhysX never collides: joined by a joint, or listed in FilteredPairsAPI; plus articulation roots
    whose self-collision is off (their links never collide with each other)."""
    def body_of(path: Any) -> Any:
        prim = stage.GetPrimAtPath(path)
        return (_body(prim) or prim).GetPath() if prim else path
    pairs, no_self = set(), set()
    for prim in stage.TraverseAll():
        if prim.IsA(UsdPhysics.Joint):
            j = UsdPhysics.Joint(prim)
            a, b = j.GetBody0Rel().GetTargets(), j.GetBody1Rel().GetTargets()
            if a and b and j.GetCollisionEnabledAttr().Get() is not True:
                pairs.add(frozenset((body_of(a[0]), body_of(b[0]))))
        if prim.HasAPI(UsdPhysics.FilteredPairsAPI):
            me = body_of(prim.GetPath())
            for other in UsdPhysics.FilteredPairsAPI(prim).GetFilteredPairsRel().GetTargets():
                pairs.add(frozenset((me, body_of(other))))
        if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
            attr = prim.GetAttribute("physxArticulation:enabledSelfCollisions")
            if attr and attr.Get() is False:
                no_self.add(prim.GetPath())
    return pairs, no_self, f"{len(pairs)} joined/filtered body pair(s), {len(no_self)} articulation(s) without self-collision"


def _related(p: Any, q: Any) -> bool:
    return p.GetPath().HasPrefix(q.GetPath()) or q.GetPath().HasPrefix(p.GetPath())


def scene_clash_check(stage: Any, root_path: Any = None, min_gap: Any = 0.0, level: Any = "auto",
                      ignore: Any = None) -> dict[str, Any]:
    """Possible clashes: pairs of parts whose world boxes overlap, or are closer than min_gap (stage units), worst
    first. level: auto (= children: the parts directly under root_path; a lone /World is stepped into) |
    children | component (model-hierarchy components, stopping at each) | geometry (every shape) | colliders
    (Isaac: collision shapes only; static-static and same-body pairs skipped = what explodes at Play). ignore: path
    prefixes to skip (e.g. a floor: ["/World/Floor"]). Component pairs are re-checked mesh by mesh. Read-only."""
    # no root given: start at the file's defaultPrim (the asset's own top), not at "/" (which also holds /Render etc.)
    start = (stage.GetPrimAtPath(root_path) if isinstance(root_path, str)
             else stage.GetDefaultPrim() or stage.GetPseudoRoot())
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    if level not in ("auto", "children", "component", "geometry", "colliders"):
        return {"ok": False, "error": "level must be auto, children, component, geometry or colliders"}
    try:
        gap = float(min_gap or 0.0)
    except (TypeError, ValueError):
        return {"ok": False, "error": "min_gap must be a number (stage units)"}
    skip = [ignore] if isinstance(ignore, str) else list(ignore or [])
    mpu, unit = _units(stage)
    cache = _cache()
    items, used = _items(stage, start, level)
    boxes = []
    for prim in items:
        if any(str(prim.GetPath()).startswith(s) for s in skip):
            continue
        rng = _box(cache, prim)
        if rng is not None:
            boxes.append((prim, rng))
    excluded, no_self, excl_note = (_physics_exclusions(stage) if used == "colliders" else (set(), set(), ""))
    # sweep and prune on x: sort by min x, compare only boxes whose x ranges meet
    boxes.sort(key=lambda t: t[1].GetMin()[0])
    pairs = []
    active: list[tuple[Any, Any]] = []
    for prim, rng in boxes:
        lo = rng.GetMin()[0] - gap
        active = [(p, r) for p, r in active if r.GetMax()[0] >= lo]
        for p, r in active:
            if _related(p, prim):
                continue
            if used == "colliders":
                bp, bq = _body(p), _body(prim)
                if bp is None and bq is None or (bp is not None and bp == bq):
                    continue  # static vs static, or two shapes of one body: physics does not push these apart
                if frozenset(((bp or p).GetPath(), (bq or prim).GetPath())) in excluded:
                    continue  # joined by a joint or a filtered pair: never collide
                if bp is not None and bq is not None and any(
                        bp.GetPath().HasPrefix(r) and bq.GetPath().HasPrefix(r) for r in no_self):
                    continue  # links of one articulation with self-collision off
            pen = [min(r.GetMax()[i], rng.GetMax()[i]) - max(r.GetMin()[i], rng.GetMin()[i]) for i in range(3)]
            if all(v > -gap for v in pen):
                pairs.append((min(pen), p, prim, pen))
        active.append((prim, rng))
    pairs.sort(key=lambda t: -t[0])
    rows = []
    for depth, p, q, pen in pairs[:MAX_REPORT]:
        kind = "overlap" if depth > 0 else "too close"
        row = {"a": str(p.GetPath()), "b": str(q.GetPath()), "result": kind,
               "depth" if depth > 0 else "gap": _fmt(abs(depth), mpu, unit)}
        if used not in ("geometry", "colliders") and depth > 0:
            row["meshes_touch"] = _mesh_pairs_touch(cache, p, q)
            if not row["meshes_touch"]:
                row["result"] = "boxes only (no mesh boxes meet: likely empty space in an L-shaped box)"
        rows.append(row)
    real = sum(1 for r in rows if r["result"] == "overlap")
    groups: dict[str, int] = {}
    for depth, p, q, _pen in pairs:
        if depth > 0:
            key = " x ".join(sorted({str(p.GetPath().GetParentPath()), str(q.GetPath().GetParentPath())}))
            groups[key] = groups.get(key, 0) + 1
    out = {"ok": True, "read_only": True, "level": used, "parts_checked": len(boxes), "stage_units": unit,
           "pairs_found": len(pairs), "overlaps": sum(1 for d, *_ in pairs if d > 0), "shown": len(rows),
           "clashes": rows,
           "overlaps_by_group": dict(sorted(groups.items(), key=lambda kv: -kv[1])[:15]),
           "plain": (f"Checked {len(boxes)} {used} part(s): {real} likely overlap(s) in the first {len(rows)}."
                     if pairs else f"Checked {len(boxes)} {used} part(s): no boxes overlap"
                     + (f" or come closer than {gap} {unit}." if gap else ".")),
           "note": "Box-based: a 'possible clash', not proof. Floors and walls touch everything: pass them in "
                   "ignore. In Isaac Sim, overlapping colliders are pushed apart at Play."}
    if used == "colliders":
        out["skipped_by_physics_rules"] = excl_note
    if len(items) >= MAX_ITEMS:
        out["warning"] = f"only the first {MAX_ITEMS} parts were checked: pass a smaller root_path"
    return out


def _mesh_pairs_touch(cache: Any, p: Any, q: Any, cap: int = 400) -> bool:
    def boxes(prim: Any) -> list[Any]:
        out = []
        for c in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
            if c.IsA(UsdGeom.Gprim):
                r = _box(cache, c)
                if r is not None:
                    out.append(r)
                if len(out) >= cap:
                    break
        return out
    bp, bq = boxes(p), boxes(q)
    for r in bp:
        for s in bq:
            if all(min(r.GetMax()[i], s.GetMax()[i]) > max(r.GetMin()[i], s.GetMin()[i]) for i in range(3)):
                return True
    return False


WORKSPACE = __import__("pathlib").Path(__file__).resolve().parents[3]


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def scene_floor_plan(stage: Any, root_path: Any = None, out_name: Any = None, min_aisle: Any = None,
                     write: Any = True) -> dict[str, Any]:
    """Top-down plan of the parts under root_path (default: defaultPrim's children): each part's footprint, size,
    nearest neighbour gap, aisles narrower than min_aisle (stage units; default 1 m), and parts that float above
    or sink below the floor. Writes a black-and-white SVG to floor_plans/<name>.svg (write=False = numbers only).
    Read-only on the scene."""
    start = (stage.GetPrimAtPath(root_path) if isinstance(root_path, str)
             else stage.GetDefaultPrim() or stage.GetPseudoRoot())
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    mpu, unit = _units(stage)
    items, used = _items(stage, start, "children")
    cache = _cache()
    up = UsdGeom.GetStageUpAxis(stage)
    ui = 2 if up == "Z" else 1
    pa, pb = (0, 1) if up == "Z" else (0, 2)
    aisle = float(min_aisle) if min_aisle is not None else 1.0 / mpu
    parts = []
    for prim in items:
        r = _box(cache, prim)
        if r is not None:
            parts.append({"path": str(prim.GetPath()), "name": prim.GetName(), "min": r.GetMin(), "max": r.GetMax()})
    if not parts:
        return {"ok": False, "error": f"No geometry under {start.GetPath()}"}
    floor = min(p["min"][ui] for p in parts)
    rows, narrow = [], []
    for i, p in enumerate(parts):
        best, who = None, None
        for j, q in enumerate(parts):
            if i == j:
                continue
            ga = max(q["min"][pa] - p["max"][pa], p["min"][pa] - q["max"][pa])
            gb = max(q["min"][pb] - p["max"][pb], p["min"][pb] - q["max"][pb])
            gap = math.hypot(max(ga, 0), max(gb, 0)) if (ga > 0 or gb > 0) else -min(-ga, -gb)
            if best is None or gap < best:
                best, who = gap, q["name"]
        row = {"part": p["name"], "path": p["path"],
               "footprint_m": [round((p["max"][pa] - p["min"][pa]) * mpu, 3),
                               round((p["max"][pb] - p["min"][pb]) * mpu, 3)],
               "height_m": round((p["max"][ui] - p["min"][ui]) * mpu, 3),
               "bottom_above_floor_mm": round((p["min"][ui] - floor) * mpu * 1000, 1)}
        if best is not None:
            row.update({"nearest": who, "gap_mm": round(best * mpu * 1000, 1)})
            if 0.05 / mpu < best < aisle:  # touching parts (under 5 cm) are joined, not an aisle
                narrow.append(f"{p['name']} - {who}: {best * mpu:.2f} m")
        rows.append(row)
    floating = [f"{r['part']} ({r['bottom_above_floor_mm']} mm up)" for r in rows
                if r["bottom_above_floor_mm"] > 5 and r["height_m"] > 0.05]
    overlapping = sorted({" / ".join(sorted((r["part"], r["nearest"]))) for r in rows if r.get("gap_mm", 1) < 0})
    out: dict[str, Any] = {"ok": True, "read_only": True, "root": str(start.GetPath()), "parts": len(rows),
                           "up_axis": up, "stage_units": unit, "floor_height_m": round(floor * mpu, 4),
                           "table": rows[:80], "narrow_aisles": sorted(set(narrow))[:30],
                           "floating": floating[:30], "overlapping_footprints": overlapping[:30]}
    lo_a = min(p["min"][pa] for p in parts)
    hi_a = max(p["max"][pa] for p in parts)
    lo_b = min(p["min"][pb] for p in parts)
    hi_b = max(p["max"][pb] for p in parts)
    out["overall_m"] = [round((hi_a - lo_a) * mpu, 3), round((hi_b - lo_b) * mpu, 3)]
    if write is not False:
        scale = 900.0 / max(hi_a - lo_a, hi_b - lo_b, 1e-9)  # longest side = 900 px
        width = max((hi_a - lo_a) * scale, 560.0)  # room for the title on a long thin line
        height = max((hi_b - lo_b) * scale, 120.0)
        pad = 40
        ax_a, ax_b = "XYZ"[pa], "XYZ"[pb]
        svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width + 2 * pad:.0f} {height + 2 * pad + 30:.0f}"'
               ' font-family="Arial" font-size="11">',
               f'<text x="{pad}" y="20" font-size="14" font-weight="700">{_esc(str(start.GetPath()))}: top view '
               f'({ax_a} right, {ax_b} up), {out["overall_m"][0]} x {out["overall_m"][1]} m</text>']
        for k, p in enumerate(parts):
            x = pad + (p["min"][pa] - lo_a) * scale
            w = max((p["max"][pa] - p["min"][pa]) * scale, 1)
            h = max((p["max"][pb] - p["min"][pb]) * scale, 1)
            y = pad + 30 + (hi_b - p["max"][pb]) * scale  # screen y grows down, plan axis grows up
            dash = ' stroke-dasharray="4 3"' if rows[k]["part"] in " ".join(floating) else ""
            svg.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" '
                       f'stroke="#000" stroke-width="1.2"{dash}/>')
            if w > 30 and h > 14:
                svg.append(f'<text x="{x + 3:.1f}" y="{y + 12:.1f}">{_esc(p["name"][:max(3, int(w / 6.5))])}</text>')
            else:
                svg.append(f'<text x="{x + w + 2:.1f}" y="{y + 9:.1f}" font-size="9">{k + 1}</text>')
        bar = 1.0 / mpu * scale  # 1 m scale bar
        while bar > width / 3:
            bar /= 10
        svg.append(f'<line x1="{pad}" y1="{height + pad + 45:.0f}" x2="{pad + bar:.0f}" y2="{height + pad + 45:.0f}" '
                   'stroke="#000" stroke-width="3"/>')
        svg.append(f'<text x="{pad + bar + 6:.0f}" y="{height + pad + 49:.0f}">'
                   f'{bar / scale * mpu:g} m (dashed = floats above the floor)</text></svg>')
        folder = WORKSPACE / "floor_plans"
        folder.mkdir(exist_ok=True)
        stem = str(out_name or (stage.GetRootLayer().GetDisplayName().rsplit(".", 1)[0] or "scene")) + "_plan"
        path = folder / f"{''.join(c if c.isalnum() or c in '-_' else '_' for c in stem)}.svg"
        path.write_text("\n".join(svg), encoding="utf-8")
        out["svg"] = str(path)
    bits = [f"{len(rows)} part(s) in {out['overall_m'][0]} x {out['overall_m'][1]} m"]
    if overlapping:
        bits.append(f"{len(overlapping)} footprint overlap(s)")
    if narrow:
        bits.append(f"{len(set(narrow))} gap(s) under {aisle * mpu:g} m")
    if floating:
        bits.append(f"{len(floating)} floating part(s)")
    out["plain"] = "; ".join(bits) + "."
    return out
