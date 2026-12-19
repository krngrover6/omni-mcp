"""Course step 4 (NVIDIA "Getting Started With Isaac Sim" 6.2, module "Authoring SimReady Assets"): prop tools.

- inertia_for (T19): solid vs hollow sphere / box / cylinder inertia, and which one the course chose (the ball's
  1.056e-4 = 2/3 m r^2, a thin shell).
- prop_check (T17): the course's check_asset.py + review prompt as one read-only report on a prop file or prim.
- collider_fit_check (T20): collider vs the visible shape: convex hull on a hollow object (fills the basket), rest
  offsets that float things (the vendor floor's 8 mm -> ball at z 0.068).
- scale_trap_check (T21): a prim that references an asset and authors its own xformOpOrder hides the asset's own
  scale op (the course's 25 m teddy). Also part of units_check's result.
- heavy_dynamic_support (T22) lives in debug_trainer (scene_diagnose).
- scene_contract_check + path_usage_find (T23): the playroom's prim-path contract (check_playroom.py) + labels,
  and every course script that uses a path (rename /World/Ball120 safely).
- isaac_launch (T29): the exact Windows launch line for the course's presets.
- prop_drop_place / prop_drop_measure / prop_drop_cleanup (T18, Kit): the router tool prop_drop_test drops or
  pushes the asset in the open scene (session layer only), measures settle time, rest height, tilt, sinking,
  distance rolled and the runtime mass PhysX uses, then removes it again.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics
except ImportError:  # pragma: no cover - the router always has pxr
    Gf = Sdf = Usd = UsdGeom = UsdPhysics = None

DROP_PRIM = "/World/MCP_DropTest"
HOLLOW_RATIO = 0.2  # mesh volume / its box volume below this = mostly empty inside (rule of thumb)

# The playroom contract (check_playroom.py REQUIRED) + labels the course adds.
HEADCAM = "/World/Duck/Geometry/trunk_base/neck/neck_pitch/yaw_roll_motion/jaw_soft/head_camera/Camera"
PLAYROOM_CONTRACT = {
    "paths": ["/World/PhysicsScene", "/World/Floor", "/World/Duck", HEADCAM, "/World/Ball120", "/World/Person",
              "/World/Person/Collider", "/World/Toys", "/World/Looks/playroom_floor", "/World/Looks/floor_slick",
              "/World/Room"],
    "labels": {"/World/Ball120": "ball"},
    "labelled_children": ["/World/Toys"],
}


# ------------------------------------------------------------------------------------------------------------- T19
def inertia_for(shape: str, mass: float, size: Any, hollow: bool = False) -> dict[str, Any]:
    """Diagonal inertia (kg m^2) for a sphere (size = radius), box (size = (x, y, z) full lengths) or cylinder
    (size = (radius, height), axis Z). hollow = thin shell (all mass on the surface)."""
    if not isinstance(mass, (int, float)) or isinstance(mass, bool) or mass <= 0:
        return {"ok": False, "error": "mass must be a positive number in kg"}
    shape = str(shape).lower()
    if shape == "sphere":
        r = float(size if not isinstance(size, (list, tuple)) else size[0])
        k = 2 / 3 if hollow else 2 / 5
        value = k * mass * r * r
        diag = (value, value, value)
        formula = f"{'2/3' if hollow else '2/5'} * m * r^2"
        other = (2 / 5 if hollow else 2 / 3) * mass * r * r
    elif shape == "box":
        x, y, z = (float(v) for v in size)
        if hollow:  # thin-walled box: mass spread over the 6 faces by area
            area = 2 * (x * y + y * z + x * z)

            def face(a: float, b: float, c: float) -> float:  # inertia about the axis along a
                faces_bc = 2 * (b * c) / area * mass * (b * b + c * c) / 12  # the two faces perpendicular to a
                faces_ab = 2 * (a * b) / area * mass * (b * b / 12 + (c / 2) ** 2)
                faces_ac = 2 * (a * c) / area * mass * (c * c / 12 + (b / 2) ** 2)
                return faces_bc + faces_ab + faces_ac

            diag = (face(x, y, z), face(y, x, z), face(z, x, y))
            formula = "thin box shell (6 faces, mass by area)"
        else:
            diag = (mass * (y * y + z * z) / 12, mass * (x * x + z * z) / 12, mass * (x * x + y * y) / 12)
            formula = "m/12 * (b^2 + c^2) per axis"
        other = None
    elif shape == "cylinder":
        r, h = (float(v) for v in size)
        if hollow:  # thin tube without caps
            side, axial = mass * (6 * r * r + h * h) / 12, mass * r * r
            formula = "thin tube: m r^2 (axis), m (6 r^2 + h^2)/12 (across)"
        else:
            side, axial = mass * (3 * r * r + h * h) / 12, mass * r * r / 2
            formula = "solid: m r^2 / 2 (axis), m (3 r^2 + h^2)/12 (across)"
        diag = (side, side, axial)
        other = None
    else:
        return {"ok": False, "error": "shape must be sphere, box or cylinder"}
    out = {"ok": True, "shape": shape, "mass_kg": mass, "hollow": hollow, "formula": formula,
           "diagonal_inertia": [float(f"{v:.4g}") for v in diag]}
    if other is not None:
        out["other_choice"] = {"hollow": not hollow, "value": float(f"{other:.4g}")}
        out["plain"] = (f"{'Hollow shell' if hollow else 'Solid ball'}: {diag[0]:.4g} kg m^2. The course's toy ball uses "
                        "the hollow shell (2/3 m r^2 = 1.056e-4 for 0.044 kg, r 0.06): a toy ball is a thin skin "
                        "around air, so it rolls more easily than a solid one would.")
    return out


def _guess_inertia(prim: Any, mass: float) -> dict[str, Any] | None:
    """Expected inertia for a one-shape prop (sphere / cube / cylinder under the root)."""
    shapes = [p for p in Usd.PrimRange(prim) if p.IsA(UsdGeom.Sphere) or p.IsA(UsdGeom.Cylinder) or p.IsA(UsdGeom.Cube)]
    if len(shapes) != 1:
        return None
    shape = shapes[0]
    if shape.IsA(UsdGeom.Sphere):
        r = float(UsdGeom.Sphere(shape).GetRadiusAttr().Get())
        return {"solid": inertia_for("sphere", mass, r), "hollow": inertia_for("sphere", mass, r, True)}
    if shape.IsA(UsdGeom.Cylinder):
        c = UsdGeom.Cylinder(shape)
        size = (float(c.GetRadiusAttr().Get()), float(c.GetHeightAttr().Get()))
        return {"solid": inertia_for("cylinder", mass, size), "hollow": inertia_for("cylinder", mass, size, True)}
    s = float(UsdGeom.Cube(shape).GetSizeAttr().Get())
    return {"solid": inertia_for("box", mass, (s, s, s)), "hollow": inertia_for("box", mass, (s, s, s), True)}


# ------------------------------------------------------------------------------------------------------------- T17
def _labels(prim: Any) -> dict[str, list[str]]:
    """Semantic labels on a prim (UsdSemantics LabelsAPI attributes semantics:labels:<name>)."""
    out = {}
    for attr in prim.GetAttributes():
        name = attr.GetName()
        if name.startswith("semantics:labels:") and attr.Get():
            out[name.split(":", 2)[2]] = [str(v) for v in attr.Get()]
    return out


def _physics_material(prim: Any) -> tuple[Any, str]:
    """(material prim, where) bound for purpose physics on the prim or an ancestor."""
    for p in [prim, *list(_ancestors(prim))]:
        rel = p.GetRelationship("material:binding:physics")
        if rel and rel.GetTargets():
            target = p.GetStage().GetPrimAtPath(rel.GetTargets()[0])
            return target, str(p.GetPath())
    return None, ""


def _ancestors(prim: Any):
    parent = prim.GetParent()
    while parent and parent.GetPath() != Sdf.Path.absoluteRootPath:
        yield parent
        parent = parent.GetParent()


def _check(rows: list, name: str, ok: Any, got: Any, want: str, why: str = "") -> None:
    rows.append({"check": name, "ok": ok, "got": got, "expect": want, **({"why": why} if why else {})})


def prop_check(stage: Any, prim: str | None = None, measured_size_m: Any = None, measured_mass_kg: float | None = None,
               expected_class: str | None = None, expected_qcode: str | None = None) -> dict[str, Any]:
    """Read-only SimReady prop review (course check_asset.py + review prompt). prim = the prop's root (default: the
    default prim). measured_* = your ruler and scale; expected_class = the label it should carry."""
    if stage is None:
        return {"ok": False, "error": "No stage"}
    root = stage.GetPrimAtPath(prim) if prim else stage.GetDefaultPrim()
    if not root:
        return {"ok": False, "error": f"No prim {prim!r}" if prim else "The file has no default prim"}
    rows: list[dict[str, Any]] = []
    tops = [p.GetName() for p in stage.GetPseudoRoot().GetChildren() if p.GetName() not in ("Render",)]
    default = stage.GetDefaultPrim()
    if not prim:
        _check(rows, "default prim = the only root prim", bool(default) and tops == [default.GetName()],
               {"default_prim": default.GetName() if default else None, "root_prims": tops}, "one root, the default",
               "Another stage referencing the file brings in only the default prim.")
        _check(rows, "meters per unit", UsdGeom.GetStageMetersPerUnit(stage) == 1.0,
               UsdGeom.GetStageMetersPerUnit(stage), "1.0")
        _check(rows, "up axis", UsdGeom.GetStageUpAxis(stage) == "Z", UsdGeom.GetStageUpAxis(stage), "Z")
    _check(rows, "kind", Usd.ModelAPI(root).GetKind() == "component", Usd.ModelAPI(root).GetKind() or None,
           "component")
    local = UsdGeom.Xformable(root).GetLocalTransformation() if root.IsA(UsdGeom.Xformable) else Gf.Matrix4d(1)
    if not prim:
        _check(rows, "root transform at the origin", Gf.IsClose(local, Gf.Matrix4d(1), 1e-6),
               "identity" if Gf.IsClose(local, Gf.Matrix4d(1), 1e-6) else "moved/rotated/scaled", "identity",
               "Scenes place the asset; the asset itself sits at the origin.")
    box = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default"]).ComputeWorldBound(root).ComputeAlignedRange()
    size = [round(v, 4) for v in box.GetSize()] if not box.IsEmpty() else None
    sizes = {"size_m": size, "lowest_z": round(box.GetMin()[2] + 0.0, 4) if size else None}
    if size and measured_size_m:
        diff = [round(100.0 * (g - w) / w, 1) if w else None for g, w in zip(size, measured_size_m)]
        _check(rows, "size vs measured", all(d is not None and abs(d) <= 5 for d in diff),
               {"size_m": size, "measured_m": list(measured_size_m), "percent_off": diff}, "within 5 %")
    if size:
        _check(rows, "lowest point", abs(box.GetMin()[2]) < 1e-4 or any(p.IsA(UsdGeom.Sphere) for p in
                                                                         Usd.PrimRange(root)),
               sizes["lowest_z"], "z 0 (a ball may sit centred: it then rests at its radius)",
               "A prop that sits on the floor starts on it, not inside or above it.")
    bodies = [p for p in Usd.PrimRange(root) if p.HasAPI(UsdPhysics.RigidBodyAPI)]
    _check(rows, "rigid body on the root", root.HasAPI(UsdPhysics.RigidBodyAPI),
           [str(p.GetPath()) for p in bodies] or None, "the root prim",
           "One body for the whole prop, so it moves as one piece.")
    enabled = root.GetAttribute("physics:rigidBodyEnabled")
    if root.HasAPI(UsdPhysics.RigidBodyAPI) and enabled and enabled.Get() is False:
        _check(rows, "rigid body enabled", False, False, "True", "Rigid Body Enabled off: it never falls (course "
                                                               "fault).")
    colliders = [p for p in Usd.PrimRange(root) if p.HasAPI(UsdPhysics.CollisionAPI)]
    approx = {str(p.GetPath()): (p.GetAttribute("physics:approximation").Get()
                                 if p.GetAttribute("physics:approximation") else
                                 ("exact shape" if not p.IsA(UsdGeom.Mesh) else "none (triangle mesh)"))
              for p in colliders}
    _check(rows, "collider", bool(colliders), approx or None, "at least one", "No collider = falls through.")
    mass_attr = root.GetAttribute("physics:mass")
    mass = float(mass_attr.Get()) if mass_attr and mass_attr.Get() else None
    if measured_mass_kg:
        _check(rows, "mass vs weighed", mass is not None and abs(mass - measured_mass_kg) <= 0.02 * measured_mass_kg,
               mass, f"{measured_mass_kg} kg (2 %)")
    else:
        _check(rows, "mass authored", mass is not None, mass, "a mass in kg",
               "Without it PhysX guesses from density (1000 kg/m^3 = solid water).")
    inertia_attr = root.GetAttribute("physics:diagonalInertia")
    inertia = list(inertia_attr.Get()) if inertia_attr and inertia_attr.HasAuthoredValue() else None
    guess = _guess_inertia(root, mass) if mass else None
    if inertia:
        verdict = None
        if guess:
            for kind in ("hollow", "solid"):
                want = guess[kind]["diagonal_inertia"]
                if all(abs(a - b) <= 0.03 * max(abs(b), 1e-12) for a, b in zip(inertia, want)):
                    verdict = kind
        _check(rows, "inertia", True, [float(f"{v:.4g}") for v in inertia],
               "authored", f"Matches a {verdict} {guess['solid']['shape']} ({guess[verdict]['formula']})." if verdict
               else "Authored by hand; compare with inertia_for.")
    material, bound_on = _physics_material(colliders[0] if colliders else root)
    mat_values = None
    if material:
        mat_values = {k: material.GetAttribute(f"physics:{k}").Get() for k in
                      ("staticFriction", "dynamicFriction", "restitution") if material.GetAttribute(f"physics:{k}")}
    _check(rows, "physics material (purpose physics)", material is not None,
           {"material": str(material.GetPath()), "bound_on": bound_on, **(mat_values or {})} if material else None,
           "bound with purpose 'physics'", "Without it PhysX uses its default friction 0.5 / bounce 0.")
    damping = {k: root.GetAttribute(f"physxRigidBody:{k}").Get() for k in ("linearDamping", "angularDamping")
               if root.GetAttribute(f"physxRigidBody:{k}") and root.GetAttribute(f"physxRigidBody:{k}").HasAuthoredValue()}
    rows.append({"check": "damping", "ok": None, "got": damping or "PhysX defaults",
                 "expect": "set if it should slow down (course ball 0.5 / 0.5)"})
    labels = _labels(root)
    if expected_class:
        _check(rows, "class label on the root", expected_class in labels.get("class", []), labels or None,
               f"class: {expected_class}", "Synthetic-data tools find objects by this label.")
    else:
        _check(rows, "class label on the root", bool(labels.get("class")), labels or None, "a class label")
    if expected_qcode:
        _check(rows, "wikidata_qcode", expected_qcode in labels.get("wikidata_qcode", []),
               labels.get("wikidata_qcode"), expected_qcode)
    bad = [r["check"] for r in rows if r["ok"] is False]
    return {"ok": True, "read_only": True, "prim": str(root.GetPath()), **sizes, "mass_kg": mass,
            "rows": rows, "problems": bad,
            **({"inertia_options": {k: v["diagonal_inertia"] for k, v in guess.items()}} if guess else {}),
            "plain": ("Every check passes." if not bad else f"{len(bad)} to look at: {', '.join(bad)}.")
            + " Then run prop_drop_test in Isaac for the drop (settle time, rest height, tilt, runtime mass)."}


# ------------------------------------------------------------------------------------------------------------- T20
def _mesh_fill(mesh: Any) -> dict[str, Any] | None:
    """Mesh volume / box volume and open edges (in the mesh's own units)."""
    m = UsdGeom.Mesh(mesh)
    points, counts, indices = m.GetPointsAttr().Get(), m.GetFaceVertexCountsAttr().Get(), \
        m.GetFaceVertexIndicesAttr().Get()
    if not points or not counts or not indices:
        return None
    volume, start, edges = 0.0, 0, {}
    for n in counts:
        face = indices[start:start + n]
        start += n
        a = points[face[0]]
        for i in range(1, n - 1):
            b, c = points[face[i]], points[face[i + 1]]
            volume += Gf.Dot(a, Gf.Cross(b, c)) / 6.0
        for i in range(n):
            key = tuple(sorted((face[i], face[(i + 1) % n])))
            edges[key] = edges.get(key, 0) + 1
    rng = Gf.Range3d()
    for p in points:
        rng.UnionWith(Gf.Vec3d(p))
    s = rng.GetSize()
    box = s[0] * s[1] * s[2]
    open_edges = sum(1 for v in edges.values() if v == 1)
    # An open surface has no inside: its "volume" depends on where the origin is, so the fill means nothing.
    fill = abs(volume) / box if box > 0 and not open_edges else None
    return {"fill": fill, "open_edges": open_edges, "faces": len(counts)}


def collider_fit_check(stage: Any, prim: str | None = None) -> dict[str, Any]:
    """Read-only: does each collider fit what you see? Convex hull on a hollow mesh, offsets that float or sink."""
    if stage is None:
        return {"ok": False, "error": "No stage"}
    start = stage.GetPrimAtPath(prim) if prim else stage.GetPseudoRoot()
    if not start:
        return {"ok": False, "error": f"No prim {prim!r}"}
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 1.0
    findings, checked, meshes = [], 0, []
    for p in Usd.PrimRange(start, Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)):
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        checked += 1
        path = str(p.GetPath())
        approx = p.GetAttribute("physics:approximation").Get() if p.GetAttribute("physics:approximation") else None
        fill = _mesh_fill(p) if p.IsA(UsdGeom.Mesh) else None
        if fill:
            meshes.append({"prim": path, "approximation": approx or "none",
                           "mesh_fill": None if fill["fill"] is None else round(fill["fill"], 3),
                           "open_edges": fill["open_edges"]})
        if fill and approx in ("convexHull", "boundingCube", "boundingSphere"):
            if fill["fill"] is not None and fill["fill"] < HOLLOW_RATIO:
                findings.append({
                    "severity": "warning", "code": "hull_fills_hollow", "prim": path, "approximation": approx,
                    "mesh_fill": round(fill["fill"], 3), "open_edges": fill["open_edges"],
                    "plain": (f"{approx} wraps the outside, but this mesh is mostly empty inside (it fills "
                              f"{fill['fill']:.0%} of its box): the collider fills the hollow, so a ball dropped in "
                              "rests on an invisible lid (the course's basket fault)."),
                    "fix": "Use convexDecomposition or sdf for hollow objects (scene_make_collider approximation="
                           "'sdf'); keep convexHull for solid toys."})
        for name, sign in (("physxCollision:restOffset", 1), ("physxCollision:contactOffset", 0)):
            attr = p.GetAttribute(name)
            value = attr.Get() if attr and attr.HasAuthoredValue() else None
            if value is None or value < 0 or (sign == 0):
                continue
            meters = value * mpu
            if sign and meters > 0.002:  # 1 mm is a common vendor default; the course's trap was 8 mm
                findings.append({
                    "severity": "warning", "code": "rest_offset_floats", "prim": path, "rest_offset": value,
                    "plain": f"Rest offset {meters * 1000:.0f} mm: things resting on it float that far above the "
                             f"visible surface (the vendor floor's 8 mm put the 6 cm ball at z 0.068).",
                    "fix": "Set Rest Offset 0 on the collider (in a prim you own, like the course's "
                           "floor_collider.usda)."})
    return {"ok": True, "read_only": True, "colliders_checked": checked, "findings": findings,
            "mesh_colliders": meshes[:30],
            "rule_of_thumb": f"'hollow' = mesh volume under {HOLLOW_RATIO:.0%} of its box (mesh_fill); a hollow mesh "
                             "needs sdf or convexDecomposition, a solid one is fine as convexHull",
            "plain": (f"{checked} collider(s): every one fits." if not findings else
                      f"{len(findings)} collider problem(s) in {checked} collider(s).")}


