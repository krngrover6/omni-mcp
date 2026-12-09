"""variant_speed_test: how long each option of a variant menu takes to switch to, and WHY (Learn OpenUSD Composition
Arcs lesson 5: options that only change values are fast; options that bring in references/payloads or make many prims
are slow). For a configurator (car paint, wheels) this says which menus feel instant and which make the user wait.

Each option is selected in the SESSION layer only and the original selection is put back afterwards, so the user's
files never change. The time measured is USD recomposition + a walk of the prim's subtree (what every tool and the
renderer must redo); RTX's own redraw comes on top and is not measured here.
"""
from __future__ import annotations

import statistics
import time
from typing import Any

MAX_OPTIONS = 24
SLOW_MS = 50.0
MANY_PRIMS = 200


def _variant_content(stage: Any, prim: Any, set_name: str, option: str) -> dict[str, Any]:
    """What the option's own specs hold, across every layer that defines it: prim specs, values, arcs."""
    counts = {"prim_specs": 0, "values": 0, "references": 0, "payloads": 0, "inherits_specializes": 0,
              "nested_variant_sets": 0}
    files: set[str] = set()
    for spec in prim.GetPrimStack():
        variant_path = spec.path.AppendVariantSelection(set_name, option)
        root = spec.layer.GetPrimAtPath(variant_path)
        if root is None:
            continue

        def visit(path: Any, layer: Any = spec.layer) -> None:
            if path.IsPropertyPath():
                counts["values"] += 1
                return
            if not (path.IsPrimPath() or path.IsPrimVariantSelectionPath()):
                return
            item = layer.GetPrimAtPath(path)
            if item is None:
                return
            if path != variant_path:
                counts["prim_specs"] += 1
            refs = list(item.referenceList.GetAddedOrExplicitItems())
            pays = list(item.payloadList.GetAddedOrExplicitItems())
            counts["references"] += len(refs)
            counts["payloads"] += len(pays)
            files.update(r.assetPath for r in refs + pays if r.assetPath)
            counts["inherits_specializes"] += len(item.inheritPathList.GetAddedOrExplicitItems()) + \
                len(item.specializesList.GetAddedOrExplicitItems())
            counts["nested_variant_sets"] += len(item.variantSets) if path != variant_path else 0

        spec.layer.Traverse(variant_path, visit)
    return {**counts, "files_brought_in": sorted(files)[:10]}


def _subtree(stage: Any, prim: Any) -> int:
    from pxr import Usd

    return sum(1 for _ in Usd.PrimRange(prim, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)))


def _why(content: dict[str, Any], prims_delta: int, median_ms: float) -> tuple[str, str]:
    arcs = content["references"] + content["payloads"]
    empty = content["prim_specs"] == 0 and content["values"] == 0 and not arcs
    if empty and prims_delta <= -MANY_PRIMS:
        return "slow", (f"EMPTY option: it holds nothing, so picking it REMOVES the {-prims_delta} prims the other "
                        "option brings in (meant as a light proxy? then put a simple box in it: variant_fill_proxy)")
    if arcs:
        return "slow", (f"brings in {arcs} other file(s) by reference/payload: USD must open and compose them "
                        "(the 'slow' kind of option)")
    if abs(prims_delta) >= MANY_PRIMS:
        return "slow", f"adds/removes {abs(prims_delta)} prims: every prim must be recomposed and redrawn"
    if median_ms >= SLOW_MS:
        return "slow", f"took {median_ms:.0f} ms although it holds no arcs: many specs or deep nesting"
    if content["prim_specs"] == 0 and content["values"] == 0:
        return "fast", "holds nothing at all (an EMPTY option: picking it changes nothing, or removes what others add)"
    if content["prim_specs"] == 0:
        return "fast", f"only changes {content['values']} value(s): the cheap kind of option (colour, visibility)"
    return "fast", f"adds {content['prim_specs']} small prim spec(s) and {content['values']} value(s), no other files"


