"""Instancing lab: try instance refinements safely and check PointInstancers (Guide 19, chapters 4-8).

instance_refine_preview(stage, prims, technique, ...): the 5 refinement techniques of NVIDIA's Learn OpenUSD
"Refining Scenegraph Instances" lesson, tried on a SECOND stage that shares the scene's layers but writes only into
its own throwaway session layer. Nothing in the open scene or on disk changes. It reports the real prototype /
instance / prim counts before and after, whether the refined copies got a new prototype (and how many copies share
it), and the exact USDA lines the edit would write.

point_instancer_check(stage, root_path): every UsdGeom.PointInstancer: array lengths that must line up
(protoIndices, positions, orientations, scales, velocities, ids), protoIndices pointing past the prototype list,
missing prototypes, prototypes that other tools also see as ordinary prims, inactiveIds / invisibleIds, copies per
prototype, and which layers write `positions` (a stronger layer replaces the WHOLE array).

Both are read-only.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    Gf = Sdf = Usd = UsdGeom = None

TECHNIQUES = ("deinstance", "primvar", "visibility", "translate", "variant", "extra_reference", "inherit",
              "deactivate")
_ROW = {"deinstance": "row 1 (deinstance)", "primvar": "row 2 (hierarchical: primvar)",
        "visibility": "row 2 (hierarchical: visibility)", "translate": "row 2 (hierarchical: transform)",
        "variant": "row 3 (variant set)", "extra_reference": "row 4 (ad hoc arc)",
        "inherit": "row 5 (broadcast: inherits)", "deactivate": "rule 3 (instanceable prim is editable)"}
MAX_TARGETS = 200


def _stats(stage: Any) -> dict[str, int]:
    protos = stage.GetPrototypes()
    return {"prototypes": len(protos), "instances": sum(len(p.GetInstances()) for p in protos),
            "prims": sum(1 for _ in stage.TraverseAll())}


def _instance_root(prim: Any) -> Any:
    p = prim
    while p and not p.IsInstance():
        p = p.GetParent()
    return p if p and p.IsInstance() else None


def _proto_info(stage: Any, path: str) -> dict[str, Any] | None:
    prim = stage.GetPrimAtPath(path)
    if not prim or not prim.IsInstance():
        return None
    proto = prim.GetPrototype()
    return {"prototype": str(proto.GetPath()), "shared_by": len(proto.GetInstances())}


def _primvar_type(value: Any) -> Any:
    if isinstance(value, bool):
        return Sdf.ValueTypeNames.Bool
    if isinstance(value, int):
        return Sdf.ValueTypeNames.Int
    if isinstance(value, float):
        return Sdf.ValueTypeNames.Float
    if isinstance(value, str):
        return Sdf.ValueTypeNames.String
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return Sdf.ValueTypeNames.Color3f
    return None


def _written(layer: Any, limit: int = 40) -> list[str]:
    text = layer.ExportToString().splitlines()
    body = [ln for ln in text if ln.strip() and not ln.startswith("#usda")]
    # drop the empty layer-metadata brackets USD prints first
    while body and body[0].strip() in ("(", ")", 'doc = """"""'):
        body.pop(0)
    return body[:limit] + ([f"... {len(body) - limit} more lines"] if len(body) > limit else [])


def instance_refine_preview(stage: Any, prims: Any, technique: Any, name: Any = None, value: Any = None,
                            variant_set: Any = None, asset: Any = None, asset_prim: Any = None,
                            class_path: Any = None) -> dict[str, Any]:
    """Try one refinement on instance(s) WITHOUT changing the scene: real prototype/instance/prim counts before and
    after, new prototype or not, and the USDA it would write. technique: deinstance | primvar (name, value) |
    visibility | translate (value [x,y,z]) | variant (variant_set, value) | extra_reference (asset, asset_prim) |
    inherit (class_path) | deactivate. prims: one path or a list (the same edit on each: shows whether they SHARE
    the new prototype). A path inside an instance (a proxy) is lifted to its instance's top prim."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    if technique not in TECHNIQUES:
        return {"ok": False, "error": f"technique must be one of {', '.join(TECHNIQUES)}"}
    paths = [prims] if isinstance(prims, str) else list(prims or [])
    if not paths or len(paths) > MAX_TARGETS or not all(isinstance(p, str) for p in paths):
        return {"ok": False, "error": f"prims: one prim path or a list of 1..{MAX_TARGETS} paths"}
    notes: list[str] = []
    targets: list[str] = []
    for p in paths:
        if p.startswith("/__Prototype"):
            return {"ok": False, "error": f"{p} is a prototype: rule 1, prototypes are made by USD at runtime and "
                    "cannot be edited (an over on it would dangle). Pick an instance (its instanceable prim)."}
        prim = stage.GetPrimAtPath(p)
        if not prim:
            return {"ok": False, "error": f"No prim at {p}"}
        if prim.IsInstanceProxy():
            root = _instance_root(prim)
            notes.append(f"{p} is an instance proxy (rule 2: read-only); using its instance's top prim "
                         f"{root.GetPath()} instead.")
            prim = root
        elif not prim.IsInstance():
            return {"ok": False, "error": f"{p} is not an instance (no instanceable = true with an arc). Refinement "
                    "is about instances; instancing_report / scene_make_instanceable show what can be instanced."}
        if str(prim.GetPath()) not in targets:
            targets.append(str(prim.GetPath()))
    # check technique arguments on the real scene first
    first = stage.GetPrimAtPath(targets[0])
    if technique == "primvar":
        if not isinstance(name, str) or not name or _primvar_type(value) is None:
            return {"ok": False, "error": "primvar needs name (e.g. 'cleanness') and value (number, text or [r,g,b])"}
    if technique == "translate":
        if not (isinstance(value, (list, tuple)) and len(value) == 3):
            return {"ok": False, "error": "translate needs value [x, y, z]"}
    if technique == "variant":
        for t in targets:
            vs = stage.GetPrimAtPath(t).GetVariantSets()
            if variant_set not in vs.GetNames():
                return {"ok": False, "error": f"{t} has no variant set {variant_set!r}; it has {vs.GetNames()}"}
            if value not in vs.GetVariantSet(variant_set).GetVariantNames():
                return {"ok": False, "error": f"variant set {variant_set!r} has no option {value!r}; options: "
                        f"{vs.GetVariantSet(variant_set).GetVariantNames()}"}
    if technique == "extra_reference" and not (isinstance(asset, str) and asset):
        return {"ok": False, "error": "extra_reference needs asset (a .usd path, as you would type it in the file)"}
    if technique == "inherit" and not (isinstance(class_path, str) and Sdf.Path.IsValidPathString(class_path)
                                       and class_path.startswith("/")):
        return {"ok": False, "error": "inherit needs class_path, e.g. /World/_shared/Box"}

    before = _stats(stage)
    proto_before = {t: _proto_info(stage, t) for t in targets}
    # A second stage on the SAME layers, with its own empty session layer as the edit target: the open scene's
    # layers are never written to.
    session = Sdf.Layer.CreateAnonymous("refine_preview")
    trial = Usd.Stage.Open(stage.GetRootLayer(), session, Usd.Stage.LoadNone)
    trial.LoadAndUnload(set(stage.GetLoadSet()), set())
    trial.SetEditTarget(Usd.EditTarget(session))
    trial_before = _stats(trial)
    if trial_before != before:
        notes.append("The trial stage composes slightly differently from the open scene (the app's own session "
                     f"layer is not copied): trial counts {trial_before} vs scene {before}.")
    for t in targets:
        prim = trial.GetPrimAtPath(t)
        if technique == "deinstance":
            prim.SetInstanceable(False)
        elif technique == "primvar":
            UsdGeom.PrimvarsAPI(prim).CreatePrimvar(name, _primvar_type(value)).Set(
                Gf.Vec3f(*value) if isinstance(value, (list, tuple)) else value)
        elif technique == "visibility":
            UsdGeom.Imageable(prim).MakeInvisible()
        elif technique == "translate":
            UsdGeom.Xformable(prim).AddTranslateOp(opSuffix="refinePreview").Set(Gf.Vec3d(*map(float, value)))
        elif technique == "variant":
            prim.GetVariantSets().GetVariantSet(variant_set).SetVariantSelection(value)
        elif technique == "extra_reference":
            if asset_prim:
                prim.GetReferences().AddReference(asset, Sdf.Path(asset_prim))
            else:
                prim.GetReferences().AddReference(asset)
        elif technique == "inherit":
            prim.GetInherits().AddInherit(Sdf.Path(class_path))
        elif technique == "deactivate":
            prim.SetActive(False)
    after = _stats(trial)
    proto_after = {t: _proto_info(trial, t) for t in targets}
    new_protos = after["prototypes"] - before["prototypes"]
    if technique == "deinstance":
        verdict = (f"{len(targets)} copy/copies left instancing: they are ordinary prims again (+"
                   f"{after['prims'] - before['prims']} prims walked). Full freedom inside, no speed-up for them.")
    elif technique == "deactivate":
        verdict = f"{len(targets)} instance(s) removed from the scene (prims {before['prims']} -> {after['prims']})."
    elif new_protos <= 0 and all(proto_after[t] for t in targets):
        shared = {proto_after[t]["prototype"] for t in targets}
        verdict = ("0 new prototypes: the edit sits on the instanceable prim and flows down by inheritance "
                   "(hierarchical refinement). The copies still share " + ", ".join(sorted(shared)) + ".")
    else:
        shared = Counter(proto_after[t]["prototype"] for t in targets if proto_after[t])
        biggest = max(shared.values()) if shared else 0
        verdict = (f"+{new_protos} prototype(s): the edit changed the copies' composition arcs, so USD built a new "
                   f"shared inside. {biggest} of the {len(targets)} refined copies share one new prototype"
                   + (" (one prototype for all of them: the efficient case)." if biggest == len(targets) and
                      len(targets) > 1 else "."))
    lost = [t for t in targets if technique not in ("deinstance", "deactivate") and not proto_after[t]]
    if lost:
        notes.append(f"{lost[0]} is no longer an instance after this edit (e.g. the extra arc's file was not found).")
    if technique == "inherit" and not trial.GetPrimAtPath(class_path):
        notes.append(f"{class_path} does not exist: USD drops an inherit arc to a missing prim, so nothing changes "
                     "(tested: still 1 prototype). Create the class prim first (class \"...\"), then write the "
                     "broadcast opinions on it; even an empty class prim already splits off one shared prototype.")
    if technique == "primvar":
        notes.append("A primvar only changes the look if the asset's material reads it (a UsdPrimvarReader / "
                     "primvar_reader shader) and no prim inside the asset has its own value (closest wins).")
    out = {"ok": True, "read_only": True, "technique": technique, "guide": "Guide 19, chapter 5, " + _ROW[technique],
           "targets": targets, "before": before, "after": after,
           "change": {k: after[k] - before[k] for k in before}, "prototype_before": proto_before,
           "prototype_after": proto_after, "verdict": verdict, "would_write": _written(session),
           "how_to_do_it_for_real": "Ask for it and it goes through scene_safe_edit (preview, your yes, one undo); "
                                    "or click it in Composer on the instanceable prim (Property panel).",
           "scene_untouched": True}
    if notes:
        out["notes"] = notes
    return out


