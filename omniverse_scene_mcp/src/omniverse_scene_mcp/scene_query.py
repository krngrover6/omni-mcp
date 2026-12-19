"""scene_query: find prims with simple conditions; collection_report: every USD collection and who is in it.

scene_query(where="type == Mesh and points > 100000") answers questions the Stage panel's search cannot: "which
meshes are heavy", "which parts have no material", "which prims carry a bmw: attribute", "what did the
lighting layer write". No code is run: the text is split on " and " into clauses of field, operator, value.

Fields:  type, name, path, kind, purpose, active, visible (computed, parents included), instance (instanceable
         top prim), proxy (inside an instance), points, faces, children, material (bound material path, "" = none),
         layer (file name of any layer that writes this prim), api (applied API schema names),
         attr:<name> (resolved value at the default time), has:<attribute or namespace prefix> (exists)
Ops:     == != > >= < <= contains startswith endswith exists missing
Values:  numbers, true/false, or text (quotes optional).
"""
from __future__ import annotations

import os
import re
from typing import Any

try:
    from pxr import Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Usd = UsdGeom = UsdShade = None

OPS = ("==", "!=", ">=", "<=", ">", "<", " contains ", " startswith ", " endswith ", " exists", " missing")
FIELDS = ("type", "name", "path", "kind", "purpose", "active", "visible", "instance", "proxy", "points", "faces",
          "children", "material", "layer", "api")
MAX_SCAN = 400000


def _parse(where: str) -> list[tuple[str, str, Any]]:
    clauses = []
    for raw in re.split(r"\s+and\s+", where.strip(), flags=re.I):
        raw = raw.strip()
        if not raw:
            continue
        if re.fullmatch(r"(has|attr):\S+", raw, flags=re.I):
            clauses.append((raw, "exists", None))  # 'has:bmw:' alone = it exists
            continue
        for op in OPS:
            idx = raw.find(op) if op.strip() in ("exists", "missing") else raw.find(op)
            if op.strip() in ("exists", "missing"):
                if raw.endswith(op.strip()) and raw[:-len(op.strip())].strip():
                    clauses.append((raw[:-len(op.strip())].strip(), op.strip(), None))
                    break
                continue
            if idx > 0:
                field, value = raw[:idx].strip(), raw[idx + len(op):].strip().strip("'\"")
                if value == "" and raw[idx + len(op):].strip() == "":
                    raise ValueError(f"{raw!r} has no value after {op.strip()!r} (use \"\" quotes for empty text)")
                clauses.append((field, op.strip(), _value(value)))
                break
        else:
            raise ValueError(f"cannot read {raw!r}: use field op value, e.g. 'type == Mesh'")
    for field, _op, _v in clauses:
        f = field.lower()
        if not (f in FIELDS or f.startswith("attr:") or f.startswith("has:")):
            raise ValueError(f"unknown field {field!r}; fields: {', '.join(FIELDS)}, attr:<name>, has:<name>")
    return clauses


def _value(text: str) -> Any:
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


