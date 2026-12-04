"""variant_fill_proxy: give an EMPTY variant option something to show (a simple stand-in box, or a lighter file).

Why (CAD-to-USD project M4, nova.usda): the 'fidelity' menu's 'lightweight' option was empty, so picking it made the
whole robot vanish (the payload lives only in 'full'). A lightweight option normally shows a cheap stand-in: a box
the size of the real thing (fast to draw, still shows where the robot is and how big) or a decimated / merged copy
of the asset.

mode='box': measures the prim's bounding box while the source option (default: the first option that is not empty)
is selected (selected temporarily in the session layer, put back after), then writes, INSIDE the chosen option, a
child Cube named 'Proxy' scaled and moved to that box, grey, with a doc string. mode='payload': writes a payload to
`asset` inside the option instead (e.g. a Scene-Optimizer output).
Written in the layer that holds the variant set (or `layer`), as one undoable edit; nothing is saved.
"""

from __future__ import annotations

from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    Gf = Sdf = Usd = UsdGeom = None

_PURPOSES = (UsdGeom.Tokens.default_, UsdGeom.Tokens.render, UsdGeom.Tokens.proxy) if UsdGeom else ()


def _variant_layer(stage: Any, prim: Any, set_name: str) -> Any:
    """The strongest local layer that has a spec for this variant set."""
    for layer in stage.GetLayerStack(includeSessionLayers=False):
        if layer.GetPrimAtPath(prim.GetPath().AppendVariantSelection(set_name, "")) is not None:
            return layer
        spec = layer.GetPrimAtPath(prim.GetPath())
        if spec is not None and set_name in spec.variantSets:
            return layer
    return None


def _measure(stage: Any, prim: Any, set_name: str, option: str) -> Any:
    session = stage.GetSessionLayer()
    spec = session.GetPrimAtPath(prim.GetPath())
    old = dict(spec.variantSelections).get(set_name) if spec is not None else None
    with Usd.EditContext(stage, session):
        prim.GetVariantSet(set_name).SetVariantSelection(option)
    try:
        cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), list(_PURPOSES), useExtentsHint=True)
        return cache.ComputeUntransformedBound(prim).ComputeAlignedRange()
    finally:
        spec = session.GetPrimAtPath(prim.GetPath())
        if spec is not None:
            if old is not None:
                spec.variantSelections[set_name] = old
            elif set_name in spec.variantSelections:
                del spec.variantSelections[set_name]


