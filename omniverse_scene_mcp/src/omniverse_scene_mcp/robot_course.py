"""Robot tools for the Building module of NVIDIA's "Getting Started With Isaac Sim" (6.2) course (the Microduck).

robot_vs_source        read-only: the imported USD against its URDF or MJCF (joints, axes, limits, mass, colliders per
                       link, what holds the base, articulation roots, MJCF sites, drive gains) = 07_check_my_robot.py
change_kind_report     read-only: two saved files compared attribute by attribute, grouped by kind, anything that is not
                       a look change named = 04b3_compare_files.py (and the duck_colors check)
robot_test_stage       writes a NEW small .usda: physics scene, the robot referenced (asset untouched), a fixed joint
                       from its articulation-root link to the world (the course builds it by hand 3 times)
robot_joint_properties preview/apply: friction, armature, max velocity, max force, stiffness/damping in SI units on many
                       joints at once, with the unit conversions shown (N*m/rad -> USD per degree, rpm -> deg/s)

All pure pxr; nothing here hard-codes a path.
"""

from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

LIMIT_TOL_DEG = 0.05
RAD = math.pi / 180.0


# ---------------------------------------------------------------------------------------------- source files
def _axis_letter(xyz: list[float]) -> str:
    return "XYZ"[max(range(3), key=lambda i: abs(xyz[i]))]


def _floats(text: Any, default: list[float]) -> list[float]:
    try:
        return [float(v) for v in str(text).split()] if text not in (None, "") else list(default)
    except ValueError:
        return list(default)


def read_urdf(path: str | Path) -> dict[str, Any]:
    root = ET.parse(str(path)).getroot()
    joints, links = {}, {}
    for link in root.findall("link"):
        inertial = link.find("inertial")
        mass_el = inertial.find("mass") if inertial is not None else None
        links[link.get("name")] = {"mass": float(mass_el.get("value", 0)) if mass_el is not None else None,
                                   "collisions": len(link.findall("collision")), "visuals": len(link.findall("visual"))}
    for joint in root.findall("joint"):
        kind = joint.get("type")
        axis = _floats(joint.find("axis").get("xyz") if joint.find("axis") is not None else None, [1, 0, 0])
        limit = joint.find("limit")
        lo = hi = None
        if limit is not None and kind in ("revolute", "prismatic"):
            lo, hi = float(limit.get("lower", 0)), float(limit.get("upper", 0))
            if kind == "revolute":
                lo, hi = math.degrees(lo), math.degrees(hi)
        joints[joint.get("name")] = {"type": kind, "axis": _axis_letter(axis), "lower": lo, "upper": hi,
                                     "parent": joint.find("parent").get("link") if joint.find("parent") is not None else None,
                                     "child": joint.find("child").get("link") if joint.find("child") is not None else None,
                                     "effort": float(limit.get("effort")) if limit is not None and limit.get("effort") else None,
                                     "velocity": float(limit.get("velocity")) if limit is not None and limit.get("velocity") else None}
    return {"format": "urdf", "name": root.get("name"), "joints": joints, "links": links, "sites": []}


def _mjcf_tree(path: Path, seen: set[str] | None = None) -> ET.Element:
    """The MJCF with <include file=...> pasted in place (relative to the including file)."""
    seen = seen or set()
    root = ET.parse(str(path)).getroot()

    def expand(parent: ET.Element) -> None:
        for index, child in enumerate(list(parent)):
            if child.tag == "include" and child.get("file"):
                target = (path.parent / child.get("file")).resolve()
                if str(target) in seen or not target.is_file():
                    continue
                seen.add(str(target))
                inner = _mjcf_tree(target, seen)
                parent.remove(child)
                for offset, item in enumerate(list(inner)):
                    parent.insert(index + offset, item)
            else:
                expand(child)

    expand(root)
    return root