class _Prim:
    """Lazy field reader for one prim (only computes what the clauses ask for)."""

    def __init__(self, prim: Any, ctx: dict[str, Any]) -> None:
        self.p = prim
        self.ctx = ctx
        self.cache: dict[str, Any] = {}

    def get(self, field: str) -> Any:
        key = field.lower() if not field.lower().startswith(("attr:", "has:")) else field
        if key in self.cache:
            return self.cache[key]
        p = self.p
        if key == "type":
            v = str(p.GetTypeName())
        elif key == "name":
            v = p.GetName()
        elif key == "path":
            v = str(p.GetPath())
        elif key == "kind":
            v = Usd.ModelAPI(p).GetKind() or ""
        elif key == "purpose":
            v = str(UsdGeom.Imageable(p).ComputePurpose()) if p.IsA(UsdGeom.Imageable) else ""
        elif key == "active":
            v = p.IsActive()
        elif key == "visible":
            v = (p.IsA(UsdGeom.Imageable)
                 and UsdGeom.Imageable(p).ComputeVisibility(Usd.TimeCode.Default()) != UsdGeom.Tokens.invisible)
        elif key == "instance":
            v = p.IsInstance()
        elif key == "proxy":
            v = p.IsInstanceProxy()
        elif key == "points":
            a = UsdGeom.PointBased(p).GetPointsAttr() if p.IsA(UsdGeom.PointBased) else None
            pts = a.Get() if a else None
            v = len(pts) if pts is not None else 0
        elif key == "faces":
            a = UsdGeom.Mesh(p).GetFaceVertexCountsAttr() if p.IsA(UsdGeom.Mesh) else None
            fc = a.Get() if a else None
            v = len(fc) if fc is not None else 0
        elif key == "children":
            v = len(p.GetChildren())
        elif key == "material":
            mat, _rel = UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()
            v = str(mat.GetPath()) if mat else ""
            if not v and p.IsA(UsdGeom.Mesh):
                # painted face by face: the mesh itself has no material but its GeomSubsets do
                for sub in UsdGeom.Subset.GetAllGeomSubsets(UsdGeom.Imageable(p)):
                    smat, _r = UsdShade.MaterialBindingAPI(sub.GetPrim()).ComputeBoundMaterial()
                    if smat:
                        v = "(per face, via GeomSubsets)"
                        break
        elif key == "layer":
            v = " ".join(sorted({os.path.basename(s.layer.realPath or s.layer.identifier) for s in p.GetPrimStack()}))
        elif key == "api":
            v = " ".join(p.GetAppliedSchemas())
        elif key.startswith("attr:"):
            a = p.GetAttribute(key[5:])
            v = a.Get() if a and a.IsValid() else None
        elif key.startswith("has:"):
            want = key[4:]
            names = [n for n in p.GetPropertyNames()]
            # an applied API schema counts too: has:PhysicsRigidBodyAPI (seen 2026-12-19 on Toyota_03: 0 found)
            v = any(n == want or n.startswith(want) for n in names) or want in p.GetAppliedSchemas()
        else:  # pragma: no cover - _parse refuses unknown fields
            v = None
        self.cache[key] = v
        return v


def _match_field(row: "_Prim", field: str, op: str, want: Any) -> bool:
    """api holds several schema names: 'api == X' means 'X is one of them' (seen 2026-12-19: a prim with
    PhysicsRigidBodyAPI + PhysxRigidBodyAPI + PhysicsMassAPI never matched 'api == PhysicsRigidBodyAPI')."""
    value = row.get(field)
    if field.lower() == "api" and op in ("==", "!=") and isinstance(want, str):
        hit = want.lower() in str(value or "").lower().split()
        return hit if op == "==" else not hit
    return _match(value, op, want)


def _match(value: Any, op: str, want: Any) -> bool:
    if op == "exists":
        return value not in (None, "", False, 0) if not isinstance(value, bool) else value
    if op == "missing":
        return value in (None, "", False, 0)
    if value is None:
        return op == "!="
    try:
        if op in (">", ">=", "<", "<="):
            a, b = float(value), float(want)
            return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]
    except (TypeError, ValueError):
        return False
    text, wtext = str(value).lower(), str(want).lower()
    if op == "==":
        return value == want if isinstance(want, (bool, int, float)) and not isinstance(value, str) else text == wtext
    if op == "!=":
        return not _match(value, "==", want)
    if op == "contains":
        return wtext in text
    if op == "startswith":
        return text.startswith(wtext)
    if op == "endswith":
        return text.endswith(wtext)
    return False