# --------------------------------------------------------------------------------------------- point instancers
def _len_if_authored(attr: Any) -> int | None:
    if not attr or not attr.HasAuthoredValue():
        return None
    v = attr.Get()
    return len(v) if v is not None else None


def point_instancer_check(stage: Any, root_path: Any = None) -> dict[str, Any]:
    """Every PointInstancer under root_path (default: whole stage, inside instances too): arrays that must line up,
    protoIndices past the prototype list, missing prototypes, prototypes other tools also see as normal prims,
    inactiveIds / invisibleIds, copies drawn per prototype, and which layers write `positions` (the strongest one
    replaces the whole array: no per-item overrides). Read-only."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    t = Usd.TimeCode.Default()
    found: list[dict[str, Any]] = []
    for prim in Usd.PrimRange(start, Usd.TraverseInstanceProxies()):
        if not prim.IsA(UsdGeom.PointInstancer) or len(found) >= 200:
            continue
        pi = UsdGeom.PointInstancer(prim)
        problems: list[str] = []
        notes: list[str] = []
        protos = list(pi.GetPrototypesRel().GetForwardedTargets())
        indices = list(pi.GetProtoIndicesAttr().Get(t) or [])
        n = len(indices)
        lengths = {"protoIndices": n}
        for label, attr in (("positions", pi.GetPositionsAttr()), ("orientations", pi.GetOrientationsAttr()),
                            ("scales", pi.GetScalesAttr()), ("velocities", pi.GetVelocitiesAttr()),
                            ("angularVelocities", pi.GetAngularVelocitiesAttr()), ("ids", pi.GetIdsAttr())):
            k = _len_if_authored(attr)
            if k is not None:
                lengths[label] = k
                if k != n:
                    problems.append(f"{label} has {k} entries but protoIndices has {n}: the lists must line up "
                                    "one entry per copy (USD draws nothing for this instancer).")
        if hasattr(pi, "GetOrientationsfAttr"):
            k = _len_if_authored(pi.GetOrientationsfAttr())
            if k is not None:
                lengths["orientationsf"] = k
                if k != n:
                    problems.append(f"orientationsf has {k} entries but protoIndices has {n}.")
        if "positions" not in lengths:
            problems.append("positions is not authored: it is required (where each copy goes).")
        if not protos:
            problems.append("prototypes relationship has no targets: there is nothing to copy.")
        if indices and protos and (max(indices) >= len(protos) or min(indices) < 0):
            problems.append(f"protoIndices uses {max(indices)}, but there are only {len(protos)} prototypes "
                            f"(valid: 0..{len(protos) - 1}).")
        proto_rows = []
        for i, path in enumerate(protos):
            p = stage.GetPrimAtPath(path)
            row = {"index": i, "path": str(path)}
            if not p:
                problems.append(f"prototype {i} {path} does not exist.")
                row["exists"] = False
            else:
                inside = path.HasPrefix(prim.GetPath())
                seen = p.IsDefined() and p.IsActive() and not p.IsAbstract()
                row["inside_instancer"] = inside
                row["seen_by_default_traversal"] = seen
                if seen and not inside:
                    vis = UsdGeom.Imageable(p).ComputeVisibility(t) if p.IsA(UsdGeom.Imageable) else "inherited"
                    if vis != UsdGeom.Tokens.invisible:
                        notes.append(f"prototype {path} lives outside the instancer and is visible: it is ALSO "
                                     "drawn as normal geometry at its own place (one extra copy). Move it under "
                                     "the instancer in an over \"Prototypes\" scope, or make it invisible.")
                elif seen:
                    notes.append(f"prototype {path} is under a def: scripts, exporters and physics that walk the "
                                 "stage also meet it as a normal prim. NVIDIA's pattern: over \"Prototypes\".")
            proto_rows.append(row)
        inactive_op = prim.GetMetadata("inactiveIds")
        inactive = sorted(inactive_op.ApplyOperations([])) if inactive_op else []
        invisible = list(pi.GetInvisibleIdsAttr().Get(t) or [])
        ids = list(pi.GetIdsAttr().Get(t) or []) if pi.GetIdsAttr().HasAuthoredValue() else list(range(n))
        if len(set(ids)) != len(ids):
            problems.append("ids has repeated numbers: each copy needs its own id.")
        mask = pi.ComputeMaskAtTime(t) if n else []
        drawn = [i for i in range(n) if not len(mask) or mask[i]]
        per_proto = Counter(indices[i] for i in drawn)
        for row in proto_rows:
            row["copies_drawn"] = per_proto.get(row["index"], 0)
        writers = [s.layer.identifier.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
                   for s in pi.GetPositionsAttr().GetPropertyStack(t)]
        if len(writers) > 1:
            notes.append(f"positions is written in {len(writers)} layers ({', '.join(writers)}): the strongest, "
                         f"{writers[0]}, replaces the WHOLE list (arrays have no per-item overrides).")
        found.append({"path": str(prim.GetPath()), "copies": n, "drawn": len(drawn),
                      "inactive_ids": inactive[:50], "invisible_ids_now": invisible[:50],
                      "array_lengths": lengths, "prototypes": proto_rows, "problems": problems, "notes": notes,
                      "positions_written_in": writers})
    bad = sum(1 for f in found if f["problems"])
    return {"ok": True, "read_only": True, "point_instancers": len(found), "with_problems": bad,
            "instancers": found, "guide": "Guide 19, chapters 7-8",
            "next_step": ("No PointInstancers here." if not found else
                          f"{bad} instancer(s) have problems listed under 'problems'." if bad else
                          "All PointInstancers are consistent. inactiveIds = removed for good (metadata, list-"
                          "edited); invisibleIds = hidden, can be animated.")}