# ------------------------------------------------------------------------------------------------------------- T21
_SCALE_OP = re.compile(r"^xformOp:(scale|transform)(:.*)?$")


def scale_trap_check(stage: Any, file: str | None = None) -> dict[str, Any]:
    """A prim that references/payloads an asset and writes its OWN xformOpOrder replaces the asset's order, so the
    asset's scale op (e.g. 0.01 for a cm file) no longer applies (the course's 25 m teddy). file = check that saved
    file instead of the open scene (opened read-only on its own; in the live app web assets resolve too)."""
    if file:
        stage = Usd.Stage.Open(str(file))
        if stage is None:
            return {"ok": False, "error": f"Cannot open {file}"}
    findings, unread = [], []
    for prim in stage.Traverse():
        if not (prim.HasAuthoredReferences() or prim.HasAuthoredPayloads()):
            continue
        order_attr = prim.GetAttribute("xformOpOrder")
        if not order_attr:
            continue
        composed = [str(t) for t in (order_attr.Get() or [])]
        stack = order_attr.GetPropertyStack(Usd.TimeCode.Default())
        if not stack:
            continue
        strongest = stack[0].layer
        hidden = None
        for spec in stack[1:]:
            if spec.layer == strongest:
                continue
            order = [str(t) for t in (spec.default or [])]
            for op in order:
                if _SCALE_OP.match(op) and op not in composed:
                    owner = spec.layer.GetPrimAtPath(spec.path.GetPrimPath())
                    value = owner.attributes[op].default if owner and op in owner.attributes else None
                    hidden = {"op": op, "value": list(value) if hasattr(value, "__len__") and op.startswith(
                        "xformOp:scale") else str(value) if value is not None else None,
                              "asset_layer": spec.layer.identifier, "asset_order": order}
                    break
            if hidden:
                break
        if hidden:
            value = hidden["value"]
            factor = (1 / value[0]) if isinstance(value, list) and value and value[0] else None
            findings.append({
                "prim": str(prim.GetPath()), "your_order": composed, "hidden": hidden,
                "size_factor": round(factor, 3) if factor else None,
                "plain": f"{prim.GetPath()} writes its own xformOpOrder {composed}, which replaces the asset's "
                         f"{hidden['asset_order']}: the asset's {hidden['op']} {value} no longer applies"
                         + (f", so it shows {factor:g}x too big." if factor else "."),
                "fix": "Put the reference on a child prim (like the playroom's TeddyBear/Asset) and move the parent, "
                       f"or add {hidden['op']} {value} back to your order."})
        elif prim.HasAuthoredReferences() and not any(_SCALE_OP.match(op) for op in composed) and composed:
            local = set(stage.GetLayerStack(includeSessionLayers=True))
            if all(spec.layer in local for spec in prim.GetPrimStack()):  # nothing came from the asset: not opened
                unread.append(str(prim.GetPath()))
    return {"ok": True, "findings": findings, "assets_not_readable": unread[:20],
            "plain": (f"{len(findings)} prim(s) hide their asset's scale." if findings else
                      "No referencing prim hides its asset's scale.")
            + (f" {len(unread)} asset(s) could not be opened here (web assets: check in the open app)." if unread
               else "")}


