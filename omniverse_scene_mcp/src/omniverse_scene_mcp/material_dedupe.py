"""material_dedupe: find materials that are identical copies (Composer makes a new one on every drag) and rebind their
users to one keeper.

Why (CAD-to-USD project, 2026-11-30): dragging the same Carpaint from the Materials browser twice made
/World/Looks/Carpaint_03, an exact copy of Carpaint_02 (same MDL file, same sub-material, no changed inputs). Copies
make scenes heavier and editing confusing (change the paint on one part, the "same" paint elsewhere does not follow).
NVIDIA's Scene Optimizer can also dedupe, but it rewrites much more at once; this only rebinds.

"Identical" = the whole shader network under the material, read relative to the material: each shader's type,
info:* identity (MDL file + sub-identifier, or info:id), every input value and connection (paths made relative), and
the material's output connections. Names and locations of the materials don't matter. Materials that differ in only
one or two input values are reported as "near copies" (info only, never merged).

Applying reuses asset_edit.material_replace (bindings written as overrides in the authoring layer or `layer`; asset
files untouched; each duplicate is one undoable edit). The now-unused copies are listed, not deleted: deleting is
the user's own step (Stage panel > right-click > Delete).
"""

from __future__ import annotations

from typing import Any

try:
    from pxr import Sdf, Usd, UsdShade
except ImportError:  # pragma: no cover
    Sdf = Usd = UsdShade = None

MAX_MATERIALS = 2000
NEAR_COPY_MAX_DIFFS = 2


def _value_text(value: Any) -> str:
    if isinstance(value, Sdf.AssetPath):
        return f"@{value.path}@"
    if isinstance(value, float):
        return repr(round(value, 6))
    if hasattr(value, "__len__") and not isinstance(value, str) and len(value) <= 16:
        try:
            return repr(tuple(round(v, 6) if isinstance(v, float) else v for v in value))
        except TypeError:
            pass
    return repr(value)


def _numbers(text: Any) -> list[float] | None:
    import ast

    try:
        value = ast.literal_eval(text) if isinstance(text, str) else None
    except (ValueError, SyntaxError):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    if isinstance(value, tuple) and value and all(isinstance(v, (int, float)) for v in value):
        return [float(v) for v in value]
    return None


def _close(a: Any, b: Any) -> bool:
    """Both numeric and within 2% (or 0.01 absolute): almost equal, likely an accidental difference."""
    na, nb = _numbers(a), _numbers(b)
    if na is None or nb is None or len(na) != len(nb):
        return False
    return all(abs(x - y) <= max(0.01, 0.02 * max(abs(x), abs(y))) for x, y in zip(na, nb))


def _relative(path: Any, root: Any) -> str:
    text, base = str(path), str(root)
    return "~" + text[len(base):] if text == base or text.startswith(base + "/") or text.startswith(base + ".") \
        else text


def fingerprint(material: Any) -> dict[str, str]:
    """{'<relative prim>.<attribute>': value-or-connection} for the material and every prim under it."""
    root = material.GetPath()
    facts: dict[str, str] = {}
    for prim in Usd.PrimRange(material):
        rel_prim = _relative(prim.GetPath(), root)
        if prim != material:
            facts[f"{rel_prim}#type"] = prim.GetTypeName()
        for attr in prim.GetAttributes():
            name = attr.GetName()
            if not (name.startswith(("inputs:", "info:", "outputs:")) or prim != material and name.startswith("info")):
                continue
            sources = attr.GetConnections()
            if sources:
                facts[f"{rel_prim}.{name}"] = "->" + ",".join(sorted(_relative(s, root) for s in sources))
            elif attr.HasAuthoredValue():
                facts[f"{rel_prim}.{name}"] = _value_text(attr.Get())
    return facts


def _users(stage: Any, start: Any) -> dict[str, list[str]]:
    users: dict[str, list[str]] = {}
    for prim in Usd.PrimRange(start, Usd.TraverseInstanceProxies()):
        if not prim.HasAPI(UsdShade.MaterialBindingAPI):
            continue
        rel = UsdShade.MaterialBindingAPI(prim).GetDirectBindingRel()
        for target in (rel.GetTargets() if rel else []):
            users.setdefault(str(target), []).append(str(prim.GetPath()))
    return users


def _definition(material: Any, own: set[str]) -> tuple[str, bool]:
    """(file that DEFINES the material, whether that file is one of the scene's own layers, not a referenced asset)."""
    stack = material.GetPrimStack()
    spec = next((s for s in stack if s.specifier == Sdf.SpecifierDef), stack[0] if stack else None)
    if spec is None:
        return "?", False
    return spec.layer.GetDisplayName(), spec.layer.identifier in own


