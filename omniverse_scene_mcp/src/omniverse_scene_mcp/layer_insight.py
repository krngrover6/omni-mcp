"""Layer and material insight for Composer's Layer panel questions.

layer_dead_opinions(layer): every value one layer writes (attributes and relationships, in the root layer stack:
    root, sublayers, session), and whether it SHOWS or is hidden by a stronger layer ("Overridden in a stronger
    layer"), with the winning layer and both values. Also overs that point at prims that no longer exist (they do
    nothing) and values written on inactive prims. Answers "I changed it but nothing happened".
material_where_used(material): every prim that ends up with this material: bound directly (and which layer writes
    that binding), inherited from a parent, or per face through a GeomSubset.
"""
from __future__ import annotations

import os
from typing import Any

try:
    from pxr import Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Sdf = Usd = UsdGeom = UsdShade = None

MAX_REPORT = 60


def _name(layer: Any) -> str:
    if layer.anonymous:  # in-memory layer: identifier "anon:0x...:tag"; the tag is its readable name
        return layer.identifier.rsplit(":", 1)[-1] or layer.identifier
    return os.path.basename(layer.realPath or layer.identifier)


def _find_layer(stage: Any, layer: Any) -> Any:
    stack = stage.GetLayerStack(includeSessionLayers=True)
    if layer in (None, ""):
        return stage.GetEditTarget().GetLayer(), stack
    key = str(layer).replace("\\", "/").lower()
    for lyr in stack:
        ident = (lyr.realPath or lyr.identifier).replace("\\", "/").lower()
        if ident == key or ident.endswith("/" + key) or _name(lyr).lower() == key or (
                key == "session" and lyr == stage.GetSessionLayer()):
            return lyr, stack
    return None, stack


