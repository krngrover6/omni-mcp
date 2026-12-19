"""variant_tour: walk through every option of a variant menu (paint colours, wheel styles) and report, per option,
what it changes compared with the current selection and any problem, plus (router tool, live) a screenshot of each.

Why (VR car configurator remake, 2026-11-07 plan: paint/wheels as variantSets): with 3 paints x 2 wheels the user
must click through 6 combinations to see whether each one works. This does it in one call and never changes the
user's files: the live preview selects options in the SESSION layer only and puts the selection back.

variant_tour_summary (stage feature, also works on a saved file) = list_variants + check_variants + compare each
option with the current one (variant_manager does the work on a masked copy of the stage).
variant_preview_select / variant_preview_restore (Kit features) = the temporary switch used for screenshots.
"""

from __future__ import annotations

import time
from typing import Any

from . import variant_manager as vm

MAX_OPTIONS = 12


def variant_tour_summary(stage: Any, prim_path: str, variant_set: Any = None) -> dict[str, Any]:
    """Every option of the variant set(s) on prim_path: what each changes versus the current selection (plain
    lines), whether an option changes nothing, and the variant checker's issues. Read-only."""
    listed = vm.list_variants(stage, prim_path)
    if not listed.get("ok", True) or listed.get("error"):
        return {"ok": False, "error": listed.get("error") or "could not list variants"}
    record = next((r for r in listed.get("prims", []) if r.get("path") == prim_path or r.get("prim_path") == prim_path),
                  None)
    if record is None:
        return {"ok": False, "error": f"{prim_path} has no variant sets (variant_list finds the prims that do)"}
    sets = record.get("variant_sets") or []
    if isinstance(variant_set, str):
        sets = [s for s in sets if s.get("name") == variant_set]
        if not sets:
            return {"ok": False, "error": f"{prim_path} has no variant set {variant_set!r}"}
    menus = []
    for entry in sets:
        name = entry.get("name")
        options = [v if isinstance(v, str) else v.get("name") for v in entry.get("variants", [])][:MAX_OPTIONS]
        current = entry.get("selection")
        empty = {d.get("name") for d in entry.get("variant_details", []) if d.get("changes_nothing")}
        rows = []
        for option in options:
            row: dict[str, Any] = {"option": option, "selected_now": option == current}
            if option in empty:
                # Seen on nova.usda (CAD project M4): 'lightweight' held no opinions, so picking it removed the
                # whole robot (the payload lives only in 'full') instead of showing a lighter version.
                row["problem"] = (f"This option is EMPTY: it writes nothing, so selecting it shows only what is "
                                  f"outside the menu (anything that exists only in other options disappears). "
                                  f"Fill it (e.g. a proxy or a lighter payload) or remove it.")
            if current and option != current:
                diff = vm.compare_variants(stage, prim_path, name, current, option)
                if diff.get("error"):
                    row["error"] = diff["error"]
                else:
                    row["changes_vs_current"] = diff.get("composed_difference_count", 0)
                    row["what_changes"] = (diff.get("summary") or [])[:6]
                    if diff.get("identical"):
                        row["problem"] = f"Looks exactly like {current}: this option changes nothing."
            rows.append(row)
        menus.append({"variant_set": name, "current": current, "options": rows,
                      "option_count": len(entry.get("variants", []))})
    checked = vm.check_variants(stage, prim_path)
    texts = [i.get("text") or i.get("message") or str(i) for i in (checked.get("issues") or [])]
    offline = [t for t in texts if "this offline check cannot open" in t]
    issues = [t for t in texts if t not in offline and "authors nothing" not in t][:20]
    combos = 1
    for menu in menus:
        combos *= max(1, menu["option_count"])
    broken = [f"{m['variant_set']}={r['option']}" for m in menus for r in m["options"] if r.get("problem")
              or r.get("error")]
    return {"ok": True, "read_only": True, "prim": prim_path, "menus": menus, "combinations": combos,
            "issues": issues, "online_files_not_checked": len(offline),
            "plain": (f"{len(menus)} menu(s), {combos} combination(s). "
                      + (f"Options with a problem: {', '.join(broken)}. " if broken else "Every option changes something. ")
                      + (f"Checker found {len(issues)} issue(s)." if issues else "The variant checker found no issues."))}


# ----------------------------------------------------------------------------------------- live temporary switch
_SELECTIONS: dict[str, tuple[str, str, bool, Any]] = {}


def variant_preview_select(prim_path: str, variant_set: str, variant: str) -> dict[str, Any]:
    """Kit: select `variant` in the SESSION layer only (files untouched); variant_preview_restore(token) puts the
    session layer back exactly."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    from pxr import Usd

    stage = usd.get_context().get_stage()
    prim = stage.GetPrimAtPath(prim_path) if stage and isinstance(prim_path, str) else None
    if not prim:
        return {"ok": False, "error": f"No prim at {prim_path!r}"}
    vset = prim.GetVariantSets().GetVariantSet(variant_set) if prim.GetVariantSets().HasVariantSet(variant_set) else None
    if vset is None or variant not in vset.GetVariantNames():
        return {"ok": False, "error": f"{prim_path} has no option {variant!r} in {variant_set!r}"}
    session = stage.GetSessionLayer()
    spec = session.GetPrimAtPath(prim.GetPath())
    old = dict(spec.variantSelections).get(variant_set) if spec is not None else None
    with Usd.EditContext(stage, session):
        vset.SetVariantSelection(variant)
    token = f"var{len(_SELECTIONS) + 1}_{int(time.time() * 1000)}"
    _SELECTIONS[token] = (prim_path, variant_set, spec is not None, old)
    return {"ok": True, "token": token, "showing": variant, "layer": "session (never saved)"}


def variant_preview_restore(token: Any) -> dict[str, Any]:
    """Kit: undo variant_preview_select exactly."""
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    if usd is None:
        return extras._not_kit("omni.usd is not importable")
    from pxr import Sdf

    record = _SELECTIONS.pop(token, None) if isinstance(token, str) else None
    if record is None:
        return {"ok": False, "error": f"Unknown token {token!r}"}
    prim_path, set_name, existed, old = record
    session = usd.get_context().get_stage().GetSessionLayer()
    spec = session.GetPrimAtPath(Sdf.Path(prim_path))
    if spec is not None:
        if old is not None:
            spec.variantSelections[set_name] = old
        elif set_name in spec.variantSelections:
            del spec.variantSelections[set_name]
    removed = _prune_empty_overs(session, Sdf.Path(prim_path)) if not existed else []
    return {"ok": True, **({"removed_empty_overs": removed} if removed else {})}


def _prune_empty_overs(layer: Any, path: Any) -> list[str]:
    """Remove the empty `over` specs that SetVariantSelection created in the session layer (the prim and the parents
    it needed), deepest first, stopping at the first spec that holds anything. Seen live 2026-12-19: the empty
    `over "A"` left behind made scene_create refuse the path ('Prim already exists') after the prim was deleted."""
    from pxr import Sdf

    removed = []
    while path and path != Sdf.Path.absoluteRootPath:
        spec = layer.GetPrimAtPath(path)
        if spec is None:
            path = path.GetParentPath()
            continue
        empty = (spec.specifier == Sdf.SpecifierOver and not spec.typeName and not spec.properties
                 and not spec.nameChildren and set(spec.ListInfoKeys()) <= {"specifier"})
        if not empty:
            break
        edit = Sdf.BatchNamespaceEdit()
        edit.Add(path, Sdf.Path.emptyPath)
        if not layer.Apply(edit):
            break
        removed.append(str(path))
        path = path.GetParentPath()
    return removed