def read_mjcf(path: str | Path) -> dict[str, Any]:
    root = _mjcf_tree(Path(path))
    compiler = root.find("compiler")
    degrees = (compiler.get("angle", "degree") if compiler is not None else "degree") != "radian"
    classes: dict[str, dict[str, dict[str, str]]] = {}

    def read_defaults(element: ET.Element, inherited: dict[str, dict[str, str]], name: str) -> None:
        mine = {tag: dict(attrs) for tag, attrs in inherited.items()}
        for child in element:
            if child.tag != "default":
                mine.setdefault(child.tag, {}).update(child.attrib)
        classes[name] = mine
        for child in element:
            if child.tag == "default":
                read_defaults(child, mine, child.get("class", name))

    for top in root.findall("default"):
        read_defaults(top, classes.get("main", {}), top.get("class", "main"))

    def attrs(element: ET.Element, childclass: str) -> dict[str, str]:
        merged = dict(classes.get(element.get("class") or childclass or "main", {}).get(element.tag, {}))
        merged.update(element.attrib)
        return merged

    joints: dict[str, Any] = {}
    links: dict[str, Any] = {}
    sites: list[str] = []
    mass_from_geoms = False

    def walk(body: ET.Element, childclass: str, parent: str | None) -> None:
        nonlocal mass_from_geoms
        childclass = body.get("childclass", childclass)
        name = body.get("name") or f"body_{len(links)}"
        inertial = body.find("inertial")
        geoms = [attrs(g, childclass) for g in body.findall("geom")]
        colliding = [g for g in geoms if not (g.get("contype") == "0" and g.get("conaffinity") == "0")
                     and g.get("group") not in ("1", "2")]
        mass = float(inertial.get("mass")) if inertial is not None and inertial.get("mass") else None
        if mass is None and geoms:
            explicit = [float(g["mass"]) for g in geoms if g.get("mass")]
            mass = sum(explicit) if explicit else None
            mass_from_geoms = mass_from_geoms or not explicit
        links[name] = {"mass": mass, "collisions": len(colliding), "visuals": len(geoms) - len(colliding)}
        for joint in body.findall("joint"):
            info = attrs(joint, childclass)
            kind = {"hinge": "revolute", "slide": "prismatic", "ball": "spherical", "free": "floating"}.get(
                info.get("type", "hinge"), info.get("type", "hinge"))
            lo = hi = None
            limited = info.get("limited", "auto")
            if info.get("range") and limited != "false" and kind in ("revolute", "prismatic"):
                lo, hi = _floats(info["range"], [0, 0])[:2]
                if kind == "revolute" and not degrees:
                    lo, hi = math.degrees(lo), math.degrees(hi)
            jname = info.get("name") or f"{name}_joint"
            joints[jname] = {"type": kind, "axis": _axis_letter(_floats(info.get("axis"), [0, 0, 1])), "lower": lo,
                             "upper": hi, "parent": parent, "child": name,
                             "damping": float(info["damping"]) if info.get("damping") else None,
                             "armature": float(info["armature"]) if info.get("armature") else None,
                             "frictionloss": float(info["frictionloss"]) if info.get("frictionloss") else None}
        for site in body.findall("site"):
            if site.get("name"):
                sites.append(site.get("name"))
        for child in body.findall("body"):
            walk(child, childclass, name)

    world = root.find("worldbody")
    for body in (world.findall("body") if world is not None else []):
        walk(body, body.get("childclass", ""), None)
    for site in (world.findall("site") if world is not None else []):
        if site.get("name"):
            sites.append(site.get("name"))
    return {"format": "mjcf", "name": root.get("model"), "joints": joints, "links": links, "sites": sites,
            "angles": "degree" if degrees else "radian",
            "mass_note": "some bodies get their mass from geom density (computed at load), not listed" if mass_from_geoms else ""}


def read_source(path: str | Path) -> dict[str, Any]:
    path = Path(os.path.expanduser(str(path)))
    if not path.is_file():
        raise FileNotFoundError(f"Source file not found: {path}")
    head = path.read_text(encoding="utf-8", errors="replace")[:4000]
    return read_mjcf(path) if "<mujoco" in head else read_urdf(path)


# ---------------------------------------------------------------------------------------------- USD side
def _robot_prim(stage: Any, robot: Any) -> Any:
    if isinstance(robot, str) and robot.startswith("/"):
        prim = stage.GetPrimAtPath(robot)
        if not prim or not prim.IsValid():
            raise ValueError(f"No prim at {robot}.")
        return prim
    prim = stage.GetDefaultPrim()
    if not prim:
        raise ValueError("The stage has no default prim: pass robot='/World/microduck'.")
    return prim