# ------------------------------------------------------------------------------------------------------------- T23
def scene_contract_check(stage: Any, contract: dict | None = None) -> dict[str, Any]:
    """Prim paths (and labels) other scripts load by name. contract = {'paths': [...], 'labels': {path: class},
    'labelled_children': [parent paths whose children all need a class label]}; default = the course playroom."""
    contract = contract or PLAYROOM_CONTRACT
    names: dict[str, list[str]] = {}
    for p in stage.Traverse():
        names.setdefault(p.GetName(), []).append(str(p.GetPath()))
    missing, moved = [], []
    for path in contract.get("paths", []):
        if stage.GetPrimAtPath(path):
            continue
        leaf = path.rsplit("/", 1)[-1]
        elsewhere = names.get(leaf, [])
        (moved if elsewhere else missing).append({"path": path, **({"found_at": elsewhere[:3]} if elsewhere else {})})
    label_rows = []
    for path, want in (contract.get("labels") or {}).items():
        prim = stage.GetPrimAtPath(path)
        got = _labels(prim).get("class", []) if prim else []
        label_rows.append({"path": path, "want": want, "got": got, "ok": want in got})
    unlabelled = []
    for parent in contract.get("labelled_children", []):
        prim = stage.GetPrimAtPath(parent)
        for child in (prim.GetChildren() if prim else []):
            if not any(_labels(p).get("class") for p in Usd.PrimRange(child)):
                unlabelled.append(str(child.GetPath()))
    ok = not missing and not moved and all(r["ok"] for r in label_rows) and not unlabelled
    return {"ok": True, "read_only": True, "pass": ok, "missing": missing, "renamed_or_moved": moved,
            "labels": label_rows, "children_without_class": unlabelled,
            "plain": "CONTRACT: PASS (every path other scripts use is there, labels too)." if ok else
            f"CONTRACT: FAIL: {len(missing)} missing, {len(moved)} moved/renamed, "
            f"{sum(not r['ok'] for r in label_rows) + len(unlabelled)} label problem(s). path_usage_find lists the "
            "scripts that would break."}


