"""scene_checkpoint / scene_checkpoint_list / scene_checkpoint_restore: a named "save point" before a risky step.

Learned live (2026-11-29): Ctrl+Z did not undo Composer's Scene Optimizer, and Asset Validator "Fix Selected" wrote
into a payloaded file. "Reopen without saving" only helps when everything was saved first. A checkpoint copies the
CURRENT text of the open stage's layers (saved or not) into scene_checkpoints/<scene>/<time>_<name>/ in the workspace
(nothing in the scene changes). Restore puts that text back into the open layers in memory (preview first, then
dry_run=False): the app shows them as unsaved, so you look, then save or not. Layers that changed but were not in the
checkpoint are listed, never touched.

scope='stack' (default) = root layer + its sublayers. scope='used' = every file the stage uses (referenced and
payloaded assets too), skipping files over MAX_FILE_MB on disk: use it before Validator fixes / Scene Optimizer.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

CHECKPOINT_ENV = "OMNIVERSE_CHECKPOINT_DIR"
MAX_FILE_MB = 50.0
MAX_TEXT_CHARS = 150_000_000
KEEP_HINT = 20


def _base() -> Path:
    configured = os.environ.get(CHECKPOINT_ENV, "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "scene_checkpoints"


def _scene_dir(stage: Any) -> Path:
    root = stage.GetRootLayer()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(root.GetDisplayName() or "scene").stem)[:40] or "scene"
    digest = hashlib.sha1(root.identifier.encode("utf-8")).hexdigest()[:8]
    return _base() / f"{stem}_{digest}"


def _layers(stage: Any, scope: str) -> list[Any]:
    session = {layer.identifier for layer in stage.GetLayerStack(includeSessionLayers=True)} - \
        {layer.identifier for layer in stage.GetLayerStack(includeSessionLayers=False)}
    if scope == "used":
        layers = [l for l in stage.GetUsedLayers(includeClipLayers=False)
                  if l.identifier not in session and (not l.anonymous or l == stage.GetRootLayer())]
    else:
        layers = list(stage.GetLayerStack(includeSessionLayers=False))
    root = stage.GetRootLayer()
    return sorted(layers, key=lambda l: (l != root, l.identifier))


def _role(stage: Any, layer: Any) -> str:
    if layer == stage.GetRootLayer():
        return "scene file"
    stack = {l.identifier for l in stage.GetLayerStack(includeSessionLayers=False)}
    return "sublayer" if layer.identifier in stack else "asset (reference/payload)"


def _too_big(layer: Any) -> bool:
    path = layer.realPath
    try:
        return bool(path) and os.path.getsize(path) > MAX_FILE_MB * 1e6 and not layer.dirty
    except OSError:
        return False


def scene_checkpoint(stage: Any, name: Any = "", scope: Any = "stack") -> dict[str, Any]:
    """Save point before a risky step (Scene Optimizer, Validator 'Fix', big edits): copies the current text of the
    open scene's layers, saved or not, into scene_checkpoints/ in the workspace. Nothing in the scene changes.
    scope='stack' = root + sublayers; 'used' = also referenced/payloaded files (under 50 MB each, or unsaved).
    Go back with scene_checkpoint_restore."""
    scope = "used" if scope == "used" else "stack"
    label = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip())[:40] or "checkpoint"
    folder = _scene_dir(stage) / f"{time.strftime('%Y%m%d_%H%M%S')}_{label}"
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = folder.with_name(f"{folder.name}_{suffix}")
    folder.mkdir(parents=True)
    saved, skipped = [], []
    for index, layer in enumerate(_layers(stage, scope)):
        display = layer.GetDisplayName() or "layer"
        if _too_big(layer):
            skipped.append({"file": display, "why": f"over {MAX_FILE_MB:g} MB on disk, no unsaved changes"})
            continue
        text = layer.ExportToString()
        if len(text) > MAX_TEXT_CHARS:
            skipped.append({"file": display, "why": "text too big"})
            continue
        file_name = f"{index:02d}_{re.sub(r'[^A-Za-z0-9_.-]+', '_', Path(display).stem)[:40]}.usda"
        (folder / file_name).write_text(text, encoding="utf-8", newline="\n")
        saved.append({"identifier": layer.identifier, "file": file_name, "display": display,
                      "role": _role(stage, layer), "unsaved_at_checkpoint": bool(layer.dirty), "chars": len(text)})
    manifest = {"root": stage.GetRootLayer().identifier, "name": label, "scope": scope,
                "created": time.strftime("%Y-%m-%d %H:%M:%S"), "layers": saved, "skipped": skipped}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    count = len([p for p in _scene_dir(stage).iterdir() if p.is_dir()])
    return {"ok": True, "scene_changed": False, "checkpoint": folder.name, "folder": str(folder),
            "layers": [{"file": s["display"], "role": s["role"], "unsaved": s["unsaved_at_checkpoint"]} for s in saved],
            "skipped": skipped,
            "note": (f"{count} checkpoints for this scene; old ones are never deleted automatically."
                     if count > KEEP_HINT else ""),
            "plain": f"Checkpoint '{folder.name}' holds {len(saved)} layer(s). Do the risky step; if it goes wrong, "
                     "call scene_checkpoint_restore (preview first)."}


def _manifests(stage: Any) -> list[tuple[Path, dict[str, Any]]]:
    folder = _scene_dir(stage)
    out = []
    if folder.is_dir():
        for item in sorted(folder.iterdir(), reverse=True):
            manifest = item / "manifest.json"
            if manifest.is_file():
                try:
                    out.append((item, json.loads(manifest.read_text(encoding="utf-8"))))
                except ValueError:
                    continue
    return out


def scene_checkpoint_list(stage: Any) -> dict[str, Any]:
    """Checkpoints of the open scene, newest first: name, time, scope, layers. Read-only."""
    rows = [{"checkpoint": path.name, "created": m.get("created"), "scope": m.get("scope"),
             "layers": [l["display"] for l in m.get("layers", [])]} for path, m in _manifests(stage)]
    return {"ok": True, "read_only": True, "scene": stage.GetRootLayer().GetDisplayName(), "checkpoints": rows,
            "plain": f"{len(rows)} checkpoint(s) for this scene." if rows else
                     "No checkpoint for this scene yet: scene_checkpoint(name='before optimizer')."}


def _diff_counts(old: str, new: str) -> tuple[int, int]:
    added = removed = 0
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return added, removed


def scene_checkpoint_restore(stage: Any, checkpoint: Any = None, dry_run: Any = True) -> dict[str, Any]:
    """Put a checkpoint back into the OPEN layers (default: the newest one): preview lists each layer that would
    change (+lines/-lines) and layers that changed but were not saved in the checkpoint (left alone);
    dry_run=False applies it in memory (the app shows the files as unsaved; save only after looking). Not one
    Ctrl+Z: to undo a restore, restore another checkpoint."""
    from pxr import Sdf

    found = _manifests(stage)
    if isinstance(checkpoint, str) and checkpoint.strip():
        found = [(p, m) for p, m in found if p.name == checkpoint.strip() or m.get("name") == checkpoint.strip()]
    if not found:
        return {"ok": False, "error": "No matching checkpoint for this scene (scene_checkpoint_list shows them)."}
    folder, manifest = found[0]
    if manifest.get("root") != stage.GetRootLayer().identifier:
        return {"ok": False, "error": "That checkpoint belongs to another scene file."}
    open_layers = {layer.identifier: layer for layer in stage.GetUsedLayers(includeClipLayers=False)}
    plan, missing = [], []
    for entry in manifest.get("layers", []):
        layer = open_layers.get(entry["identifier"]) or Sdf.Layer.Find(entry["identifier"])
        if layer is None:
            missing.append(entry["display"])
            continue
        text = (folder / entry["file"]).read_text(encoding="utf-8")
        current = layer.ExportToString()
        if current == text:
            continue
        added, removed = _diff_counts(current, text)
        plan.append({"layer": layer, "text": text, "row": {"file": entry["display"], "role": entry["role"],
                                                           "lines_back": added, "lines_dropped": removed}})
    covered = {entry["identifier"] for entry in manifest.get("layers", [])}
    outside = [l.GetDisplayName() for i, l in open_layers.items()
               if i not in covered and l.dirty and not l.anonymous]
    rows = [p["row"] for p in plan]
    base = {"ok": True, "checkpoint": folder.name, "created": manifest.get("created"), "changes": rows,
            "not_open_now": missing, "changed_but_not_in_checkpoint": outside}
    if not plan:
        return base | {"dry_run": dry_run is not False, "written": False,
                       "plain": "The open layers already match this checkpoint: nothing to restore."}
    if dry_run is not False:
        return base | {"dry_run": True, "written": False,
                       "plain": f"Would put back {len(plan)} layer(s): " + ", ".join(
                           f"{r['file']} (+{r['lines_back']}/-{r['lines_dropped']} lines)" for r in rows) +
                       ". Call again with dry_run=False to apply (in memory, not saved)."}
    with Sdf.ChangeBlock():
        for item in plan:
            item["layer"].ImportFromString(item["text"])
    return base | {"dry_run": False, "written": True, "saved_to_disk": False,
                   "plain": f"Restored {len(plan)} layer(s) in memory. Look at the scene; save (Ctrl+S) only if it "
                            "is right." + (f" Not touched (changed outside the checkpoint): {', '.join(outside)}."
                                           if outside else "")}
