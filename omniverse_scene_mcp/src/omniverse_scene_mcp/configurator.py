"""configurator_build: build a car-configurator menu (paint colours, wheel styles) as USD variant sets in one step.

Why (the user's BMW M4 G82 VR configurator remake, plan 2026-11-07: paint/wheels as variantSets): by hand this is
many Variant Editor clicks per option, and two traps make options silently do nothing:
1. LIVRPS: a variant (V) is WEAKER than a local opinion (L). If a body part already has a material binding written
   in one of the scene's own layers (outside the variant), that binding wins and the paint menu changes nothing.
   Bindings that come from a referenced asset (R) are weaker than V, so those are fine.
2. A binding on a group is overridden by a part's own binding below it (CAD imports bind every part). The paint is
   bound with bindingStrength = strongerThanDescendants so it wins over the parts' own bindings.
Wheel styles switch visibility: in option X the other wheel groups are invisible (same local-opinion trap checked).

Writes, in one undoable edit on the authoring layer (or `layer`):
  <prim>/Looks/Paint_<name>  OmniPBR materials (written like Composer: Shader "Shader", @OmniPBR.mdl@), outside the
                              variants so every option can use them;
  variantSet "paint"         one option per colour: material:binding on each paint target;
  variantSet "wheels"        one option per wheel group: visibility.
Then runs variant_tour_summary to prove every option changes something. Nothing is saved.
"""

from __future__ import annotations

import re
from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Gf = Sdf = Usd = UsdGeom = UsdShade = None

MAX_OPTIONS = 16


def _clean(name: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9_]", "_", str(name)).strip("_") or "Option"
    return ("_" + text) if text[0].isdigit() else text


def _local_specs(stage: Any, prop_path: Any) -> list[str]:
    """Own layers that author this property OUTSIDE any variant (those opinions beat a variant)."""
    found = []
    for layer in stage.GetLayerStack(includeSessionLayers=False):
        if layer.GetPropertyAtPath(prop_path) is not None:
            found.append(layer.GetDisplayName())
    return found


def _write_omnipbr(stage: Any, path: Any, paint: dict[str, Any]) -> None:
    material = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, path.AppendChild("Shader"))
    shader.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
    shader.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
    out = shader.CreateOutput("out", Sdf.ValueTypeNames.Token)
    for output in ("surface", "displacement", "volume"):
        getattr(material, f"Create{output.capitalize()}Output")("mdl").ConnectToSource(out)
    colour = shader.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f)
    colour.Set(Gf.Vec3f(*paint["color"]))
    colour.GetAttr().SetColorSpace("sRGB")
    shader.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(float(paint.get("metallic", 0.6)))
    shader.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(
        float(paint.get("roughness", 0.25)))