def path_usage_find(path: str, folder: str | None = None, max_files: int = 4000) -> dict[str, Any]:
    """Every script/config/USD text file under folder (default: the course folder) that uses this prim path."""
    if not isinstance(path, str) or not path.startswith("/"):
        return {"ok": False, "error": "path must be a prim path like /World/Ball120"}
    root = Path(folder) if folder else Path(__file__).resolve().parents[3] / "microduck"
    if not root.is_dir():
        return {"ok": False, "error": f"No folder {root}"}
    pattern = re.compile(re.escape(path) + r"(?![A-Za-z0-9_])")
    hits, scanned = [], 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("__pycache__", "node_modules")]
        for name in filenames:
            if not name.endswith((".py", ".usda", ".yaml", ".yml", ".json", ".md", ".sh", ".launch.py", ".toml")):
                continue
            scanned += 1
            if scanned > max_files:
                break
            file = Path(dirpath, name)
            try:
                lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            found = [{"line": i + 1, "text": line.strip()[:160]} for i, line in enumerate(lines) if pattern.search(line)]
            if found:
                hits.append({"file": str(file.relative_to(root)), "uses": len(found), "lines": found[:5]})
    hits.sort(key=lambda h: (not h["file"].endswith(".py"), h["file"]))
    return {"ok": True, "read_only": True, "path": path, "folder": str(root), "files": hits,
            "files_scanned": scanned, "plain": f"{len(hits)} file(s) use {path}: rename it only together with them."}