def material_dedupe(stage: Any, root_path: Any = None, keep: Any = None, layer: Any = None,
                    include_asset_copies: bool = False, *, undo_stack: Any = None,
                    dry_run: Any = True) -> dict[str, Any]:
    """Find materials that are identical copies (same shader network, e.g. Composer's Carpaint_03 made by dragging
    Carpaint_02 a second time) and, with dry_run=False, rebind every part that uses a copy to one keeper (the copy
    with most users, or `keep`), as overrides in the authoring layer or `layer`. By default only copies defined in
    YOUR scene files are merged; copies inside referenced assets (e.g. a CAD converter's per-part copies) are listed
    and merged only with include_asset_copies=True. root_path limits where materials are looked for. Near copies
    (1-2 almost-equal values) are only reported. Copies left unused are listed for you to delete by hand."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    materials = [p for p in Usd.PrimRange(start, Usd.TraverseInstanceProxies()) if p.IsA(UsdShade.Material)]
    if len(materials) > MAX_MATERIALS:
        materials = materials[:MAX_MATERIALS]
    prints = {str(m.GetPath()): fingerprint(m) for m in materials}
    users = _users(stage, stage.GetPseudoRoot())  # a material's users may live anywhere in the scene
    own = {layer_.identifier for layer_ in stage.GetLayerStack(includeSessionLayers=False)}
    groups: dict[tuple, list[str]] = {}
    for path, facts in prints.items():
        if facts:  # an empty material has nothing to compare
            groups.setdefault(tuple(sorted(facts.items())), []).append(path)
    duplicate_groups = []
    for paths in groups.values():
        if len(paths) < 2:
            continue
        if isinstance(keep, str) and keep in paths:
            keeper = keep
        else:
            keeper = max(paths, key=lambda p: (len(users.get(p, [])), -len(p), [-ord(c) for c in p]))
        copies = [p for p in sorted(paths) if p != keeper]
        rows = []
        for p in copies:
            file_name, mine = _definition(stage.GetPrimAtPath(p), own)
            rows.append({"material": p, "users": len(users.get(p, [])), "used_by": users.get(p, [])[:5],
                         "defined_in": file_name, "in_your_files": mine})
        duplicate_groups.append({
            "keep": keeper, "keep_users": len(users.get(keeper, [])), "copies": rows,
            "shader": next((v for k, v in prints[keeper].items() if k.endswith("info:mdl:sourceAsset:subIdentifier")
                            or k.endswith(".info:id")), None)})
    near = []
    # One representative per group of exact copies, so a near pair is reported once, not once per copy.
    copies_of = {c["material"] for g in duplicate_groups for c in g["copies"]}
    names = [p for p in prints if prints[p] and p not in copies_of]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            fa, fb = prints[a], prints[b]
            if {k for k in fa if k.endswith("#type")} != {k for k in fb if k.endswith("#type")}:
                continue
            identity = [k for k in set(fa) | set(fb) if ".info:" in k]
            if any(fa.get(k) != fb.get(k) for k in identity):
                continue  # different MDL file / shader: not the same material at all
            diffs = sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))
            # Seen on nova_opt.usda: CAD materials that differ only in diffuseColor (red vs blue) are simply different
            # materials. A near copy is one whose differing values are ALMOST equal: that is what an accident looks like.
            if 0 < len(diffs) <= NEAR_COPY_MAX_DIFFS and all(_close(fa.get(d), fb.get(d)) for d in diffs):
                near.append({"materials": [a, b], "differ_in": [
                    {"setting": d.split(".", 1)[-1], a: fa.get(d, "(not set)"), b: fb.get(d, "(not set)")}
                    for d in diffs]})
    all_copies = [c for g in duplicate_groups for c in g["copies"]]
    copies_total = len(all_copies)
    mine = [c for c in all_copies if c["in_your_files"]]
    in_assets = [c for c in all_copies if not c["in_your_files"]]
    plain = "No exact copies: every material is different."
    if copies_total:
        plain = (f"{len(mine)} copy/copies in your own scene files"
                 + (f" (e.g. {mine[0]['material']} = copy of another material)" if mine else "")
                 + f"; {len(in_assets)} more inside referenced assets"
                 + (f" ({sum(1 for c in in_assets if c['users'])} of them used by parts)." if in_assets else "."))
    # Most useful first: groups with a copy in the user's own files, then by how many parts use the copies.
    duplicate_groups.sort(key=lambda g: (not any(c["in_your_files"] for c in g["copies"]),
                                         -sum(c["users"] for c in g["copies"])))
    result: dict[str, Any] = {
        "ok": True, "materials_checked": len(prints), "copies": copies_total,
        "copies_in_your_files": len(mine), "copies_inside_assets": len(in_assets),
        "duplicate_groups": duplicate_groups[:30], "near_copies": near[:20], "plain": plain,
    }
    if in_assets:
        result["asset_copies_note"] = (
            "Copies inside a referenced asset were made by whoever built that asset (e.g. a CAD converter gives each "
            "part its own copy). Merging them writes one override per part into your file; fine, but it is a big "
            "change: include_asset_copies=True does it. Fixing the asset itself is cleaner.")
    if near:
        result["near_copies_note"] = ("Near copies differ in 1-2 settings, so they look different: not merged. If "
                                      "the difference is an accident, set it equal and run this again.")
    if not copies_total:
        result["read_only"] = True
        return result
    if dry_run is not False:
        result.update(dry_run=True, written=False,
                      note="Preview: dry_run=False rebinds every part that uses a copy to the keeper (overrides in the "
                           "authoring layer; asset files untouched). The copies stay in the scene, unused, for you "
                           "to delete by hand.")
        return result
    from .asset_edit import material_replace

    applied, problems = [], []
    for group in duplicate_groups:
        for copy in group["copies"]:
            if not copy["users"] or not (copy["in_your_files"] or include_asset_copies is True):
                continue
            done = material_replace(stage, copy["material"], group["keep"], layer=layer,
                                    undo_stack=undo_stack, dry_run=False)
            row = {"from": copy["material"], "to": group["keep"],
                   "result": done.get("error") or done.get("next_step")}
            for key in ("fix", "warning"):
                if done.get(key):
                    row[key] = done[key]
            (applied if done.get("ok") and done.get("written") else problems).append(row)
    after = _users(stage, stage.GetPseudoRoot())
    unused = [c["material"] for c in all_copies if c["in_your_files"] and not after.get(c["material"])]
    result.update(dry_run=False, written=bool(applied), rebound=applied, problems=problems,
                  now_unused=unused,
                  note=("Each rebind is one undoable edit. Nothing was saved. The copies listed in now_unused are "
                        "not used any more: delete them yourself (Stage panel > right-click > Delete) if you like, "
                        "then save."))
    return result