def variant_speed_test(stage: Any, prim_path: str, variant_set: Any = None, repeats: Any = 3) -> dict[str, Any]:
    """Time every option of the variant menu(s) on prim_path (switch to it and back, `repeats` times, median) and
    say WHY each is fast or slow: values only (fast) vs references/payloads or many prims (slow). Switching happens
    in the session layer only and the original choice is put back: your files never change. Read-only."""
    from pxr import Usd

    prim = stage.GetPrimAtPath(prim_path) if isinstance(prim_path, str) and prim_path.startswith("/") else None
    if not prim:
        return {"ok": False, "error": f"No prim at {prim_path!r}"}
    sets = prim.GetVariantSets()
    names = list(sets.GetNames())
    if not names:
        return {"ok": False, "error": f"{prim_path} has no variant sets (variant_list finds the prims that do)"}
    if isinstance(variant_set, str):
        if variant_set not in names:
            return {"ok": False, "error": f"{prim_path} has no variant set {variant_set!r}; it has {names}"}
        names = [variant_set]
    try:
        count = max(1, min(int(repeats), 10))
    except (TypeError, ValueError):
        count = 3
    session = stage.GetSessionLayer()
    menus = []
    for name in names:
        vset = sets.GetVariantSet(name)
        options = list(vset.GetVariantNames())[:MAX_OPTIONS]
        original = vset.GetVariantSelection()
        session_spec = session.GetPrimAtPath(prim.GetPath())
        session_had = session_spec.variantSelections.get(name) if session_spec is not None else None
        base_prims = _subtree(stage, prim)
        rows = []
        try:
            for option in options:
                # Time the switch INTO this option from another one (switching to the current option is free).
                away = next((o for o in options if o != option), None)
                times = []
                prims_with = base_prims
                for _ in range(count):
                    with Usd.EditContext(stage, session):
                        if away is not None:
                            vset.SetVariantSelection(away)
                            _subtree(stage, prim)
                        start = time.perf_counter()
                        vset.SetVariantSelection(option)
                        prims_with = _subtree(stage, prim)
                        times.append((time.perf_counter() - start) * 1000)
                with Usd.EditContext(stage, session):
                    vset.SetVariantSelection(original) if original else vset.ClearVariantSelection()
                median = statistics.median(times)
                content = _variant_content(stage, prim, name, option)
                verdict, why = _why(content, prims_with - base_prims, median)
                rows.append({"option": option, "current": option == original, "median_ms": round(median, 2),
                             "switched_from": away,
                             "prims_under_prim": prims_with, "prims_change": prims_with - base_prims,
                             "verdict": verdict, "why": why, "content": content})
        finally:
            with Usd.EditContext(stage, session):
                if session_had:
                    vset.SetVariantSelection(session_had)
                else:
                    vset.ClearVariantSelection()
            spec = session.GetPrimAtPath(prim.GetPath())
            if spec is not None and not session_had and name in spec.variantSelections:
                del spec.variantSelections[name]
            if session_spec is None:
                _remove_empty_overs(session, prim.GetPath())
        slow = [r["option"] for r in rows if r["verdict"] == "slow"]
        menus.append({"variant_set": name, "current": original, "options": rows,
                      "plain": (f"'{name}': {len(rows)} option(s); slow: {', '.join(slow)}" if slow else
                                f"'{name}': all {len(rows)} option(s) are fast (values only)")})
    return {"ok": True, "read_only": True, "prim": prim_path, "repeats": count, "menus": menus,
            "measures": "USD recomposition + subtree walk per switch (median ms); RTX redraw comes on top",
            "rule": "Fast menus change values (colour, visibility); slow menus swap references/payloads or many "
                    "prims. For a configurator: keep paint/trim as value options; put heavy geometry options behind "
                    "payloads so unused ones are never loaded.",
            "plain": " | ".join(m["plain"] for m in menus)}


def _remove_empty_overs(layer: Any, path: Any) -> None:
    """Remove the empty 'over' chain the test left in the session layer (only overs without content)."""
    from pxr import Sdf

    while path != Sdf.Path.absoluteRootPath:
        spec = layer.GetPrimAtPath(path)
        # len(), not truthiness: an EMPTY variantSelections proxy is still truthy (found by testing).
        if spec is None or spec.specifier != Sdf.SpecifierOver or len(spec.properties) or len(spec.nameChildren) or \
                len(spec.variantSelections) or len(spec.variantSets) or spec.hasReferences or spec.hasPayloads:
            return
        parent = spec.nameParent
        if parent is not None:
            del parent.nameChildren[spec.name]
        else:
            del layer.rootPrims[spec.name]
        path = path.GetParentPath()