def _usd_robot(stage: Any, robot: Any) -> dict[str, Any]:
    from pxr import Usd, UsdGeom, UsdPhysics

    root = _robot_prim(stage, robot)
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 1.0
    prims = list(Usd.PrimRange(root, Usd.TraverseInstanceProxies()))
    bodies = [p for p in prims if p.HasAPI(UsdPhysics.RigidBodyAPI)]
    body_paths = {p.GetPath() for p in bodies}
    joints, fixed = {}, []
    for prim in prims:
        if prim.IsA(UsdPhysics.RevoluteJoint) or prim.IsA(UsdPhysics.PrismaticJoint):
            revolute = prim.IsA(UsdPhysics.RevoluteJoint)
            lo = prim.GetAttribute("physics:lowerLimit").Get()
            hi = prim.GetAttribute("physics:upperLimit").Get()
            scale = 1.0 if revolute else mpu
            inst = "angular" if revolute else "linear"
            k = prim.GetAttribute(f"drive:{inst}:physics:stiffness")
            d = prim.GetAttribute(f"drive:{inst}:physics:damping")
            joints[prim.GetName()] = {
                "type": "revolute" if revolute else "prismatic", "path": str(prim.GetPath()),
                "axis": prim.GetAttribute("physics:axis").Get(),
                "lower": None if lo is None or abs(lo) > 1e30 else lo * scale,
                "upper": None if hi is None or abs(hi) > 1e30 else hi * scale,
                "stiffness": k.Get() if k and k.HasAuthoredValue() else None,
                "damping": d.Get() if d and d.HasAuthoredValue() else None}
        elif prim.IsA(UsdPhysics.FixedJoint):
            joint = UsdPhysics.Joint(prim)
            b0, b1 = joint.GetBody0Rel().GetTargets(), joint.GetBody1Rel().GetTargets()
            to_world = not b0 or not b1 or b0[0] not in body_paths or b1[0] not in body_paths
            enabled = prim.GetAttribute("physics:jointEnabled").Get()
            fixed.append({"path": str(prim.GetPath()), "body0": [str(t) for t in b0], "body1": [str(t) for t in b1],
                          "holds_link_to_world": to_world, "enabled": enabled is not False})

    def link_of(prim: Any) -> Any:
        while prim and prim.IsValid() and not prim.HasAPI(UsdPhysics.RigidBodyAPI):
            prim = prim.GetParent()
        return prim if prim and prim.IsValid() else None

    colliders = {b.GetName(): 0 for b in bodies}
    for prim in prims:
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            link = link_of(prim)
            if link is not None and link.GetName() in colliders:
                colliders[link.GetName()] += 1
    masses = {}
    for body in bodies:
        mass = UsdPhysics.MassAPI(body).GetMassAttr().Get() if body.HasAPI(UsdPhysics.MassAPI) else None
        masses[body.GetName()] = mass
    variants = root.GetVariantSets()
    physics_variant = variants.GetVariantSet("Physics").GetVariantSelection() if "Physics" in variants.GetNames() else None
    return {"root": str(root.GetPath()), "joints": joints, "fixed_joints": fixed, "masses": masses,
            "colliders": colliders, "prim_names": {p.GetName() for p in prims},
            "articulation_roots": [str(p.GetPath()) for p in prims if p.HasAPI(UsdPhysics.ArticulationRootAPI)],
            "physics_variant": physics_variant, "upAxis": UsdGeom.GetStageUpAxis(stage), "metersPerUnit": mpu}


