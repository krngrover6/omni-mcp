"""unused_cleanup: find what nothing uses any more (materials no part is bound to, empty group prims) and, only with
dry_run=False, delete it from YOUR files.

Why (CAD-to-USD project, 2026-12-03): material_dedupe rebinds Carpaint_03's users to Carpaint_02 and leaves
Carpaint_03 unused; deleting it was a hand step. In the digital-twin course the Stage panel also collected empty
Scopes/Xforms after moves. This lists those leftovers and removes them safely.

Safety rules:
- Only prims DEFINED in the scene's own layer stack (root + sublayers) are offered: a material inside a referenced
  asset (nova_master's 223 converter copies) cannot be deleted from here and is never touched.
- "Unused" = no relationship anywhere in the stage targets the prim or anything inside it (material:binding, collection
  bindings, any rel), searched through instance proxies; a material whose shader is the target of a connection from
  outside is kept too.
- Never offered: the defaultPrim, root prims, Kit/Composer helpers (/OmniverseKit_*, /Render, /Viewport_Waypoints,
  /Environment), prims with references/payloads/variants/inherits, prims with authored attributes other than
  transforms and visibility.
- Deleting removes the prim's specs from every own layer that has one, one undoable edit per layer (Ctrl+Z-able via
  scene_undo_last). Nothing is saved.
"""

from __future__ import annotations

from typing import Any

try:
    from pxr import Sdf, Usd, UsdGeom, UsdShade
except ImportError:  # pragma: no cover
    Sdf = Usd = UsdGeom = UsdShade = None

MAX_LISTED = 100
_HELPER_ROOTS = ("/OmniverseKit", "/Render", "/Viewport_Waypoints", "/Environment")
_HARMLESS_ATTRS = ("xformOp:", "xformOpOrder", "visibility", "purpose", "kind")


def _targeted(stage: Any) -> set[str]:
    """Every path some relationship targets, and every attribute connection source prim (instance proxies too)."""
    targets: set[str] = set()
    for prim in Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        for rel in prim.GetRelationships():
            for target in rel.GetTargets():
                targets.add(str(target.GetPrimPath()))
        if prim.IsA(UsdShade.Shader) or prim.IsA(UsdShade.Material) or prim.IsA(UsdShade.NodeGraph):
            for attr in prim.GetAttributes():
                for source in attr.GetConnections():
                    targets.add(str(source.GetPrimPath()) + "#from:" + str(prim.GetPath()))
    return targets


def _used(path: str, targets: set[str]) -> bool:
    """Something targets the prim itself or a prim inside it (a connection from inside the prim does not count)."""
    inside = path + "/"
    for target in targets:
        plain, _, source = target.partition("#from:")
        if plain == path or plain.startswith(inside):
            if source and (source == path or source.startswith(inside)):
                continue  # the material's own network wiring
            return True
    return False


def _own_def_layers(prim: Any, own: set[str]) -> tuple[list[Any], bool]:
    """(own layers with a spec for this prim, whether the DEFINING spec is in an own layer)."""
    stack = prim.GetPrimStack()
    defining = next((s for s in stack if s.specifier == Sdf.SpecifierDef), None)
    layers = []
    for spec in stack:
        if spec.layer.identifier in own and spec.layer not in layers:
            layers.append(spec.layer)
    return layers, bool(defining is not None and defining.layer.identifier in own)


def _protected(prim: Any, stage: Any) -> str | None:
    path = str(prim.GetPath())
    default = stage.GetDefaultPrim()
    if default and prim == default:
        return "defaultPrim"
    if prim.GetParent() == stage.GetPseudoRoot():
        return "root prim"
    if path.startswith(_HELPER_ROOTS):
        return "app helper"
    if prim.IsInstanceProxy() or prim.IsInPrototype():
        return "inside an instance"
    if prim.HasAuthoredReferences() or prim.HasAuthoredPayloads() or prim.HasVariantSets() or \
            prim.HasAuthoredInherits() or prim.HasAuthoredSpecializes():
        return "has a composition arc"
    return None


def _empty_group(prim: Any) -> bool:
    if prim.GetTypeName() not in ("", "Xform", "Scope"):
        return False
    if list(prim.GetAllChildren()):
        return False
    for prop in prim.GetAuthoredProperties():
        if not prop.GetName().startswith(_HARMLESS_ATTRS):
            return False
    return True


