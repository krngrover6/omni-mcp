"""layer_organize_plan: sort what one layer writes into workstreams (one team = one layer), as a plan.

Composer writes every click into the layer that has the pen; after a while the root layer mixes materials,
positions, lights and physics. The Learn OpenUSD "workstreams" idea: give each kind of work its own sublayer so
teams do not overwrite each other and a layer can be muted to compare. This tool reads one layer and counts its
opinions by workstream:
  looks     materials, shaders, material bindings, display colour/opacity
  layout    transforms (xformOp*), visibility, active, instanceable
  lighting  lights (UsdLux prims) and their settings
  cameras   camera prims
  physics   physics/PhysX schemas and attributes, joints
  geometry  mesh data (points, faces, normals, UVs, extent), shapes' sizes
  other     everything else (custom attributes, metadata-only overs, ...)
and suggests target sublayers. Nothing is moved (scene_move_opinions moves opinions when you decide). Read-only.
"""
from __future__ import annotations

import os
from typing import Any

try:
    from pxr import Sdf
except ImportError:  # pragma: no cover
    Sdf = None

LIGHT_TYPES = {"DistantLight", "DomeLight", "DomeLight_1", "RectLight", "SphereLight", "DiskLight", "CylinderLight",
               "PortalLight", "GeometryLight"}
GEOM_ATTRS = {"points", "faceVertexCounts", "faceVertexIndices", "normals", "extent", "size", "radius", "height",
              "axis", "subdivisionScheme", "orientation", "doubleSided", "holeIndices", "cornerIndices",
              "cornerSharpnesses", "creaseIndices", "creaseLengths", "creaseSharpnesses", "widths"}
SUGGESTED = {"looks": "looks.usda", "layout": "layout.usda", "lighting": "lighting.usda", "cameras": "cameras.usda",
             "physics": "physics.usda", "geometry": "(keep with the asset / root)", "other": "(keep in root)"}


def _owner_type(layer: Any, prim_path: Any) -> str:
    spec = layer.GetPrimAtPath(prim_path)
    return spec.typeName if spec else ""


def _workstream_for(prop_name: str, prim_type: str) -> str:
    if prim_type in LIGHT_TYPES or prim_type.endswith("Light"):
        return "lighting"
    if prim_type == "Camera":
        return "cameras"
    if prim_type in ("Material", "Shader", "NodeGraph"):
        return "looks"
    if prop_name.startswith("material:binding") or prop_name in ("primvars:displayColor", "primvars:displayOpacity"):
        return "looks"
    if prop_name.startswith(("xformOp", "visibility")) or prop_name == "xformOpOrder":
        return "layout"
    if prop_name.startswith(("physics:", "physx", "physxCollision", "physxRigidBody", "drive:", "limit:")):
        return "physics"
    if prim_type.endswith("Joint") or prim_type == "PhysicsScene":
        return "physics"
    if prop_name in GEOM_ATTRS or prop_name.startswith("primvars:st") or prop_name.startswith("primvars:normals"):
        return "geometry"
    return "other"


def layer_organize_plan(stage: Any, layer: Any = None, limit: Any = 8) -> dict[str, Any]:
    """Count what one layer (default: the root layer; or a file name from the Layer panel) writes, by workstream
    (looks, layout, lighting, cameras, physics, geometry, other), with example paths and a suggested sublayer
    for each. A plan only: nothing is moved. Read-only."""
    stack = stage.GetLayerStack(includeSessionLayers=False)
    target = stage.GetRootLayer()
    if layer:
        key = str(layer).replace("\\", "/").lower()
        found = [lyr for lyr in stack if os.path.basename((lyr.realPath or lyr.identifier)).lower() == key
                 or (lyr.realPath or lyr.identifier).replace("\\", "/").lower().endswith(key)
                 or lyr.identifier.lower().endswith(":" + key)]
        if not found:
            return {"ok": False, "error": f"{layer!r} is not in the layer stack",
                    "layers": [os.path.basename(lyr.realPath or lyr.identifier) for lyr in stack]}
        target = found[0]
    buckets: dict[str, dict[str, Any]] = {}
    prim_kinds: dict[str, set] = {}

    def add(ws: str, path: str) -> None:
        b = buckets.setdefault(ws, {"opinions": 0, "examples": []})
        b["opinions"] += 1
        if len(b["examples"]) < max(1, int(limit)):
            b["examples"].append(path)

    def visit(path: Any) -> None:
        if str(path).startswith("/OmniverseKit_") or str(path).startswith("/Render"):
            return
        if path.IsPrimPath():
            spec = target.GetPrimAtPath(path)
            if spec:
                # prim-level settings (metadata), e.g. the 56 'instanceable = true' fence overs in FactoryProps
                if spec.HasInfo("instanceable") or spec.HasInfo("active"):
                    add("layout", f"{path} ({'instanceable' if spec.HasInfo('instanceable') else 'active'})")
                if spec.HasInfo("kind"):
                    add("other", f"{path} (kind)")
            if spec and spec.specifier == Sdf.SpecifierDef and spec.typeName:
                ws = _workstream_for("", spec.typeName)
                if ws != "other":
                    prim_kinds.setdefault(ws, set()).add(str(path))
            return
        if not path.IsPropertyPath():
            return
        prim_type = _owner_type(target, path.GetPrimPath())
        ws = _workstream_for(path.name, prim_type)
        add(ws, str(path))

    target.Traverse(Sdf.Path.absoluteRootPath, visit)
    total = sum(b["opinions"] for b in buckets.values())
    rows = []
    for ws in ("looks", "layout", "lighting", "cameras", "physics", "geometry", "other"):
        if ws in buckets or ws in prim_kinds:
            b = buckets.get(ws, {"opinions": 0, "examples": []})
            rows.append({"workstream": ws, "opinions": b["opinions"], "prims_defined": len(prim_kinds.get(ws, ())),
                         "share_pct": round(100 * b["opinions"] / total, 1) if total else 0.0,
                         "suggested_layer": SUGGESTED[ws], "examples": b["examples"]})
    mixed = [r for r in rows if r["workstream"] in ("looks", "layout", "lighting", "physics", "cameras")
             and (r["opinions"] or r["prims_defined"])]
    name = os.path.basename(target.realPath or target.identifier)
    return {"ok": True, "read_only": True, "layer": name, "opinions": total, "workstreams": rows,
            "plain": (f"{name} mixes {len(mixed)} workstream(s) ("
                      + ", ".join(f"{r['workstream']} {r['opinions']}" for r in mixed)
                      + "): splitting them into sublayers lets each team edit and mute its own part."
                      if len(mixed) > 1 else f"{name} holds one kind of work: nothing to split."),
            "how": ["Layer panel > right-click the root > Create Sublayer for each suggested file (answer No to "
                    "'transfer content').",
                    "Move the opinions with scene_move_opinions (preview first), or from now on put the pen on "
                    "the right sublayer before you click.",
                    "Remember: the root layer is the strongest; a sublayer's value hides only if the root also "
                    "writes the same property (layer_dead_opinions shows it)."],
            "words": "Workstream = one kind of work done by one person or team (looks, layout, lighting...)."}