def scene_query(stage: Any, where: Any, root_path: Any = None, limit: Any = 50,
                include_proxies: Any = False) -> dict[str, Any]:
    """Find prims matching simple conditions joined by 'and', e.g. "type == Mesh and points > 100000",
    "type == Mesh and material missing", "has:bmw:", "layer contains lighting", "kind == component and
    visible == false". Fields: type name path kind purpose active visible instance proxy points faces children
    material layer api attr:<name> has:<name>. include_proxies=True also looks inside instances. Read-only."""
    if not isinstance(where, str) or not where.strip():
        return {"ok": False, "error": "give where, e.g. \"type == Mesh and points > 100000\"",
                "fields": list(FIELDS) + ["attr:<name>", "has:<name>"]}
    try:
        clauses = _parse(where)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    pred = Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate) if include_proxies else Usd.PrimAllPrimsPredicate
    ctx: dict[str, Any] = {}
    matches, scanned, by_type = [], 0, {}
    lim = max(1, int(limit))
    for prim in Usd.PrimRange(start, pred):
        if prim.IsPseudoRoot():
            continue
        scanned += 1
        if scanned > MAX_SCAN:
            break
        row = _Prim(prim, ctx)
        if all(_match_field(row, f, op, v) for f, op, v in clauses):
            t = str(prim.GetTypeName()) or "(typeless)"
            by_type[t] = by_type.get(t, 0) + 1
            if len(matches) < lim:
                entry = {"path": str(prim.GetPath())}
                for f, _op, _v in clauses:
                    val = row.get(f)
                    entry[f] = val if isinstance(val, (bool, int, float, str)) or val is None else str(val)
                matches.append(entry)
    total = sum(by_type.values())
    out = {"ok": True, "read_only": True, "where": where, "scanned": scanned, "found": total,
           "by_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])), "matches": matches,
           "plain": f"{total} of {scanned} prim(s) match." + (f" Showing the first {lim}." if total > lim else "")}
    if scanned > MAX_SCAN:
        out["warning"] = f"stopped after {MAX_SCAN} prims: pass root_path to search a smaller part"
    if total:
        out["next_step"] = "scene_select(paths=[...]) selects them in the app (live scene only)."
    return out


def collection_report(stage: Any, root_path: Any = None, limit: Any = 40) -> dict[str, Any]:
    """Every USD collection (UsdCollectionAPI): where it lives, what it includes/excludes, its expansion rule or
    membership expression, and how many prims are really in it. Light linking (lightLink / shadowLink on lights:
    which objects a light lights or shadows) and material-binding collections are labelled. Read-only."""
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    rows = []
    for prim in Usd.PrimRange(start):
        for col in Usd.CollectionAPI.GetAllCollections(prim):
            name = col.GetName()
            includes = [str(t) for t in col.GetIncludesRel().GetTargets()]
            excludes = [str(t) for t in col.GetExcludesRel().GetTargets()]
            rule = col.GetExpansionRuleAttr().Get()
            expr = None
            if hasattr(col, "GetMembershipExpressionAttr"):
                a = col.GetMembershipExpressionAttr()
                ev = a.Get() if a and a.HasAuthoredValue() else None
                expr = ev.GetText() if ev is not None and hasattr(ev, "GetText") else (str(ev) if ev else None)
            query = col.ComputeMembershipQuery()
            members = Usd.CollectionAPI.ComputeIncludedPaths(query, stage)
            include_root = bool(col.GetIncludeRootAttr().Get())
            role = ("light linking: what this light lights" if name == "lightLink" else
                    "shadow linking: what this light casts shadows on" if name == "shadowLink" else
                    "material binding by collection" if prim.HasAPI(UsdShade.MaterialBindingAPI) and any(
                        r.GetName().startswith("material:binding:collection")
                        for r in prim.GetRelationships()) else "named group")
            default_all = name in ("lightLink", "shadowLink") and include_root and not includes and not excludes
            rows.append({"prim": str(prim.GetPath()), "collection": name, "role": role,
                         "includes": includes[:10], "excludes": excludes[:10], "expansion_rule": str(rule),
                         "membership_expression": expr, "include_root": include_root,
                         "members": len(members), "first_members": [str(p) for p in members[:5]],
                         "plain": ("everything (the default: no linking set up)" if default_all else
                                   f"{len(members)} prim(s) in it")})
    linked = [r for r in rows if r["collection"] in ("lightLink", "shadowLink") and "default" not in r["plain"]]
    defaults = len([r for r in rows if "default" in r["plain"]])
    shown = [r for r in rows if "default" not in r["plain"]]
    return {"ok": True, "read_only": True, "collections": shown[:max(1, int(limit))], "count": len(rows),
            "default_light_links_hidden": defaults,
            "light_links_set_up": len(linked),
            "plain": (f"{len(rows)} collection(s); {len(linked)} light/shadow link(s) actually restrict a light."
                      if rows else "No collections in this scene."),
            "words": "A collection is a named list of prims kept on a prim (like a name card on a door). Lights "
                     "use two built-in ones, lightLink and shadowLink, to choose what they light."}