# ------------------------------------------------------------------------------------------------------------- T29
LAUNCH_PRESETS = {
    "default": ([], "Isaac Sim as the course starts it."),
    "python_server": (["--enable", "isaacsim.code_editor.python_server"],
                      "Remote Python server on 127.0.0.1:8226 for the agent lessons (no password: keep it local)."),
    "nurec": (["--/renderer/multiGpu/enabled=false", "--/rtx/spg/enabled=true",
               "--/omni/rtx/nre/compositing/disableNuRecPostProcessings=true",
               "--/rtx/rtpt/gaussian/skipTonemapping/enabled=false", "--enable", "omni.rtx.spg"],
              "Gaussian-splat / NuRec backdrop (03c scan your own)."),
}


def isaac_launch(preset: str = "default", isaac: str | None = None) -> dict[str, Any]:
    """The exact launch line for a course preset (default, python_server, nurec) on this OS: isaac-sim.bat in
    PowerShell on Windows, ./isaac-sim.sh in a terminal on Linux. Prints only."""
    if preset not in LAUNCH_PRESETS:
        return {"ok": False, "error": f"preset must be one of {sorted(LAUNCH_PRESETS)}"}
    from .isaac_course import isaac_root

    folder = Path(isaac) if isaac else isaac_root()
    flags, why = LAUNCH_PRESETS[preset]
    windows = os.name == "nt"
    exe = (Path(folder) / ("isaac-sim.bat" if windows else "isaac-sim.sh")) if folder else \
        Path("isaac-sim.bat" if windows else "./isaac-sim.sh")
    command = " ".join([f'& "{exe}"' if windows else f'"{exe}"', *flags])
    result = {"ok": True, "preset": preset, "command": command, "shell": "PowerShell" if windows else "bash",
              "linux_course_line": " ".join(["./isaac-sim.sh", *flags]), "flags": flags, "why": why,
              "isaac_found": bool(folder and exe.is_file()),
              "note": "Prints only: nothing is started. The MCP bridge is not loaded by this line; " + (
                  "start-isaacsim.ps1 -Version 6.2.0 starts Isaac WITH the bridge (add flags there if needed)."
                  if windows else "./start-isaacsim.sh starts Isaac WITH the bridge and local assets (extra flags "
                  "go at the end: ./start-isaacsim.sh " + " ".join(flags) + ").")}
    if windows:
        result["powershell"] = command
    return result