def configurator_build(stage: Any, prim_path: str, paints: Any = None, paint_targets: Any = None, wheels: Any = None,
                       select: Any = None, layer: Any = None, menu: Any = "paint", *, undo_stack: Any = None,
                       dry_run: Any = True) -> dict[str, Any]:
    """Build configurator menus on prim_path (the car) in one undoable step. paints = [{'name': 'Alpine_White',
    'color': [0.9, 0.9, 0.88], 'metallic': 0.6, 'roughness': 0.25}, ...] bound on paint_targets (body prims under
    the car, e.g. ['/World/M4/Body']); wheels = {'Sport': '/World/M4/Wheels_Sport', 'Classic': '/World/M4/
    Wheels_Classic'} (groups under the car, one visible per option). select = {'paint': 'Alpine_White', 'wheels':
    'Sport'}. menu names the colour menu (default 'paint'; e.g. 'rim_color' or 'caliper_color' with rim/caliper
    prims as paint_targets: run once per menu). Checks the LIVRPS trap (a local binding/visibility beats a variant)
    before writing; then proves every option changes something. Nothing is saved."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    car = stage.GetPrimAtPath(prim_path) if isinstance(prim_path, str) else None
    if not car:
        return {"ok": False, "error": f"No prim at {prim_path!r}"}
    if car.IsInstanceProxy():
        return {"ok": False, "error": f"{prim_path} is inside an instance: variants cannot be written there"}
    errors: list[str] = []
    menu = _clean(menu) if isinstance(menu, str) and menu.strip() else "paint"
    if menu == "wheels":
        errors.append("menu 'wheels' is the wheel-style menu: pick another name for a colour menu")
    prefix = "Paint_" if menu == "paint" else menu[:1].upper() + menu[1:] + "_"
    blockers: list[dict[str, Any]] = []
    notes: list[str] = []
    paints = paints or []
    wheels = wheels or {}
    if not paints and not wheels:
        return {"ok": False, "error": "Give paints=[...] (with paint_targets) and/or wheels={...}"}
    if not isinstance(paints, list) or len(paints) > MAX_OPTIONS:
        errors.append(f"paints must be a list of up to {MAX_OPTIONS} {{name, color}}")
        paints = []
    clean_paints = []
    for item in paints:
        colour = item.get("color") if isinstance(item, dict) else None
        if not isinstance(colour, (list, tuple)) or len(colour) != 3 or not all(
                isinstance(c, (int, float)) and 0 <= c <= 1 for c in colour):
            errors.append(f"paint {item!r}: color must be [r, g, b] from 0 to 1")
            continue
        clean_paints.append({**item, "name": _clean(item.get("name") or f"Paint{len(clean_paints) + 1}")})
    targets = []
    if clean_paints:
        if not isinstance(paint_targets, list) or not paint_targets:
            errors.append("paint_targets must list the body prims to paint (under the car)")
        for path in paint_targets or []:
            prim = stage.GetPrimAtPath(path) if isinstance(path, str) else None
            if not prim:
                errors.append(f"paint target {path!r} does not exist")
            elif not str(prim.GetPath()).startswith(prim_path + "/") and prim != car:
                errors.append(f"paint target {path} is not under {prim_path}: variant contents only reach the car's "
                              "own prims")
            elif prim.IsInstanceProxy():
                errors.append(f"paint target {path} is inside an instance (greyed in the Stage panel): paint the "
                              "instance's top prim instead, or see instance_edit_help")
            else:
                targets.append(prim)
                rel_path = prim.GetPath().AppendProperty("material:binding")
                local = _local_specs(stage, rel_path)
                if local:
                    blockers.append({"prim": str(prim.GetPath()), "property": "material:binding", "in": local,
                                     "why": "A binding written in your own layer is a LOCAL opinion (L): it beats "
                                            "the variant (V), so the paint menu would change nothing here.",
                                     "fix": "Remove that binding (Property panel > Materials, or delete the "
                                            "material:binding line), then build again."})
                below = sum(1 for p in Usd.PrimRange(prim)
                            if p != prim and UsdShade.MaterialBindingAPI(p).GetDirectBindingRel())
                if below:
                    notes.append(f"{prim.GetPath()}: {below} part(s) below have their own material; the paint is "
                                 "bound 'stronger than descendants' so it still wins on them.")
    wheel_groups: dict[str, Any] = {}
    if wheels:
        if not isinstance(wheels, dict) or len(wheels) > MAX_OPTIONS:
            errors.append("wheels must be {option name: wheel group prim path}")
            wheels = {}
        for name, path in wheels.items():
            prim = stage.GetPrimAtPath(path) if isinstance(path, str) else None
            if not prim or not str(prim.GetPath()).startswith(prim_path + "/"):
                errors.append(f"wheel group {path!r} must exist under {prim_path}")
                continue
            wheel_groups[_clean(name)] = prim
            local = _local_specs(stage, prim.GetPath().AppendProperty("visibility"))
            if local:
                blockers.append({"prim": str(prim.GetPath()), "property": "visibility", "in": local,
                                 "why": "Visibility written in your own layer beats the variant: this wheel group "
                                        "would stay as it is in every option.",
                                 "fix": "Clear the visibility value on that prim (eye icon back to default) first."})
        if len(wheel_groups) == 1:
            notes.append("Only one wheel option: a menu with one choice does nothing. Add the second wheel group.")
    target_layer = stage.GetEditTarget().GetLayer()
    if isinstance(layer, str):
        target_layer = next((l for l in stage.GetLayerStack(includeSessionLayers=False)
                             if l.GetDisplayName() == layer or l.identifier == layer), None)
        if target_layer is None:
            errors.append(f"layer {layer!r} is not in the layer stack")
    existing = [n for n in (menu, "wheels") if car.GetVariantSets().HasVariantSet(n)
                and ((n == menu and clean_paints) or (n == "wheels" and wheel_groups))]
    if existing:
        errors.append(f"{prim_path} already has variant set(s) {existing}: edit them with variant_* tools, or "
                      "remove them first")
    select = select if isinstance(select, dict) else {}
    looks = car.GetPath().AppendChild("Looks")
    plan = {"car": prim_path, "file": target_layer.GetDisplayName() if target_layer else None,
            "menu": menu, "materials": [str(looks.AppendChild(prefix + p["name"])) for p in clean_paints],
            "paint_options": [p["name"] for p in clean_paints], "paint_targets": [str(t.GetPath()) for t in targets],
            "wheel_options": list(wheel_groups),
            "combinations": max(1, len(clean_paints)) * max(1, len(wheel_groups))}
    if errors or blockers:
        return {"ok": False, "written": False, "plan": plan, "errors": errors, "blockers": blockers, "notes": notes,
                "error": (errors or [b["why"] for b in blockers])[0]}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan, "notes": notes,
                "note": "Preview: dry_run=False writes the materials and both menus (one undoable edit, not saved), "
                        "then checks every option."}
    from .kit_commands import run_undoable

    def write() -> None:
        vsets = car.GetVariantSets()
        if clean_paints:
            for paint in clean_paints:
                _write_omnipbr(stage, looks.AppendChild(prefix + paint["name"]), paint)
            vset = vsets.AddVariantSet(menu)
            for paint in clean_paints:
                vset.AddVariant(paint["name"])
                vset.SetVariantSelection(paint["name"])
                material = UsdShade.Material(stage.GetPrimAtPath(looks.AppendChild(prefix + paint["name"])))
                with vset.GetVariantEditContext():
                    for target in targets:
                        UsdShade.MaterialBindingAPI.Apply(target).Bind(
                            material, UsdShade.Tokens.strongerThanDescendants)
            first = clean_paints[0]["name"]
            wanted = _clean(select.get(menu, first))
            vset.SetVariantSelection(wanted if wanted in plan["paint_options"] else first)
        if wheel_groups:
            vset = vsets.AddVariantSet("wheels")
            for name in wheel_groups:
                vset.AddVariant(name)
                vset.SetVariantSelection(name)
                with vset.GetVariantEditContext():
                    for other, group in wheel_groups.items():
                        UsdGeom.Imageable(group).CreateVisibilityAttr().Set(
                            UsdGeom.Tokens.inherited if other == name else UsdGeom.Tokens.invisible)
            first = next(iter(wheel_groups))
            wanted = _clean(select.get("wheels", first))
            vset.SetVariantSelection(wanted if wanted in wheel_groups else first)

    old_target = stage.GetEditTarget()
    try:
        stage.SetEditTarget(Usd.EditTarget(target_layer))
        kwargs = {"stack": undo_stack} if undo_stack is not None else {}
        run_undoable(f"Configurator on {car.GetName()}", stage, [prim_path], write, **kwargs)
    except Exception as exc:  # noqa: BLE001 - rolled back
        return {"ok": False, "written": False, "plan": plan, "error": f"{type(exc).__name__}: {exc}"[:400]}
    finally:
        stage.SetEditTarget(old_target)
    from .variant_tour import variant_tour_summary

    tour = variant_tour_summary(stage, prim_path)
    broken = [f"{m['variant_set']}={r['option']}" for m in tour.get("menus", []) for r in m["options"]
              if r.get("problem") or r.get("error")]
    return {"ok": not broken, "dry_run": False, "written": True, "plan": plan, "notes": notes,
            "check": tour.get("plain"), "broken_options": broken,
            "note": "Built (not saved). In Composer: select the car > Property panel > Variants to switch; "
                    "variant_tour takes a picture of each option. scene_undo_last undoes the whole build."}