def robot_vs_source(stage: Any, source: Any = None, robot: Any = None) -> dict[str, Any]:
    """Read-only: check an imported robot like the course's 07_check_my_robot.py, and compare it with its URDF or
    MJCF when source= is given. Per joint: axis and lower/upper limit (degrees; sliders in metres) vs the source;
    names that exist on one side only; total mass (authored MassAPI) vs the source's link masses; colliders per link
    and links with none; fixed joints and whether one holds a link to the world (fixed base); articulation roots;
    MJCF <site>s and whether a prim of that name exists; drive gains authored or not. robot = the robot's prim path
    (default: the default prim). The Physics variant is read as selected (the course expects 'physx')."""
    usd = _usd_robot(stage, robot)
    joints = usd["joints"]
    total = round(sum(m or 0.0 for m in usd["masses"].values()), 4)
    findings: list[str] = []
    result: dict[str, Any] = {
        "ok": True, "robot": usd["root"], "upAxis": usd["upAxis"], "metersPerUnit": usd["metersPerUnit"],
        "physics_variant": usd["physics_variant"],
        "joints": [{"name": n, "type": j["type"], "axis": j["axis"],
                    "limits": [None if j["lower"] is None else round(j["lower"], 2),
                               None if j["upper"] is None else round(j["upper"], 2)],
                    "gains": "none" if j["stiffness"] is None and j["damping"] is None else
                    ("zero" if not (j["stiffness"] or 0) and not (j["damping"] or 0) else
                     f"stiffness {j['stiffness']:.6g}, damping {(j['damping'] or 0):.6g} (per degree)")}
                   for n, j in joints.items()],
        "counts": {"revolute": sum(j["type"] == "revolute" for j in joints.values()),
                   "prismatic": sum(j["type"] == "prismatic" for j in joints.values()),
                   "rigid_bodies": len(usd["masses"]), "fixed_joints": len(usd["fixed_joints"])},
        "total_mass_kg": total,
        "colliders_per_link": usd["colliders"],
        "links_without_collider": [n for n, c in usd["colliders"].items() if c == 0],
        "fixed_joints": usd["fixed_joints"],
        "base": ("fixed to the world by " + ", ".join(f["path"] for f in usd["fixed_joints"]
                                                     if f["holds_link_to_world"] and f["enabled"]))
        if any(f["holds_link_to_world"] and f["enabled"] for f in usd["fixed_joints"]) else "floating (free base)",
        "articulation_roots": usd["articulation_roots"],
    }
    if usd["physics_variant"] not in (None, "physx"):
        findings.append(f"Physics variant is {usd['physics_variant']!r}; the course selects 'physx' first.")
    if len(usd["articulation_roots"]) != 1:
        findings.append(f"{len(usd['articulation_roots'])} articulation roots (one robot should have exactly 1).")
    if result["links_without_collider"]:
        findings.append(f"{len(result['links_without_collider'])} link(s) have no collider: "
                        f"{result['links_without_collider'][:6]} (fine for marker links, not for parts that touch things).")
    zero = [n for n, j in joints.items() if j["stiffness"] is not None and not j["stiffness"] and not (j["damping"] or 0)]
    if zero:
        findings.append(f"{len(zero)} joint(s) have zero gains, so they go limp on Play: {zero[:6]} (URDF import writes "
                        "0; the course sets them in 04a2 / 04b4).")
    if source:
        src = read_source(str(source))
        mpu = usd["metersPerUnit"] or 1.0
        rows, matched = [], 0
        movable = {n: j for n, j in src["joints"].items() if j["type"] in ("revolute", "prismatic", "continuous")}
        for name, sj in movable.items():
            uj = joints.get(name)
            row: dict[str, Any] = {"joint": name, "source": {"axis": sj["axis"], "lower": sj["lower"], "upper": sj["upper"]}}
            if uj is None:
                row["status"] = "missing in USD"
            else:
                tol = LIMIT_TOL_DEG if uj["type"] == "revolute" else 1e-4
                same_limits = all((a is None and b is None) or (a is not None and b is not None and abs(a - b) < tol)
                                  for a, b in ((sj["lower"], uj["lower"]), (sj["upper"], uj["upper"])))
                row["usd"] = {"axis": uj["axis"], "lower": uj["lower"], "upper": uj["upper"]}
                if same_limits and uj["axis"] == sj["axis"]:
                    row["status"] = "match"
                    matched += 1
                elif same_limits:
                    row["status"] = "limits match, axis letter differs (often only a joint-frame change, check it moves the same way)"
                    matched += 1
                else:
                    row["status"] = "DIFFERS"
            rows.append(row)
        only_usd = sorted(set(joints) - set(movable))
        src_mass = sum(link["mass"] or 0.0 for link in src["links"].values())
        result["source"] = {
            "file": str(source), "format": src["format"], "name": src["name"],
            "joints": len(movable), "names_match": set(movable) == set(joints), "matched": matched,
            "joint_rows": rows, "only_in_usd": only_usd,
            "mass_kg": round(src_mass, 4), "mass_difference_kg": round(total - src_mass, 4),
            "collision_elements_per_link": {n: l["collisions"] for n, l in src["links"].items()},
        }
        if src["format"] == "mjcf":
            result["source"]["sites"] = [{"site": s, "prim_found": s in usd["prim_names"]} for s in src["sites"]]
            if src.get("mass_note"):
                result["source"]["mass_note"] = src["mass_note"]
        bad = [r["joint"] for r in rows if r["status"] in ("DIFFERS", "missing in USD")]
        if bad:
            findings.append(f"{len(bad)} joint(s) differ from the source: {bad[:6]}.")
        lost = [n for n in result["links_without_collider"] if (src["links"].get(n) or {}).get("collisions")]
        result["source"]["links_without_collider_in_source_too"] = [
            n for n in result["links_without_collider"] if n in src["links"] and not src["links"][n]["collisions"]]
        if result["links_without_collider"] and not lost:
            findings[:] = [f for f in findings if "have no collider:" not in f]
            result["source"]["collider_note"] = (f"{len(result['links_without_collider'])} link(s) without a collider "
                                                 "have no collision shape in the source either: as intended.")
        if lost:
            findings.append(f"{len(lost)} link(s) have collision shapes in the source but no collider in USD: {lost[:6]} "
                            "(check 'Collision From Visuals' / the collider settings of the import).")
        if abs(total - src_mass) > max(0.005, 0.01 * src_mass):
            findings.append(f"Mass {total} kg vs source {round(src_mass, 4)} kg.")
    result["findings"] = findings or ["Nothing to fix found."]
    result["plain"] = (f"{result['counts']['revolute']} revolute + {result['counts']['prismatic']} prismatic joints, "
                       f"{result['counts']['rigid_bodies']} rigid bodies, {total} kg, base {result['base']}, "
                       f"{len(usd['articulation_roots'])} articulation root(s).")
    return result