# ------------------------------------------------------------------------------------------------------- T18 (Kit)
def _kit_stage() -> Any:
    from . import kit_live_extras as extras

    usd = extras._kit_module("omni.usd")
    return extras, (usd.get_context().get_stage() if usd else None)


def prop_drop_place(asset: str, at: Any = (-1.5, 0.0), height: float = 0.2, push_velocity: Any = None,
                    dry_run: bool = True) -> dict[str, Any]:
    """Kit, simulation PAUSED (or stopped): reference the asset under /World/MCP_DropTest/Asset in the SESSION layer, height m
    above the floor (lowest point), optionally with a start velocity. The parent carries the move, so the asset's
    own transform (and scale) stays intact."""
    extras, stage = _kit_stage()
    if stage is None:
        return {"ok": False, "error": "No stage (run inside Isaac Sim)"}
    if extras.simulation_status().get("playing"):
        return {"ok": False, "error": "Pause or stop the simulation first (prop_drop_test places it while paused)"}
    asset = str(asset)
    probe = Usd.Stage.Open(asset) if not asset.startswith("http") else None
    rest_z = None
    if probe is not None and probe.GetDefaultPrim():
        box = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default"]).ComputeWorldBound(
            probe.GetDefaultPrim()).ComputeAlignedRange()
        scale = UsdGeom.GetStageMetersPerUnit(probe) / (UsdGeom.GetStageMetersPerUnit(stage) or 1.0)
        rest_z = max(0.0, -box.GetMin()[2] * scale)
    x, y = (float(v) for v in list(at)[:2])
    plan = {"asset": asset, "prim": DROP_PRIM + "/Asset", "start": [x, y, round(height + (rest_z or 0.0), 4)],
            "expected_rest_z": rest_z, "push_velocity": list(push_velocity) if push_velocity else None}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "plan": plan}
    session = stage.GetSessionLayer()
    with Usd.EditContext(stage, session):
        parent = UsdGeom.Xform.Define(stage, DROP_PRIM)
        parent.ClearXformOpOrder()
        parent.AddTranslateOp().Set(Gf.Vec3d(x, y, height + (rest_z or 0.0)))
        child = stage.DefinePrim(DROP_PRIM + "/Asset", "Xform")
        child.GetReferences().AddReference(asset)
        bodies = [p for p in Usd.PrimRange(child) if p.HasAPI(UsdPhysics.RigidBodyAPI)]
        if bodies and push_velocity:
            UsdPhysics.RigidBodyAPI(bodies[0]).CreateVelocityAttr().Set(Gf.Vec3f(*[float(v) for v in push_velocity]))
    if not bodies:
        prop_drop_cleanup(dry_run=False)
        return {"ok": False, "plan": plan, "error": "No rigid body in the asset: nothing would fall (add one with "
                                                    "scene_make_rigid_body)."}
    plan["body"] = str(bodies[0].GetPath())
    return {"ok": True, "dry_run": False, "plan": plan}


