"""file_diff_explain: what changed between two versions of a USD file, in plain words (read-only).

Why: the user keeps .bak copies before every save (N_02_PCB_Router.usd.bak, Factory.usd.bak, nova_mat.usda.bak...)
but could not see what the save changed. A text diff is useless for binary .usd files and noisy for .usda (Composer
rewrites the header, reorders, reformats numbers). This compares the two files SPEC BY SPEC with Sdf (what USD itself
reads): prims added / removed / turned into overrides, attribute values (was -> now), animation keys, material
bindings and other relationships, composition arcs (references, payloads, sublayers, variant selections, inherits),
applied schemas, kind, instanceable, active, and file metadata (upAxis, metersPerUnit, defaultPrim). Each change
becomes one plain sentence. Formatting-only differences (number formatting, order of specs) are ignored.

A '.bak' file is copied to a temporary file with the real extension first (Sdf picks the file format from the
extension). Nothing is written next to the user's files.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

try:
    from pxr import Sdf
except ImportError:  # pragma: no cover
    Sdf = None

MAX_CHANGES = 400
_APP_VIEW = ("/OmniverseKit_", "/Render/OmniverseKit", "/Render/Vars", "/Render/RenderProduct")
MAX_SPECS = 200_000
_LAYER_KEYS = ("upAxis", "metersPerUnit", "defaultPrim", "startTimeCode", "endTimeCode", "timeCodesPerSecond",
               "framesPerSecond", "kilogramsPerUnit")
_PRIM_FIELDS = ("specifier", "typeName", "active", "instanceable", "kind", "apiSchemas", "references", "payload",
                "inheritPaths", "specializes", "variantSelection", "variantSetNames", "hidden", "documentation")
_FRIENDLY = {
    "references": "references (shows another file inside this prim)",
    "payload": "payloads (a reference you can unload)",
    "inheritPaths": "inherits (class it follows)",
    "specializes": "specializes (fallback class)",
    "variantSelection": "variant selection",
    "variantSetNames": "variant menus",
    "apiSchemas": "applied schemas (extra abilities: material binding, physics, ...)",
    "instanceable": "instanceable (shares one copy of its insides)",
    "kind": "kind (model role: component / assembly / group)",
}


def _text(value: Any) -> str:
    if value is None:
        return "(not set)"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, Sdf.AssetPath):
        return f"@{value.path}@"
    if hasattr(value, "GetAddedOrExplicitItems") or hasattr(value, "explicitItems"):
        return _listop(value)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_text(v)}" for k, v in sorted(value.items())) + "}"
    try:
        if not isinstance(value, str) and len(value) <= 16:
            return "(" + ", ".join(_text(v) for v in value) + ")"
        if not isinstance(value, str):
            return f"[{len(value)} values]"
    except TypeError:
        pass
    text = str(value)
    return text if len(text) <= 120 else text[:117] + "..."


def _listop(op: Any) -> str:
    parts = []
    for field in ("explicitItems", "prependedItems", "appendedItems", "deletedItems"):
        items = list(getattr(op, field, []) or [])
        if items:
            label = {"explicitItems": "", "prependedItems": "prepend ", "appendedItems": "append ",
                     "deletedItems": "delete "}[field]
            parts.append(label + ", ".join(_item(i) for i in items))
    return "; ".join(parts) or "(empty)"


def _item(item: Any) -> str:
    asset = getattr(item, "assetPath", None)
    if asset is not None:
        prim = getattr(item, "primPath", None)
        return f"@{asset}@" + (f"<{prim}>" if prim and not prim.isEmpty else "")
    return str(item)


def _open(path: str, temp_dir: str) -> Any:
    real = Path(path)
    if real.suffix.lower() in (".bak", ".old", ".orig") or real.suffix.lower() not in (".usd", ".usda", ".usdc"):
        stem_ext = Path(real.stem).suffix.lower()
        ext = stem_ext if stem_ext in (".usd", ".usda", ".usdc") else ".usd"
        copy = Path(temp_dir) / f"{real.stem.replace('.', '_')}_{len(os.listdir(temp_dir))}{ext}"
        shutil.copyfile(real, copy)
        path = str(copy)
    layer = Sdf.Layer.OpenAsAnonymous(path)
    if layer is None:
        raise ValueError(f"USD could not read {real.name}")
    return layer


def _collect(layer: Any) -> dict[str, dict[str, Any]]:
    """{path: {'kind': 'prim'|'attribute'|'relationship', fields...}} for every spec in the layer."""
    paths: list[Any] = []
    layer.Traverse(Sdf.Path.absoluteRootPath, paths.append)
    if len(paths) > MAX_SPECS:
        raise ValueError(f"{layer.GetDisplayName()} has more than {MAX_SPECS} specs; compare a smaller file")
    out: dict[str, dict[str, Any]] = {}
    for path in paths:
        if path == Sdf.Path.absoluteRootPath:
            continue
        spec = layer.GetObjectAtPath(path)
        if spec is None:
            continue
        if path.IsPrimPath() or path.IsPrimVariantSelectionPath():
            if not path.IsPrimPath():
                continue  # the variant itself: its prims/properties are collected under it
            info = {"_type": "prim"}
            for key in _PRIM_FIELDS:
                if spec.HasInfo(key):
                    info[key] = _text(spec.GetInfo(key))
            out[str(path)] = info
        elif path.IsPropertyPath():
            if isinstance(spec, Sdf.RelationshipSpec):
                info = {"_type": "relationship", "targets": _listop(spec.targetPathList)}
            elif isinstance(spec, Sdf.AttributeSpec):
                info = {"_type": "attribute", "type": str(spec.typeName),
                        "value": _text(spec.default) if spec.HasDefaultValue() else None}
                if spec.HasInfo("connectionPaths"):
                    info["connection"] = _listop(spec.connectionPathList)
                samples = layer.ListTimeSamplesForPath(path)
                if samples:
                    info["keys"] = len(samples)
                    info["key_values"] = _text([layer.QueryTimeSample(path, t) for t in list(samples)[:6]])
                    info["key_times"] = _text(list(samples)[:6])
                if spec.HasInfo("variability") and spec.variability == Sdf.VariabilityUniform:
                    info["uniform"] = True
            else:
                continue
            out[str(path)] = info
    return out


def _where(path: str) -> str:
    return path.replace("{", " {variant ").replace("}", "}")


def _explain(path: str, old: dict[str, Any] | None, new: dict[str, Any] | None) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    kind = (new or old)["_type"]

    def add(change: str, text: str) -> None:
        rows.append({"path": path, "change": change, "plain": text})

    if kind == "prim":
        if old is None:
            spec, typ = new.get("specifier", ""), new.get("typeName", "")
            if "Over" in spec:
                add("added", f"New override (over) on {_where(path)}: it only changes something defined elsewhere.")
            else:
                add("added", f"New prim {_where(path)}" + (f" ({typ})" if typ and typ != "(not set)" else "") + ".")
            for key in ("references", "payload", "inheritPaths", "variantSelection", "apiSchemas", "kind",
                        "instanceable", "active"):
                if key in new:
                    add("added", f"{_where(path)}: {_FRIENDLY.get(key, key)} = {new[key]}.")
            return rows
        if new is None:
            add("removed", f"Prim {_where(path)} was removed from this file (its overrides and children too).")
            return rows
        for key in _PRIM_FIELDS:
            a, b = old.get(key), new.get(key)
            if a != b:
                label = _FRIENDLY.get(key, key)
                if key == "specifier":
                    add("changed", f"{_where(path)} went from {a} to {b} "
                                   f"({'now it CREATES the prim' if 'Def' in str(b) else 'now it only CHANGES it'}).")
                elif a is None:
                    add("changed", f"{_where(path)}: {label} set to {b}.")
                elif b is None:
                    add("changed", f"{_where(path)}: {label} removed (was {a}).")
                else:
                    add("changed", f"{_where(path)}: {label} was {a}, now {b}.")
        return rows
    prim, _, name = path.rpartition(".")
    if kind == "relationship":
        target = (new or {}).get("targets")
        if name.startswith("material:binding"):
            if old is None:
                add("added", f"{_where(prim)} now uses material {target}.")
            elif new is None:
                add("removed", f"{_where(prim)} no longer has its material binding here (was {old['targets']}).")
            elif old["targets"] != target:
                add("changed", f"{_where(prim)} changed material: was {old['targets']}, now {target}.")
            return rows
        if old is None:
            add("added", f"{_where(prim)}: new relationship {name} -> {target}.")
        elif new is None:
            add("removed", f"{_where(prim)}: relationship {name} removed.")
        elif old["targets"] != target:
            add("changed", f"{_where(prim)}: {name} was -> {old['targets']}, now -> {target}.")
        return rows
    # attribute
    if old is None:
        bits = []
        if new.get("value") is not None:
            bits.append(f"= {new['value']}")
        if new.get("keys"):
            bits.append(f"animated with {new['keys']} keys")
        if new.get("connection"):
            bits.append(f"connected to {new['connection']}")
        add("added", f"{_where(prim)}: {name} " + (", ".join(bits) if bits else "declared (no value)") + ".")
        return rows
    if new is None:
        add("removed", f"{_where(prim)}: {name} removed here (was {old.get('value')}); the next weaker opinion or the "
                       "schema fallback shows now.")
        return rows
    if old.get("value") != new.get("value"):
        add("changed", f"{_where(prim)}: {name} was {old.get('value')}, now {new.get('value')}.")
    if old.get("keys") != new.get("keys") or old.get("key_values") != new.get("key_values") \
            or old.get("key_times") != new.get("key_times"):
        add("changed", f"{_where(prim)}: {name} animation changed ({old.get('keys') or 0} -> "
                       f"{new.get('keys') or 0} keys; values now {new.get('key_values') or '-'}).")
    if old.get("connection") != new.get("connection"):
        add("changed", f"{_where(prim)}: {name} connection was {old.get('connection')}, now {new.get('connection')}.")
    if old.get("type") != new.get("type"):
        add("changed", f"{_where(prim)}: {name} type was {old['type']}, now {new['type']} (a different value type "
                       "can break what reads it).")
    return rows


def _layer_meta(layer: Any) -> dict[str, str]:
    meta = {}
    root = layer.pseudoRoot
    for key in _LAYER_KEYS:
        if root.HasInfo(key):
            meta[key] = _text(root.GetInfo(key))
    meta["subLayers"] = _text(list(layer.subLayerPaths))
    return meta


def file_diff_explain(old_path: str, new_path: Any = None, prim: Any = None, limit: Any = 80) -> dict[str, Any]:
    """Read-only: what changed between two versions of a USD file (.usd/.usda/.usdc, also a '.bak' copy), spec by
    spec, each change in one plain sentence: prims added/removed, values was -> now, animation keys, material
    bindings, references/payloads/sublayers/variant selections, kind/instanceable/active, upAxis/metersPerUnit.
    new_path defaults to old_path without '.bak'. prim limits it to one prim and everything under it."""
    if Sdf is None:
        return {"ok": False, "error": "USD Python bindings (pxr) are not available"}
    if not isinstance(old_path, str) or not os.path.isfile(old_path):
        return {"ok": False, "error": f"old_path must be an existing file, not {old_path!r}"}
    if new_path is None:
        base, ext = os.path.splitext(old_path)
        if ext.lower() not in (".bak", ".old", ".orig"):
            return {"ok": False, "error": "Give new_path too (old_path is not a .bak copy)"}
        new_path = base
    if not isinstance(new_path, str) or not os.path.isfile(new_path):
        return {"ok": False, "error": f"new_path must be an existing file, not {new_path!r}"}
    try:
        count = max(5, min(int(limit), MAX_CHANGES))
    except (TypeError, ValueError):
        count = 80
    temp = tempfile.mkdtemp(prefix="file_diff_")
    try:
        old_layer, new_layer = _open(old_path, temp), _open(new_path, temp)
        result = diff_layers(old_layer, new_layer, prim, count)
    except Exception as exc:  # noqa: BLE001 - read-only
        return {"ok": False, "error": f"Could not read the files: {type(exc).__name__}: {exc}"[:400]}
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return {"ok": True, "read_only": True, "old": os.path.basename(old_path), "new": os.path.basename(new_path),
            **result}


def diff_layers(old_layer: Any, new_layer: Any, prim: Any = None, count: int = 80) -> dict[str, Any]:
    """The spec-by-spec plain-sentence diff of two open Sdf layers (shared by file_diff_explain and
    save_preflight, which compares the open, unsaved layer with its file on disk)."""
    old_specs, new_specs = _collect(old_layer), _collect(new_layer)
    old_meta, new_meta = _layer_meta(old_layer), _layer_meta(new_layer)
    rows: list[dict[str, str]] = []
    for key in sorted(set(old_meta) | set(new_meta)):
        if old_meta.get(key) != new_meta.get(key):
            note = {"upAxis": " (which way is up: everything may look rotated)",
                    "metersPerUnit": " (the unit size: everything may look 10x/100x/1000x off)",
                    "subLayers": " (the stack of layers this file pulls in)",
                    "defaultPrim": " (what a reference to this file shows)"}.get(key, "")
            rows.append({"path": "(file)", "change": "changed",
                         "plain": f"File setting {key}{note}: was {old_meta.get(key, '(not set)')}, "
                                  f"now {new_meta.get(key, '(not set)')}."})
    scope = prim if isinstance(prim, str) and prim.startswith("/") else None
    removed_prims = set()
    app_view: list[str] = []
    for path in sorted(set(old_specs) | set(new_specs)):
        if path.startswith(_APP_VIEW) and old_specs.get(path) != new_specs.get(path):
            app_view.append(path)  # Composer/Isaac's own camera + viewport settings: harmless, summarised below
            continue
        if scope and not (path == scope or path.startswith(scope + "/") or path.startswith(scope + ".")
                          or path.startswith(scope + "{")):
            continue
        a, b = old_specs.get(path), new_specs.get(path)
        if a == b:
            continue
        # A removed/added prim's children are covered by the prim's own sentence.
        parent = next((p for p in removed_prims if path.startswith(p + "/") or path.startswith(p + ".")
                       or path.startswith(p + "{")), None)
        if parent:
            continue
        if a is None and b["_type"] == "prim" and "Over" in b.get("specifier", "") and set(b) <= {
                "_type", "specifier"} and not any(p.startswith(path + ".") for p in new_specs):
            continue  # a pass-through over (only there to reach a child): the child's line says what changed
        new_rows = _explain(path, a, b)
        # A new DEF prim (or a removed prim) speaks for everything inside it; a new OVER does not, because its
        # children are where the real change lives (seen on nova_mat.usda: the paint binding sat 2 levels under
        # a new over and was hidden).
        if (a or b)["_type"] == "prim" and (b is None or (a is None and "Over" not in b.get("specifier", ""))):
            removed_prims.add(path)
            inside = [p for p in (new_specs if a is None else old_specs) if p.startswith(path + "/")
                      and (new_specs if a is None else old_specs)[p]["_type"] == "prim"]
            if inside and new_rows:
                names = sorted({p[len(path) + 1:].split("/")[0] for p in inside})
                new_rows[0]["plain"] += (f" It {'contains' if a is None else 'contained'} {len(inside)} prim(s) "
                                         f"inside, e.g. {', '.join(names[:5])}.")
        rows.extend(new_rows)
    if app_view:
        # Seen on Factory.usd.bak vs Factory.usd: 17 of 18 lines were the app's own perspective camera and viewport
        # resolution, written on every save.
        rows.append({"path": "(app view)", "change": "app_view",
                     "plain": f"The app also saved its own view ({len(app_view)} line(s): the perspective camera "
                              "position and viewport settings under /OmniverseKit_* and /Render). Harmless: it is where "
                              "you were looking, not part of your scene."})
    added = sum(1 for r in rows if r["change"] == "added")
    removed = sum(1 for r in rows if r["change"] == "removed")
    changed = sum(1 for r in rows if r["change"] == "changed")
    real = len(rows) - (1 if app_view else 0)
    plain = ("The two files are the same to USD (only formatting may differ)" if not real else
             f"{real} change(s): {added} added, {changed} changed, {removed} removed") + (
        " (plus the app's own saved view)." if app_view else ".")
    return {"plain": plain, "real_changes": real, "app_view_lines": len(app_view), "changes": rows[:count], "shown": min(count, len(rows)), "total": len(rows),
            "specs_compared": len(set(old_specs) | set(new_specs)),
            "note": "Compared spec by spec as USD reads them: number formatting and spec order do not count."}
