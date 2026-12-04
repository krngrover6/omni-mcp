"""instance_opportunities: which repeated parts of a scene could be SHARED (instanced) and what it would save.

instancing_report counts what is already shared and lists assets referenced many times. This goes one level deeper,
like a performance engineer: it fingerprints every mesh (points, face lists, normals, bound material) and finds
geometry that is byte-for-byte identical but stored again and again, then says for each group

- how many copies, how many prims and how much geometry memory sharing would save (an estimate),
- which prim to make instanceable, and whether that alone works: USD only shares a prim that is brought in by a
  composition arc (reference/payload/inherit...). Copies typed out inline (CAD converters do this) are NOT shared by
  ticking Instanceable: they first need to become references to one asset file (or a PointInstancer).

Read-only: nothing is changed. The fix tools are scene_make_instanceable (preview) and asset_scaffold / scene_scatter.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

MAX_MESHES = 200_000
MAX_GROUPS = 40
_ARC_HINT = ("references", "payload", "inheritPaths", "specializes")


def _digest(*arrays: Any) -> str:
    sha = hashlib.sha1()
    for array in arrays:
        if array is None:
            sha.update(b"-")
            continue
        try:
            sha.update(memoryview(array).cast("B"))
        except (TypeError, ValueError, NotImplementedError):
            sha.update(repr(array).encode())
        sha.update(b"|")
    return sha.hexdigest()


def _material(prim: Any) -> str:
    try:
        from pxr import UsdShade

        material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        return material.GetPrim().GetName() if material else ""
    except Exception:  # noqa: BLE001 - binding API missing: geometry alone decides
        return ""


def _arc_root(prim: Any, stop: Any) -> Any:
    """The nearest ancestor (or the prim) that is brought in by a reference/payload/inherit: the prim whose
    Instanceable tick would really share this mesh. None if the mesh was typed out inline."""
    node = prim
    while node and node != stop and not node.IsPseudoRoot():
        if node.HasAuthoredReferences() or node.HasAuthoredPayloads() or node.HasAuthoredInherits() \
                or node.HasAuthoredSpecializes():
            return node
        node = node.GetParent()
    return None


def _subtree_prims(prim: Any) -> int:
    from pxr import Usd

    return sum(1 for _ in Usd.PrimRange(prim))


def instance_opportunities(stage: Any, root_path: Any = None, min_repeats: Any = 3, limit: Any = 15) -> dict[str, Any]:
    """Read-only: identical meshes stored again and again (fingerprint of points + faces + normals + material), grouped,
    with the prims and geometry memory that instancing would save, which prim to make instanceable, and whether that
    works as is (copies brought in by a reference) or needs a reference/PointInstancer first (inline CAD copies).
    root_path limits the search; min_repeats = smallest group (2+); limit = groups listed (1-40)."""
    from pxr import Usd, UsdGeom

    try:
        repeats = max(2, int(min_repeats))
    except (TypeError, ValueError):
        repeats = 3
    try:
        shown = max(1, min(int(limit), MAX_GROUPS))
    except (TypeError, ValueError):
        shown = 15
    root = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) and root_path.startswith("/") \
        else stage.GetPseudoRoot()
    if not root:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    groups: dict[str, list[Any]] = defaultdict(list)
    sizes: dict[str, int] = {}
    npoints: dict[str, int] = {}
    meshes = already_shared = 0
    for prim in Usd.PrimRange(root):  # instance proxies are skipped: their geometry is already shared
        if prim.IsInstance():
            already_shared += 1
            continue
        if not prim.IsA(UsdGeom.Mesh):
            continue
        meshes += 1
        if meshes > MAX_MESHES:
            break
        mesh = UsdGeom.Mesh(prim)
        points = mesh.GetPointsAttr().Get()
        if not points:
            continue
        counts = mesh.GetFaceVertexCountsAttr().Get()
        indices = mesh.GetFaceVertexIndicesAttr().Get()
        normals = mesh.GetNormalsAttr().Get()
        key = _digest(points, counts, indices, normals) + "/" + _material(prim)
        groups[key].append(prim)
        npoints[key] = len(points)
        sizes[key] = len(points) * 12 + (len(indices or []) + len(counts or [])) * 4 + len(normals or []) * 12
    found = []
    for key, prims in groups.items():
        if len(prims) < repeats:
            continue
        roots = [_arc_root(prim, root) for prim in prims]
        # A reference only shares a copy when EACH copy has its own reference root (seen on nova_opt.usda: all CAD
        # copies sit under the one payload /World/nova_master, and ticking that shares nothing between them).
        own = len({str(r.GetPath()) for r in roots if r is not None}) == len(prims) and all(roots)
        not_instanced = [r for r in roots if r is not None and not r.IsInstanceable()] if own else []
        if own and not not_instanced:
            continue  # every copy already sits under its own instanceable reference
        per_copy = _subtree_prims(roots[0]) if own else 1
        saved_prims = (len(prims) - 1) * max(1, per_copy)
        saved_bytes = (len(prims) - 1) * sizes[key]
        inline = not own
        if inline:
            fix = ("These copies are typed out inline (no reference of their own), so ticking Instanceable alone "
                   "shares NOTHING. "
                   "Make one asset file of the part and reference it in each place (asset_scaffold), then tick "
                   "Instanceable on each reference; or, for many plain copies, a PointInstancer (scene_scatter).")
        else:
            fix = ("Each copy comes in through a reference/payload: tick Instanceable on these prims "
                   f"(scene_make_instanceable(paths=[...], dry_run=True)), e.g. {str(not_instanced[0].GetPath())}."
                   if not_instanced else "Already instanceable.")
        found.append({"mesh": prims[0].GetName(), "copies": len(prims), "points_per_copy": npoints[key],
                      "material": key.split("/", 1)[1] or None,
                      "examples": [str(p.GetPath()) for p in prims[:4]],
                      "brought_in_by_reference": not inline,
                      "inside_one_reference": str(roots[0].GetPath()) if inline and roots[0] is not None else None,
                      "make_instanceable": sorted({str(r.GetPath()) for r in not_instanced})[:6],
                      "would_save_prims": saved_prims, "would_save_mb": round(saved_bytes / 1e6, 2),
                      "would_save_bytes": saved_bytes, "fix": fix})
    found.sort(key=lambda g: (-g["would_save_mb"], -g["copies"]))
    tiny = [g for g in found if g["would_save_mb"] < 0.05 and g["would_save_prims"] < 50]
    found = [g for g in found if g not in tiny]
    total_prims = sum(g["would_save_prims"] for g in found)
    total_bytes = sum(g["would_save_bytes"] for g in found)
    if not found:
        plain = (f"No repeated geometry worth sharing{f' ({len(tiny)} tiny group(s) skipped)' if tiny else ''}: {meshes} mesh(es) checked, {already_shared} instance(s) "
                 "already shared.")
    else:
        top = found[0]
        plain = (f"{len(found)} group(s) of identical meshes are stored again and again: sharing them would save "
                 f"~{total_prims} prims and ~{total_bytes / 1e6:.1f} MB of geometry. Biggest: '{top['mesh']}' x"
                 f"{top['copies']} (~{top['would_save_mb']} MB). " +
                 ("All come in by reference: ticking Instanceable is enough." if all(
                     g["brought_in_by_reference"] for g in found) else
                  "Some copies are inline (no reference of their own): Instanceable alone will not share those."))
        easy = next((g for g in found if g["brought_in_by_reference"]), None)
        if easy and easy is not top:
            plain += (f" Easy win: '{easy['mesh']}' x{easy['copies']} comes in by reference: tick Instanceable on "
                      f"its copies (~{easy['would_save_prims']} prims).")
    return {"ok": True, "read_only": True, "meshes_checked": min(meshes, MAX_MESHES),
            "already_instances": already_shared,
            "groups": [{k: v for k, v in g.items() if k != "would_save_bytes"} for g in found[:shown]], "groups_total": len(found),
            "tiny_groups_skipped": len(tiny),
            "would_save_prims": total_prims, "would_save_mb": round(total_bytes / 1e6, 2), "plain": plain,
            "how_it_works": "Meshes match when their points, faces, normals and bound material are identical "
                            "(byte for byte). Memory = geometry arrays only (an estimate; textures not counted).",
            "careful": "Instanced insides cannot be edited copy by copy (instance proxies). Instance stable repeated "
                       "parts (bolts, fences, wheels), not parts you still paint one by one."}