def prop_drop_measure(body: str, seconds: float = 3.0, expected_rest_z: float | None = None,
                      measured_mass_kg: float | None = None, dry_run: bool = True) -> dict[str, Any]:
    """Kit, simulation PAUSED: step `seconds`, track the body, report the drop, then stop the simulation."""
    import numpy as np

    extras, stage = _kit_stage()
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "plan": {"body": body, "seconds": seconds}}
    rate = extras._tcps(extras._timeline()) or 60.0
    track, notes, mass = [], [], None
    try:
        from isaacsim.core.experimental.prims import RigidPrim

        rigid = RigidPrim(body)
        prim = stage.GetPrimAtPath(body)
        m0 = UsdGeom.XformCache(Usd.TimeCode.Default()).GetLocalToWorldTransform(prim)
        notes.append(f"start z {m0.ExtractTranslation()[2]:.3f} m")
        if not rigid.is_physics_tensor_entity_valid():
            extras.simulation_step(1)
        mass = float(np.asarray(rigid.get_masses().numpy()).flatten()[0])
        for _ in range(int(round(seconds * rate))):
            step = extras.simulation_step(1)
            if not step.get("ok", True):
                notes.append(str(step.get("message") or step)[:200])
                break
            # USD pose, written back by simulation_step every frame (RigidPrim's pose read 0,0,0 live on 6.2 here)
            m = UsdGeom.XformCache(Usd.TimeCode.Default()).GetLocalToWorldTransform(prim).RemoveScaleShear()
            t, q = m.ExtractTranslation(), m.ExtractRotationQuat()
            track.append((float(t[0]), float(t[1]), float(t[2]),
                          [float(q.GetReal()), *[float(v) for v in q.GetImaginary()]]))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"{type(exc).__name__}: {exc}")
    finally:
        extras.simulation_stop()
    if not track:
        return {"ok": False, "error": "No samples", "notes": notes}
    return {"ok": True, **drop_summary(track, rate, expected_rest_z, mass, measured_mass_kg), "notes": notes}