def unused_cleanup(stage: Any, root_path: Any = None, kinds: Any = None, keep: Any = None, *,
                   undo_stack: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """List leftovers nothing uses: materials no prim is bound to (kinds 'materials') and empty Xform/Scope/typeless
    prims with no children (kinds 'empty'), defined in YOUR scene files only. dry_run=False deletes them from every
    own layer that has them (one undoable edit per file; nothing saved). keep = paths to leave alone. Materials or
    prims inside referenced assets are never touched."""
    if Usd is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    wanted = {"materials", "empty"} if kinds is None else set(kinds if isinstance(kinds, (list, tuple)) else [kinds])
    if not wanted or wanted - {"materials", "empty"}:
        return {"ok": False, "error": "kinds must be 'materials' and/or 'empty'"}
    keep_set = {k for k in (keep or []) if isinstance(k, str)}
    start = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    own = {layer.identifier for layer in stage.GetLayerStack(includeSessionLayers=False)}
    targets = _targeted(stage)
    found, skipped = [], {"inside_assets": 0, "protected": 0}
    for prim in Usd.PrimRange(start):
        path = str(prim.GetPath())
        kind = None
        if "materials" in wanted and prim.IsA(UsdShade.Material):
            kind = "material"
        elif "empty" in wanted and _empty_group(prim):
            kind = "empty prim"
        if kind is None or path in keep_set:
            continue
        if kind == "material" and _used(path, targets):
            continue
        if kind == "empty prim" and _used(path, targets):
            continue
        why = _protected(prim, stage)
        if why:
            skipped["protected"] += 1
            continue
        layers, mine = _own_def_layers(prim, own)
        if not mine:
            skipped["inside_assets"] += 1
            continue
        found.append({"path": path, "what": kind, "in_files": [layer.GetDisplayName() for layer in layers],
                      "_layers": layers})
    # A material inside an unused group is deleted with the group: drop children of listed prims.
    listed = {row["path"] for row in found}
    found = [row for row in found if not any(row["path"].startswith(p + "/") for p in listed if p != row["path"])]
    public = [{k: v for k, v in row.items() if k != "_layers"} for row in found]
    result: dict[str, Any] = {
        "ok": True, "unused": public[:MAX_LISTED], "count": len(public),
        "materials": sum(1 for r in public if r["what"] == "material"),
        "empty_prims": sum(1 for r in public if r["what"] == "empty prim"),
        "skipped_inside_assets": skipped["inside_assets"], "skipped_protected": skipped["protected"],
        "plain": (f"{len(public)} leftover(s) in your files nothing uses" if public else
                  "Nothing unused in your files")
                 + (f"; {skipped['inside_assets']} more inside referenced assets (never touched here)."
                    if skipped["inside_assets"] else "."),
    }
    if not public:
        result["read_only"] = True
        return result
    if dry_run is not False:
        result.update(dry_run=True, written=False,
                      note="Preview: dry_run=False deletes these from your files (one undoable edit per file; "
                           "scene_undo_last brings them back). Nothing is saved. keep=[paths] leaves some alone.")
        return result
    from .kit_commands import run_undoable

    by_layer: dict[str, tuple[Any, list[str]]] = {}
    for row in found:
        for layer in row["_layers"]:
            by_layer.setdefault(layer.identifier, (layer, []))[1].append(row["path"])
    deleted, problems = [], []
    old_target = stage.GetEditTarget()
    for _, (layer, paths) in by_layer.items():
        if not layer.permissionToEdit:
            problems.append({"file": layer.GetDisplayName(), "error": "file is read-only"})
            continue

        def remove(layer: Any = layer, paths: list[str] = paths) -> None:
            for text in paths:
                spec = layer.GetPrimAtPath(text)
                if spec is None:
                    continue
                parent = spec.nameParent or layer.pseudoRoot
                del parent.nameChildren[spec.name]

        try:
            stage.SetEditTarget(Usd.EditTarget(layer))
            kwargs = {"stack": undo_stack} if undo_stack is not None else {}
            run_undoable(f"Delete {len(paths)} unused prim(s) in {layer.GetDisplayName()}", stage, paths, remove,
                         **kwargs)
            deleted.append({"file": layer.GetDisplayName(), "deleted": paths})
        except Exception as exc:  # noqa: BLE001
            problems.append({"file": layer.GetDisplayName(), "error": f"{type(exc).__name__}: {exc}"[:300]})
        finally:
            stage.SetEditTarget(old_target)
    still_there = [row["path"] for row in found if stage.GetPrimAtPath(row["path"])]
    result.update(dry_run=False, written=bool(deleted), deleted=deleted, problems=problems,
                  still_there=still_there,
                  note="Deleted from your files (not saved). scene_undo_last undoes one file at a time.")
    return result