# ---------------------------------------------------------------------------------------------- kind report
def _kind(name: str) -> str:
    if name.startswith(("inputs:", "outputs:", "material:")):
        return "material"
    if name.startswith(("physics:", "physx", "drive:", "newton:", "mjc:", "isaac:")):
        return "physics"
    if name.startswith("xformOp") or name == "xformOpOrder":
        return "transform"
    if name in ("points", "faceVertexIndices", "faceVertexCounts", "normals", "extent"):
        return "geometry"
    return "other"


def _props(path: str, root: Any) -> tuple[dict[tuple[str, str], Any], str, dict[str, str]]:
    from pxr import Sdf, Usd

    from .composer_review import _open  # also opens backups like nova_mat.usda.bak (seen 2026-12-19: crashed on them)
    stage = _open(str(path))
    if not stage:
        raise ValueError(f"Could not open {path}")
    base = stage.GetPrimAtPath(root) if isinstance(root, str) and root.startswith("/") else stage.GetDefaultPrim()
    base_path = base.GetPath() if base else Sdf.Path.absoluteRootPath
    out: dict[tuple[str, str], Any] = {}
    for prim in stage.TraverseAll():
        if not prim.GetPath().HasPrefix(base_path):
            continue
        rel_path = str(prim.GetPath().MakeRelativePath(base_path)) if base else str(prim.GetPath())
        for attr in prim.GetAttributes():
            out[(rel_path, attr.GetName())] = attr.Get()
        for rel in prim.GetRelationships():
            out[(rel_path, rel.GetName())] = tuple(str(t.MakeRelativePath(base_path)) if base else str(t)
                                                   for t in rel.GetTargets())
    sets = base.GetVariantSets() if base else None
    variants = {n: sets.GetVariantSet(n).GetVariantSelection() or "(none selected)" for n in sets.GetNames()} if sets else {}
    return out, str(base_path), variants


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    try:
        return bool(a == b)
    except Exception:  # noqa: BLE001 - odd Vt types
        return str(a) == str(b)


def change_kind_report(file_a: Any, file_b: Any, root: Any = None, max_rows: Any = 40) -> dict[str, Any]:
    """Read-only: compare two SAVED files (e.g. microduck_01_import.usd and microduck_02_appearance.usd) attribute by
    attribute and relationship by relationship, composed, under the default prim (or root=, matched by path relative
    to it, so /microduck in one file and /World/duck in another line up). Counts added / removed / changed and groups
    the changes by kind (material, physics, transform, geometry, other: the course's 04b3_compare_files.py rules), and
    lists every change that is NOT a material change. 'Only the looks changed' = added 0, removed 0, only material."""
    a, base_a, var_a = _props(str(file_a), root)
    b, base_b, var_b = _props(str(file_b), root)
    changed = sorted(k for k in a.keys() & b.keys() if not _same(a[k], b[k]))
    added, removed = sorted(b.keys() - a.keys()), sorted(a.keys() - b.keys())
    by_kind: dict[str, int] = {}
    for _, name in changed:
        by_kind[_kind(name)] = by_kind.get(_kind(name), 0) + 1
    added_kind: dict[str, int] = {}
    removed_kind: dict[str, int] = {}
    for counter, keys in ((added_kind, added), (removed_kind, removed)):
        for _, name in keys:
            counter[_kind(name)] = counter.get(_kind(name), 0) + 1
    variant_note = ""
    if var_a != var_b:
        variant_note = (f"The two files select different variants ({var_a} vs {var_b}): properties that live inside a "
                        "variant show up as added/removed. Select the same variant in both to compare like with like.")
    limit = max(1, min(int(max_rows), 500))

    def show(value: Any) -> str:
        text = str(value)
        return text if len(text) <= 80 else text[:77] + "..."

    not_material = [{"prim": p, "property": n, "kind": _kind(n), "before": show(a[(p, n)]), "after": show(b[(p, n)])}
                    for p, n in changed if _kind(n) != "material"]
    looks_only = not added and not removed and not not_material
    return {"ok": True, "file_a": str(file_a), "file_b": str(file_b), "compared_under": [base_a, base_b],
            "entries": [len(a), len(b)], "added": len(added), "removed": len(removed), "changed": len(changed),
            "changed_by_kind": by_kind, "added_by_kind": added_kind, "removed_by_kind": removed_kind,
            "variant_selections": [var_a, var_b], "variant_note": variant_note,
            "not_a_material": not_material[:limit],
            "added_examples": [f"{p} {n}" for p, n in added[:10]],
            "removed_examples": [f"{p} {n}" for p, n in removed[:10]],
            "looks_only": looks_only,
            "plain": ("Only the looks changed: nothing added or removed, every change is a material." if looks_only else
                      f"added {len(added)}, removed {len(removed)}, changed {len(changed)} "
                      f"({', '.join(f'{k} {v}' for k, v in sorted(by_kind.items()))}); "
                      f"{len(not_material)} change(s) are NOT a material.")}


