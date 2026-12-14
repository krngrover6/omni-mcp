"""rename_impact: before you rename, move (reparent) or delete a prim in Composer, see what points at it.

A prim's path is its address. Renaming it changes the address, and everything that wrote the OLD address keeps
the old one unless the rename updates it too:
  - relationships that target it or something inside it (material bindings, physics joints body0/body1,
    collections and light links, camera/skeleton bindings, any custom rel),
  - shader/attribute connections into it (a material's shaders are connected by path),
  - other layers of the Layer panel that hold notes (overs) for that path: left behind they do nothing,
  - the file's defaultPrim and Composer's saved viewport camera.
It also says when a rename is impossible here: instance proxies (inside an instance), and prims that come from a
referenced/payloaded file (their real spec lives in that other file; only the top prim that holds the arc can be
renamed in this file). Read-only.
"""
from __future__ import annotations

import os
from typing import Any

try:
    from pxr import Sdf, Usd
except ImportError:  # pragma: no cover
    Sdf = Usd = None

MAX_LIST = 60


def _name(layer: Any) -> str:
    if layer.anonymous:
        return layer.identifier.rsplit(":", 1)[-1]
    return os.path.basename(layer.realPath or layer.identifier)


def rename_impact(stage: Any, path: Any, new_name: Any = None) -> dict[str, Any]:
    """What points at this prim (or anything inside it) and would break if you rename, move or delete it: rel
    targets (materials, joints, collections, light links...), shader connections, overs in other layers,
    defaultPrim, Composer's bound viewport camera; plus blockers (instance proxy, prim defined in a referenced
    file). new_name only shapes the advice. Read-only."""
    if not isinstance(path, str) or not path.startswith("/"):
        return {"ok": False, "error": "give path: a prim path like /World/Car/Wheel_FL"}
    prim = stage.GetPrimAtPath(path)
    if not prim:
        return {"ok": False, "error": f"No prim at {path}"}
    sdf_path = prim.GetPath()
    blockers: list[str] = []
    if prim.IsInstanceProxy():
        blockers.append("It is inside an instance (an instance proxy): it cannot be renamed or deleted here. "
                        "Edit the asset file, or make the instance editable first (untick Instanceable).")
    stack = stage.GetLayerStack(includeSessionLayers=False)
    local = {lyr.identifier for lyr in stack}
    specs = prim.GetPrimStack()
    local_specs = [s for s in specs if s.layer.identifier in local and s.path == sdf_path]
    defining_local = any(s.specifier == Sdf.SpecifierDef for s in local_specs)
    if specs and not local_specs:
        blockers.append("Every note about it lives in another file (it comes through a reference or payload). "
                        "Rename the top prim that holds the reference, or change the asset file itself.")
    elif not defining_local and specs:
        outside = sorted({_name(s.layer) for s in specs if s.layer.identifier not in local})
        blockers.append(f"It is DEFINED in another file ({', '.join(outside[:3])}); this file only has overs. "
                        "Renaming here would only rename the overs, and they would then point at nothing.")
    layers_with_notes = []
    for lyr in stack:
        count = 0

        def tally(p: Any) -> None:
            nonlocal count
            if p.HasPrefix(sdf_path):
                count += 1
        spec = lyr.GetPrimAtPath(sdf_path)
        if spec:
            lyr.Traverse(sdf_path, tally)
            layers_with_notes.append({"layer": _name(lyr), "specs": count,
                                      "kind": "def" if spec.specifier == Sdf.SpecifierDef else
                                      "over" if spec.specifier == Sdf.SpecifierOver else "class"})
    pointers, connections = [], []
    for other in stage.TraverseAll():
        for rel in other.GetRelationships():
            for t in rel.GetTargets():
                if t.HasPrefix(sdf_path) and not other.GetPath().HasPrefix(sdf_path):
                    pointers.append({"from": f"{other.GetPath()}.{rel.GetName()}", "to": str(t),
                                     "what": _rel_kind(rel.GetName())})
        for attr in other.GetAttributes():
            if not attr.HasAuthoredConnections():
                continue
            for src in attr.GetConnections():
                if src.HasPrefix(sdf_path) and not other.GetPath().HasPrefix(sdf_path):
                    connections.append({"from": f"{other.GetPath()}.{attr.GetName()}", "to": str(src)})
        if len(pointers) + len(connections) > 5000:
            break
    root = stage.GetRootLayer()
    extra = []
    if root.defaultPrim and sdf_path == Sdf.Path("/" + root.defaultPrim):
        extra.append("It is the file's defaultPrim: anything that references this file without a prim path "
                     "would bring in nothing after a rename. Update defaultPrim too.")
    cam = dict(root.customLayerData or {}).get("cameraSettings") or {}
    bound = cam.get("boundCamera") if isinstance(cam, dict) else None
    if bound and Sdf.Path(str(bound)).HasPrefix(sdf_path):
        extra.append("Composer's viewport was looking through this camera when the file was saved.")
    internal = sum(1 for p in Usd.PrimRange(prim) for _r in p.GetRelationships() if any(
        t.HasPrefix(sdf_path) for t in _r.GetTargets()))
    risk = len(pointers) + len(connections) + max(0, len(layers_with_notes) - 1) + len(extra)
    verdict = ("blocked" if blockers else "safe" if risk == 0 else "check")
    target = f"{sdf_path.GetParentPath().AppendChild(str(new_name))}" if new_name else "the new path"
    out = {"ok": True, "read_only": True, "prim": path, "verdict": verdict, "blockers": blockers,
           "pointed_at_by": pointers[:MAX_LIST], "pointer_count": len(pointers),
           "connections_into_it": connections[:MAX_LIST], "connection_count": len(connections),
           "layers_with_notes": layers_with_notes, "other": extra,
           "inside_links_that_move_with_it": internal,
           "plain": (f"Blocked: {blockers[0]}" if blockers else
                     f"Safe: nothing outside points at {sdf_path.name}." if verdict == "safe" else
                     f"{len(pointers)} pointer(s) and {len(connections)} connection(s) from outside point at "
                     f"{sdf_path.name}; {len(layers_with_notes)} layer(s) hold notes for it."),
           "advice": [
               f"Rename with Composer's own Rename (right-click in Stage, or F2) so it can update what it knows; "
               f"then run rename_impact again on {target} and layer_dead_opinions on each layer listed: "
               "anything still using the old path shows up there.",
               "Links INSIDE the prim (its own material binding to its own Looks, for example) move with it."]}
    return out


def _rel_kind(name: str) -> str:
    if name.startswith("material:binding"):
        return "material binding"
    if name in ("physics:body0", "physics:body1"):
        return "physics joint body"
    if name.startswith("collection:") or name.endswith(":includes") or name.endswith(":excludes"):
        return "collection / light link membership"
    if name.startswith("skel:"):
        return "skeleton binding"
    if name == "proxyPrim":
        return "proxy prim"
    if name.startswith("physics:filteredPairs") or "filtered" in name.lower():
        return "physics filtered pair"
    return "relationship"