def variant_fill_proxy(stage: Any, prim_path: str, variant_set: str, variant: str, source_variant: Any = None,
                       mode: str = "box", asset: Any = None, layer: Any = None, *, undo_stack: Any = None,
                       dry_run: Any = True) -> dict[str, Any]:
    """Fill a variant option (e.g. fidelity=lightweight) so it shows something: mode='box' writes a grey stand-in
    box the size of source_variant's content (measured, default: the first non-empty option); mode='payload' writes
    a payload to `asset` (a lighter file). Written inside the option, in the file that holds the variant set; one
    undoable edit; nothing saved. Refuses to overwrite an option that already has content."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    prim = stage.GetPrimAtPath(prim_path) if isinstance(prim_path, str) else None
    if not prim:
        return {"ok": False, "error": f"No prim at {prim_path!r}"}
    vsets = prim.GetVariantSets()
    if not vsets.HasVariantSet(variant_set):
        return {"ok": False, "error": f"{prim_path} has no variant set {variant_set!r} (has {vsets.GetNames()})"}
    names = list(prim.GetVariantSet(variant_set).GetVariantNames())
    if variant not in names:
        return {"ok": False, "error": f"{variant!r} is not an option of {variant_set} ({names})"}
    if mode not in ("box", "payload"):
        return {"ok": False, "error": "mode must be 'box' or 'payload'"}
    target_layer = None
    if isinstance(layer, str):
        target_layer = next((l for l in stage.GetLayerStack(includeSessionLayers=False)
                             if l.GetDisplayName() == layer or l.identifier == layer), None)
        if target_layer is None:
            return {"ok": False, "error": f"layer {layer!r} is not in this stage's layer stack"}
    else:
        target_layer = _variant_layer(stage, prim, variant_set) or stage.GetEditTarget().GetLayer()
    variant_path = prim.GetPath().AppendVariantSelection(variant_set, variant)
    existing = target_layer.GetPrimAtPath(variant_path)
    if existing is not None and (len(existing.nameChildren) or len(existing.properties) or existing.hasPayloads
                                 or existing.hasReferences):
        return {"ok": False, "error": f"{variant_set}={variant} already has content in "
                                      f"{target_layer.GetDisplayName()}; this only fills EMPTY options"}
    plan: dict[str, Any] = {"prim": prim_path, "option": f"{variant_set}={variant}", "mode": mode,
                            "file": target_layer.GetDisplayName()}
    if mode == "payload":
        if not isinstance(asset, str) or not asset:
            return {"ok": False, "error": "mode='payload' needs asset='./lighter_file.usd'"}
        plan["payload"] = asset
    else:
        sources = [n for n in names if n != variant]
        source = source_variant if isinstance(source_variant, str) else None
        if source is None:
            for name in sources:
                if not _measure(stage, prim, variant_set, name).IsEmpty():
                    source = name
                    break
        if source not in names:
            return {"ok": False, "error": "No option with content to measure: give source_variant"}
        box = _measure(stage, prim, variant_set, source)
        if box.IsEmpty():
            return {"ok": False, "error": f"{variant_set}={source} draws nothing, so there is no size to copy"}
        lo, hi = box.GetMin(), box.GetMax()
        centre = (lo + hi) / 2.0
        half = (hi - lo) / 2.0
        mpu = UsdGeom.GetStageMetersPerUnit(stage)
        plan.update(measured_from=f"{variant_set}={source}", box_min=[round(v, 3) for v in lo],
                    box_max=[round(v, 3) for v in hi],
                    size_m=[round(2 * v * mpu, 3) for v in half],
                    writes=f"{prim_path}/Proxy (Cube, grey) inside {variant_set}={variant}")
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan,
                "note": "Preview: dry_run=False writes this inside the option (one undoable edit, not saved). "
                        "Then variant_tour shows both options side by side."}
    from .kit_commands import run_undoable

    def write() -> None:
        vset = prim.GetVariantSet(variant_set)
        old_selection = vset.GetVariantSelection()
        vset.SetVariantSelection(variant)
        try:
            with vset.GetVariantEditContext():
                if mode == "payload":
                    prim.GetPayloads().AddPayload(asset)
                else:
                    cube = UsdGeom.Cube.Define(stage, prim.GetPath().AppendChild("Proxy"))
                    cube.CreateSizeAttr(2.0)
                    xform = UsdGeom.Xformable(cube)
                    xform.AddTranslateOp().Set(Gf.Vec3d(*centre))
                    xform.AddScaleOp().Set(Gf.Vec3f(*[max(v, 1e-6) for v in half]))
                    cube.CreateDisplayColorAttr([Gf.Vec3f(0.55, 0.55, 0.58)])
                    cube.GetPrim().SetDocumentation(
                        f"Stand-in box with the size of {variant_set}={plan['measured_from'].split('=')[1]} "
                        "(made by variant_fill_proxy): cheap to draw, shows where and how big the real thing is.")
        finally:
            vset.SetVariantSelection(old_selection)

    old_target = stage.GetEditTarget()
    try:
        stage.SetEditTarget(Usd.EditTarget(target_layer))
        kwargs = {"stack": undo_stack} if undo_stack is not None else {}
        run_undoable(f"Fill {variant_set}={variant} on {prim.GetName()}", stage, [prim_path], write, **kwargs)
    except Exception as exc:  # noqa: BLE001 - run_undoable rolled back
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400], "plan": plan}
    finally:
        stage.SetEditTarget(old_target)
    from .variant_tour import variant_tour_summary

    check = variant_tour_summary(stage, prim_path, variant_set)
    still_empty = [r["option"] for m in check.get("menus", []) for r in m["options"]
                   if r["option"] == variant and "EMPTY" in (r.get("problem") or "")]
    return {"ok": not still_empty, "dry_run": False, "written": True, "plan": plan,
            "check": check.get("plain"),
            "note": "Written (not saved). Select the option in Composer's Property panel (Variants) to see it; "
                    "scene_undo_last undoes it."}