def _short(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "..."


def layer_dead_opinions(stage: Any, layer: Any = None, limit: Any = 60) -> dict[str, Any]:
    """For one layer of the root layer stack (file name like 'day04_layout.usda', 'session', or none = the layer
    that has the pen): which of its values show and which are hidden by a stronger layer (with winner and both
    values), overs on prims that no longer exist, and values on inactive prims. Read-only."""
    target, stack = _find_layer(stage, layer)
    if target is None:
        return {"ok": False, "error": f"{layer!r} is not in this stage's layer stack",
                "layers": [_name(lyr) for lyr in stack]}
    strength = {lyr.identifier: i for i, lyr in enumerate(stack)}
    shows, hidden, orphan, inactive_vals, same = [], [], [], [], []
    counted = 0

    def visit(path: Any) -> None:
        nonlocal counted
        if not path.IsPropertyPath() or str(path).startswith("/OmniverseKit_"):
            return  # (Composer's viewport cameras: Composer defines them itself when the file opens)
        spec = target.GetPropertyAtPath(path)
        if spec is None:
            return
        is_attr = isinstance(spec, Sdf.AttributeSpec)
        if is_attr and not spec.HasDefaultValue() and not target.ListTimeSamplesForPath(path):
            return  # declaration only (no value): nothing to win or lose
        if not is_attr and not spec.targetPathList.GetAddedOrExplicitItems():
            return
        counted += 1
        prim = stage.GetPrimAtPath(path.GetPrimPath())
        if not prim or not prim.IsDefined():
            # no layer says 'def' for it (renamed or deleted, often): the over makes an empty placeholder only
            orphan.append({"property": str(path), "plain": "no layer defines this prim any more (renamed, deleted, "
                                                            "or under an inactive parent): this value does nothing"})
            return
        if not prim.IsActive():
            inactive_vals.append(str(path))
            return
        prop = prim.GetProperty(path.name)
        if not prop:
            return
        stack_specs = prop.GetPropertyStack(Usd.TimeCode.Default())
        if not stack_specs:
            return
        top = stack_specs[0]
        mine = {"property": str(path)}
        if is_attr:
            mine["this_layer_value"] = _short(spec.default) if spec.HasDefaultValue() else "(time samples)"
        else:
            mine["this_layer_targets"] = [str(t) for t in spec.targetPathList.GetAddedOrExplicitItems()][:4]
        if top.layer == target:
            shows.append(mine)
            return
        winner_from_arc = top.layer.identifier not in strength
        if is_attr:
            mine["shown_value"] = _short(prop.Get())
            if spec.HasDefaultValue() and _short(spec.default) == mine["shown_value"]:
                same.append(str(path))  # hidden, but both layers say the same thing: harmless duplicate
                return
            if top.layer.ListTimeSamplesForPath(top.path) and not target.ListTimeSamplesForPath(path):
                mine["why"] = "the winner is animated (time samples beat a plain value)"
        else:
            mine["shown_targets"] = [str(t) for t in prop.GetTargets()][:4]
        mine["hidden_by"] = _name(top.layer)
        mine.setdefault("why", ("a stronger layer in the Layer panel writes it" if not winner_from_arc else
                                "the winning value comes through a reference, payload or variant (a stronger arc on that prim)"))
        hidden.append(mine)

    target.Traverse(Sdf.Path.absoluteRootPath, visit)
    for spec_path in _prim_paths(target):
        prim_spec = target.GetPrimAtPath(spec_path)
        if str(spec_path).startswith("/OmniverseKit_"):
            continue
        live = stage.GetPrimAtPath(spec_path)
        if prim_spec and prim_spec.specifier == Sdf.SpecifierOver and not (live and live.IsDefined()) \
                and not any(o["property"].startswith(str(spec_path) + ".") for o in orphan):
            orphan.append({"prim": str(spec_path), "plain": "an over (change note) for a prim that is not on the "
                                                            "stage: it does nothing"})
    lim = max(1, int(limit))
    pos = [_name(lyr) for lyr in stack].index(_name(target)) if target in stack else None
    return {"ok": True, "read_only": True, "layer": _name(target), "strength_position": pos,
            "layer_stack_strongest_first": [_name(lyr) for lyr in stack],
            "values_written": counted, "showing": len(shows), "hidden": len(hidden),
            "same_value_duplicates": len(same), "duplicates_examples": same[:5],
            "hidden_values": hidden[:lim], "does_nothing": orphan[:lim], "on_inactive_prims": inactive_vals[:lim],
            "plain": (f"{_name(target)} writes {counted} value(s): {len(shows)} show, {len(hidden)} are hidden by a "
                      f"stronger layer with a DIFFERENT value"
                      + (f", {len(same)} repeat what a stronger layer already says (harmless)" if same else "") + (f", {len(orphan)} point at prims that are gone" if orphan else "") + "."),
            "fix": "To make a hidden value show: write it in the stronger layer (move the pen there), or remove the "
                   "stronger layer's opinion (scene_move_opinions), or mute the stronger layer to compare."}


def _prim_paths(layer: Any) -> list[Any]:
    out: list[Any] = []
    layer.Traverse(Sdf.Path.absoluteRootPath, lambda p: out.append(p) if p.IsPrimPath() else None)
    return out


def material_where_used(stage: Any, material: Any, limit: Any = 60) -> dict[str, Any]:
    """Every prim that ends up with this material (path, or just its name like 'Carpaint_02'): bound directly (with
    the layer that writes the binding and its strength), inherited from a bound parent, or per face via a
    GeomSubset. Read-only."""
    if not isinstance(material, str) or not material:
        return {"ok": False, "error": "give material: a path like /World/Looks/Red or just its name"}
    mats = [p for p in stage.Traverse() if p.IsA(UsdShade.Material)
            and (str(p.GetPath()) == material or p.GetName() == material)]
    if not mats:
        return {"ok": False, "error": f"No material {material!r} in the scene"}
    if len(mats) > 1 and not material.startswith("/"):
        return {"ok": False, "error": f"{len(mats)} materials are called {material!r}: pass the full path",
                "candidates": [str(m.GetPath()) for m in mats[:10]]}
    mpath = mats[0].GetPath()
    direct, inherited, subsets = [], 0, []
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Imageable) and not prim.IsA(UsdGeom.Subset):
            continue
        mat, rel = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        if not mat or mat.GetPath() != mpath:
            continue
        if prim.IsA(UsdGeom.Subset):
            subsets.append(str(prim.GetPath()))
        elif rel and rel.GetPrim() == prim:
            stack = rel.GetPropertyStack(Usd.TimeCode.Default())
            strength = UsdShade.MaterialBindingAPI.GetMaterialBindingStrength(rel)
            direct.append({"prim": str(prim.GetPath()),
                           "binding_written_in": _name(stack[0].layer) if stack else None,
                           "strength": str(strength).rsplit(".", 1)[-1],
                           "purpose": rel.GetName().split(":")[-1] if rel.GetName().count(":") > 1 else "all"})
        elif prim.IsA(UsdGeom.Gprim):
            inherited += 1
    lim = max(1, int(limit))
    return {"ok": True, "read_only": True, "material": str(mpath),
            "defined_in": _name(mats[0].GetPrimStack()[0].layer) if mats[0].GetPrimStack() else None,
            "direct_bindings": direct[:lim], "direct_count": len(direct),
            "inherited_shapes": inherited, "geomsubsets": subsets[:lim], "subset_count": len(subsets),
            "plain": (f"{mpath.name}: bound directly on {len(direct)} prim(s), {inherited} shape(s) get it from a "
                      f"parent, {len(subsets)} GeomSubset(s) use it face by face." if direct or inherited or subsets
                      else f"{mpath.name} is not used by anything (unused_cleanup can remove it)."),
            "words": "Bound directly = the material is pinned on that prim. Inherited = a parent's binding passes "
                     "down to shapes without their own. GeomSubset = only some faces of a mesh."}