def drop_summary(track: list, rate: float, expected_rest_z: float | None = None, mass: float | None = None,
                 measured_mass_kg: float | None = None) -> dict[str, Any]:
    """Pure maths on [(x, y, z, quat wxyz)] samples, like check_asset.py."""
    x0, y0, _, _ = track[0]
    final = track[-1]
    moving = [i for i in range(1, len(track)) if abs(track[i][2] - track[i - 1][2]) > 0.0005]
    settled = (moving[-1] + 1) / rate if moving else 0.0
    w, x, y, z = final[3]
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, 1 - 2 * (x * x + y * y)))))
    lowest = min(t[2] for t in track)
    rolled = math.hypot(final[0] - x0, final[1] - y0)
    out = {"samples": len(track), "settled_after_s": round(settled, 2), "rest_z": round(final[2], 4),
           "tilt_deg": round(tilt, 1), "lowest_z": round(lowest, 4), "distance_m": round(rolled, 3),
           "runtime_mass_kg": round(mass, 4) if mass is not None else None}
    words = [f"settled after {settled:.2f} s at z {final[2]:.3f} m", f"tilt {tilt:.0f} deg"]
    if expected_rest_z is not None:
        out["rest_z_expected"] = round(expected_rest_z, 4)
        out["rest_error_cm"] = round(100 * (final[2] - expected_rest_z), 2)
        if final[2] < expected_rest_z - 0.005 or lowest < expected_rest_z - 0.02:
            words.append("it SANK below its expected height (collider or floor)")
        elif final[2] > expected_rest_z + 0.005:
            words.append(f"it FLOATS {100 * (final[2] - expected_rest_z):.1f} cm high (rest offset? collider bigger "
                         "than the mesh?)")
    if final[2] < -1.0:
        words.append("it FELL THROUGH (no floor under the drop point, or no collider)")
    if rolled > 0.01:
        words.append(f"moved {rolled:.2f} m across the floor")
    if mass is not None and measured_mass_kg:
        out["mass_error_percent"] = round(100 * (mass - measured_mass_kg) / measured_mass_kg, 1)
        words.append(f"PhysX uses {mass:.4f} kg ({out['mass_error_percent']:+.1f} % vs weighed)")
    out["plain"] = "; ".join(words) + "."
    return out


def prop_drop_cleanup(dry_run: bool = True) -> dict[str, Any]:
    """Kit: remove the drop test prim from the session layer (nothing was ever in your file)."""
    _, stage = _kit_stage()
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "plan": {"remove": DROP_PRIM}}
    if stage is None:
        return {"ok": False, "error": "No stage"}
    session = stage.GetSessionLayer()
    spec = session.GetPrimAtPath(DROP_PRIM)
    if spec is not None:
        parent = session.GetPrimAtPath(spec.path.GetParentPath())
        if parent is not None:
            del parent.nameChildren[spec.name]
            if not parent.nameChildren and not parent.properties and parent.specifier == Sdf.SpecifierOver \
                    and parent.path != Sdf.Path.absoluteRootPath:
                grand = session.GetPrimAtPath(parent.path.GetParentPath())
                if grand is not None:
                    del grand.nameChildren[parent.name]
    return {"ok": True, "removed": spec is not None}