# ---------------------------------------------------------------------------------------------- test stage
def _root_body(asset_stage: Any) -> Any:
    from pxr import Usd, UsdPhysics

    default = asset_stage.GetDefaultPrim()
    prims = list(Usd.PrimRange(default, Usd.TraverseInstanceProxies())) if default else []
    for prim in prims:
        if prim.HasAPI(UsdPhysics.ArticulationRootAPI) and prim.HasAPI(UsdPhysics.RigidBodyAPI):
            return prim
    roots = [p for p in prims if p.HasAPI(UsdPhysics.ArticulationRootAPI)]
    search = [p for p in Usd.PrimRange(roots[0])] if roots else prims
    return next((p for p in search if p.HasAPI(UsdPhysics.RigidBodyAPI)), None)


def robot_test_stage(asset: Any, out_path: Any, name: Any = "microduck", fixed_base: Any = True, ground: Any = False,
                     height: Any = 0.0, overwrite: Any = False, dry_run: Any = True) -> dict[str, Any]:
    """Write a NEW small test stage the course builds by hand (04b5 fixed_base.usda, lesson 05 stand): Z up, metres,
    a PhysicsScene (gravity 9.81 down), the robot asset REFERENCED at /World/<name> (the asset file is never changed),
    and with fixed_base=True a FixedJoint 'FixedBase' from the world to the asset's articulation-root link (found by
    itself, e.g. trunk_base) at the link's own pose + height metres up, so nothing jumps on Play. ground=True adds a
    ground plane collider. dry_run=True (default) returns the .usda text only; an existing out_path needs
    overwrite=True (a .bak copy is kept)."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

    asset_path = Path(os.path.expanduser(str(asset))).resolve()
    out = Path(os.path.expanduser(str(out_path))).resolve()
    if not asset_path.is_file():
        return {"ok": False, "error": f"Asset not found: {asset_path}", "written": False}
    if out.suffix.lower() not in (".usda", ".usd"):
        return {"ok": False, "error": "out_path must end in .usda (readable) or .usd.", "written": False}
    if out == asset_path:
        return {"ok": False, "error": "out_path is the asset itself: the test stage must be a new file.", "written": False}
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
        return {"ok": False, "error": f"name {name!r} is not a valid prim name.", "written": False}
    lift = float(height or 0.0)
    asset_stage = Usd.Stage.Open(str(asset_path))
    if not asset_stage or not asset_stage.GetDefaultPrim():
        return {"ok": False, "error": "The asset has no default prim, so it cannot be referenced without a path.",
                "written": False}
    default = asset_stage.GetDefaultPrim()
    asset_mpu = UsdGeom.GetStageMetersPerUnit(asset_stage) or 1.0
    warnings = []
    if abs(asset_mpu - 1.0) > 1e-9 or UsdGeom.GetStageUpAxis(asset_stage) != "Z":
        warnings.append(f"The asset is {UsdGeom.GetStageUpAxis(asset_stage)} up, metersPerUnit {asset_mpu}; the test "
                        "stage is Z up in metres (units_check explains the mismatch).")
    body = _root_body(asset_stage) if fixed_base else None
    if fixed_base and body is None:
        return {"ok": False, "error": "No rigid body found below the asset's articulation root to fix.", "written": False}
    rel = os.path.relpath(asset_path, out.parent).replace("\\", "/")
    rel = rel if rel.startswith(".") else "./" + rel
    layer = Sdf.Layer.CreateAnonymous(".usda")
    stage = Usd.Stage.Open(layer)
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    scene = UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    scene.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
    scene.CreateGravityMagnitudeAttr(9.81)
    robot = UsdGeom.Xform.Define(stage, f"/World/{name}")
    robot.GetPrim().GetReferences().AddReference(str(asset_path))  # absolute while composing; relative in the file
    if lift and not fixed_base:
        robot.AddTranslateOp().Set(Gf.Vec3d(0, 0, lift))
    fixed_info = None
    if fixed_base:
        xf = UsdGeom.Xformable(body).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        pos = xf.ExtractTranslation() * asset_mpu + Gf.Vec3d(0, 0, lift)
        rot = xf.RemoveScaleShear().ExtractRotationQuat()
        body_path = Sdf.Path(f"/World/{name}").AppendPath(body.GetPath().MakeRelativePath(default.GetPath()))
        if lift:
            robot.AddTranslateOp().Set(Gf.Vec3d(0, 0, lift))
        joint = UsdPhysics.FixedJoint.Define(stage, "/World/FixedBase")
        joint.CreateBody1Rel().SetTargets([body_path])
        joint.CreateLocalPos0Attr(Gf.Vec3f(*pos))
        joint.CreateLocalRot0Attr(Gf.Quatf(rot.GetReal(), Gf.Vec3f(rot.GetImaginary())))
        joint.CreateLocalPos1Attr(Gf.Vec3f(0, 0, 0))
        joint.CreateLocalRot1Attr(Gf.Quatf(1, 0, 0, 0))
        fixed_info = {"body1": str(body_path), "world_position": [round(v, 6) for v in pos]}
    if ground:
        plane = UsdGeom.Plane.Define(stage, "/World/GroundPlane")
        plane.CreateAxisAttr("Z")
        plane.CreateWidthAttr(20.0)
        plane.CreateLengthAttr(20.0)
        UsdPhysics.CollisionAPI.Apply(plane.GetPrim())
    layer.comment = (f"Test stage made by robot_test_stage: {name} referenced from {rel}, "
                     + ("base fixed to the world" if fixed_base else "free base") + (", ground plane" if ground else "")
                     + ". The asset file is not changed.")
    text = layer.ExportToString().replace(f"@{asset_path.as_posix()}@", f"@{rel}@").replace(f"@{asset_path}@", f"@{rel}@")
    layer = Sdf.Layer.CreateAnonymous(".usda")  # a fresh layer with no stage on it: the relative path is not resolved
    layer.ImportFromString(text)
    plan = {"out_path": str(out), "reference": rel, "fixed_joint": fixed_info, "ground": bool(ground), "height_m": lift}
    if out.exists() and overwrite is not True:
        return {"ok": False, "error": f"{out} exists; pass overwrite=True (a .bak copy is kept).", "plan": plan,
                "written": False}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan, "usda": text, "warnings": warnings,
                "plain": "Preview only. Call again with dry_run=False to write the file, then open it in Isaac Sim."}
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        backup = out.with_name(out.name + ".bak")
        backup.write_bytes(out.read_bytes())
    if not layer.Export(str(out)):
        return {"ok": False, "error": f"Could not write {out}", "written": False}
    return {"ok": True, "dry_run": False, "written": True, "plan": plan, "warnings": warnings,
            "plain": f"Wrote {out.name}. Open it in Isaac Sim (File > Open) and press Play: "
                     + ("the robot hangs from its base and its legs swing freely." if fixed_base and not ground else
                        "it should stand still.")}


# ---------------------------------------------------------------------------------------------- joint properties
def _api_schemas(prim: Any) -> list[str]:
    """Applied API schema names as authored (also ones this pxr has no schema class for, like PhysxJointAPI)."""
    listop = prim.GetMetadata("apiSchemas")
    return list(listop.GetAddedOrExplicitItems()) if listop else []


_PHYSX = {"friction": "physxJoint:jointFriction", "armature": "physxJoint:armature",
          "max_velocity": "physxJoint:maxJointVelocity"}


def robot_joint_properties(stage: Any, robot: Any = None, joints: Any = "*", friction: Any = None,
                           armature: Any = None, max_velocity_deg_s: Any = None, max_velocity_rpm: Any = None,
                           max_force: Any = None, stiffness_si: Any = None, damping_si: Any = None,
                           undo_stack: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """Preview (default) or set joint properties on many hinges/sliders at once, the course's Shift-click edits:
    friction (Joint Friction), armature, max velocity (deg/s, or max_velocity_rpm: 123 rpm = 738 deg/s), max force
    (N*m), and stiffness_si / damping_si in N*m/rad and N*m*s/rad, converted to USD's per-degree drive values
    (x pi/180: 0.554 -> 0.00967). joints = '*' (all), a name pattern ('*knee*', 'neck_*') or a list of names.
    One undoable edit in the current edit target (scene_undo_last takes it back); values read back after writing."""
    from pxr import Sdf, UsdPhysics

    root = _robot_prim(stage, robot)
    from pxr import Usd

    found = [p for p in Usd.PrimRange(root, Usd.TraverseInstanceProxies())
             if p.IsA(UsdPhysics.RevoluteJoint) or p.IsA(UsdPhysics.PrismaticJoint)]
    patterns = [joints] if isinstance(joints, str) else list(joints or ["*"])
    chosen = [p for p in found if any(fnmatch(p.GetName(), str(pat)) for pat in patterns)]
    if not chosen:
        return {"ok": False, "error": f"No hinge/slider under {root.GetPath()} matches {patterns}.",
                "joints_found": [p.GetName() for p in found][:30], "written": False}
    notes = []
    velocity = max_velocity_deg_s
    if max_velocity_rpm is not None:
        velocity = float(max_velocity_rpm) * 6.0
        notes.append(f"{float(max_velocity_rpm):g} rpm x 360 deg / 60 s = {velocity:g} deg/s")
    values = {"friction": friction, "armature": armature, "max_velocity": velocity}
    writes_common = {k: float(v) for k, v in values.items() if v is not None}
    if max_force is not None:
        writes_common["max_force"] = float(max_force)
    if stiffness_si is not None:
        notes.append(f"stiffness {float(stiffness_si):g} N*m/rad x pi/180 = {float(stiffness_si) * RAD:.6g} per degree")
    if damping_si is not None:
        notes.append(f"damping {float(damping_si):g} N*m*s/rad x pi/180 = {float(damping_si) * RAD:.6g} per degree")
    if not writes_common and stiffness_si is None and damping_si is None:
        return {"ok": False, "error": "Pass at least one of friction, armature, max_velocity_deg_s / max_velocity_rpm, "
                "max_force, stiffness_si, damping_si.", "written": False}
    for key, value in writes_common.items():
        if value < 0 or not math.isfinite(value):
            return {"ok": False, "error": f"{key} must be a number >= 0, got {value}.", "written": False}
    if any(p.IsInstanceProxy() for p in chosen):
        return {"ok": False, "error": "Some joints are inside an instance (instance proxies): edit the asset or make "
                "it non-instanceable first (instance_edit_help).", "written": False}
    plan = []
    for prim in chosen:
        revolute = prim.IsA(UsdPhysics.RevoluteJoint)
        inst = "angular" if revolute else "linear"
        conv = RAD if revolute else 1.0
        attrs: dict[str, float] = {}
        for key in ("friction", "armature", "max_velocity"):
            if key in writes_common:
                attrs[_PHYSX[key]] = writes_common[key]
        if "max_force" in writes_common:
            attrs[f"drive:{inst}:physics:maxForce"] = writes_common["max_force"]
        if stiffness_si is not None:
            attrs[f"drive:{inst}:physics:stiffness"] = float(stiffness_si) * conv
        if damping_si is not None:
            attrs[f"drive:{inst}:physics:damping"] = float(damping_si) * conv
        before = {name: (prim.GetAttribute(name).Get() if prim.GetAttribute(name) else None) for name in attrs}
        plan.append({"joint": prim.GetName(), "path": str(prim.GetPath()), "before": before, "after": attrs,
                     "_prim": prim, "_inst": inst})
    public = [{k: v for k, v in step.items() if not k.startswith("_")} for step in plan]
    target = stage.GetEditTarget().GetLayer()
    summary = {"joints": len(plan), "edit_target": target.GetDisplayName(), "conversions": notes}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, **summary, "plan": public,
                "plain": f"Would set {len(attrs)} value(s) on {len(plan)} joint(s) in {target.GetDisplayName()}. "
                         "Run again with dry_run=False."}
    if not target.permissionToEdit:
        return {"ok": False, "error": f"{target.GetDisplayName()} is read-only.", "written": False}

    def write() -> None:
        for step in plan:
            prim = step["_prim"]
            if any(name.startswith("physxJoint:") for name in step["after"]) and "PhysxJointAPI" not in _api_schemas(prim):
                prim.AddAppliedSchema("PhysxJointAPI")
            if any(name.startswith("drive:") for name in step["after"]):
                UsdPhysics.DriveAPI.Apply(prim, step["_inst"])
            for name, value in step["after"].items():
                attr = prim.GetAttribute(name) or prim.CreateAttribute(name, Sdf.ValueTypeNames.Float)
                attr.Set(value)

    from .kit_commands import run_undoable

    kwargs = {"stack": undo_stack} if undo_stack is not None else {}
    run_undoable(f"Joint properties on {len(plan)} joint(s)", stage, [], write,
                 shallow=[step["_prim"].GetPath() for step in plan], **kwargs)
    readback = [{"joint": s["joint"], **{n: s["_prim"].GetAttribute(n).Get() for n in s["after"]}} for s in plan]
    return {"ok": True, "dry_run": False, "written": True, **summary, "readback": readback,
            "plain": f"Set on {len(plan)} joint(s) in {target.GetDisplayName()} (not saved). scene_undo_last takes it back."}
