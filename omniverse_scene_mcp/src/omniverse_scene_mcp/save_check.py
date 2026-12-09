"""save_check: before Ctrl+S, which files would a save really write, and does each one truly differ from disk?

Seen live: Composer marks nova_master.usd (the 17 MB CAD master, referenced through a payload) as changed just by
opening it, and a careless save would rewrite that master. This lists every changed (dirty) layer the open scene
uses, says what role it plays (the scene file, a sublayer, a referenced/payloaded asset, the session layer) and, for
files up to COMPARE_LIMIT_MB, compares the open content with the saved file line by line, so "marked changed but
identical" is told apart from real edits. Read-only: nothing is saved or changed.
"""

from __future__ import annotations

import difflib
import os
import re
from typing import Any

COMPARE_LIMIT_MB = 8.0
MAX_LISTED = 30
MAX_DIFF_LINES = 12
# Lines Composer rewrites by itself (seen live 2026-12-02: opening nova_opt.usda changed the render resolution
# 671x272 -> 1331x537, the viewport size), so the file counts as changed although the user edited nothing.
_APP_OWN = re.compile(r"resolution|cameraSettings|renderSettings|OmniverseKit_|boundCamera|omni_layer")


def _roles(stage: Any) -> dict[str, str]:
    """identifier -> 'scene file' / 'sublayer' / 'session layer' for the scene's own layer stack."""
    root = stage.GetRootLayer()
    roles = {layer.identifier: "sublayer" for layer in stage.GetLayerStack(includeSessionLayers=False)}
    roles[root.identifier] = "scene file"
    session = stage.GetSessionLayer()
    if session is not None:
        roles[session.identifier] = "session layer"
    return roles


def _compare(layer: Any) -> dict[str, Any]:
    """Line diff of the open layer against its saved file (both as .usda text)."""
    from pxr import Sdf

    path = layer.realPath
    if not path or not os.path.isfile(path):
        return {"compared": False, "why": "no saved file yet (a save would create it)"}
    size_mb = os.path.getsize(path) / 1e6
    if size_mb > COMPARE_LIMIT_MB:
        return {"compared": False, "why": f"{size_mb:.1f} MB on disk: too big to compare here"}
    saved = Sdf.Layer.OpenAsAnonymous(path)
    if saved is None:
        return {"compared": False, "why": "the saved file could not be opened"}
    before = saved.ExportToString().splitlines()
    after = layer.ExportToString().splitlines()
    # Skip the header comment block: it differs only in "doc"/creator lines Composer rewrites.
    diff = [line for line in difflib.unified_diff(before, after, lineterm="", n=0)
            if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    app_only = bool(diff) and all(_APP_OWN.search(line) for line in diff)
    return {"compared": True, "identical": not diff, "changed_lines": len(diff), "diff": diff[:MAX_DIFF_LINES],
            "app_settings_only": app_only}


def save_check(stage: Any) -> dict[str, Any]:
    """Read-only: every changed (dirty) layer the open scene uses, its role, and whether its content really differs
    from the saved file. Run it before Ctrl+S: a referenced/payloaded asset (a CAD master, a machine file) that is
    'changed' but identical needs no save; one with real changes means a save would rewrite that asset."""
    roles = _roles(stage)
    rows, warnings = [], []
    for layer in stage.GetUsedLayers():
        if not layer.dirty or layer.anonymous and roles.get(layer.identifier) != "scene file":
            continue
        role = roles.get(layer.identifier, "referenced/payloaded asset")
        row: dict[str, Any] = {"file": layer.GetDisplayName(), "path": layer.realPath or layer.identifier, "role": role}
        if role == "session layer":
            row["note"] = "Never saved with the scene (viewport/UI state lives here)."
        else:
            try:
                row.update(_compare(layer))
            except Exception as exc:  # noqa: BLE001 - one unreadable layer must not hide the others
                row.update(compared=False, why=f"compare failed: {type(exc).__name__}: {exc}")
        if row.get("app_settings_only"):
            row["note"] = ("Only Composer's own viewport/render settings changed (e.g. the resolution = your viewport "
                           "size); you edited nothing here. Saving is harmless but not needed.")
        if role == "referenced/payloaded asset" and not row.get("app_settings_only"):
            if row.get("identical"):
                row["note"] = "Marked changed, but identical to the saved file: nothing to save here."
            else:
                row["note"] = "A save would REWRITE this asset file, not only your scene."
                warnings.append(f"{row['file']} is an asset brought in by a reference/payload and has "
                                f"{'real changes' if row.get('compared') else 'changes that were not compared'}: "
                                "a save rewrites it. If you did not mean to edit the asset, do not save it "
                                "(or make a .bak copy first).")
        rows.append(row)
        if len(rows) >= MAX_LISTED:
            break
    real = [row for row in rows if row["role"] != "session layer" and not row.get("identical")
            and not row.get("app_settings_only")]
    plain = ("Nothing to save: no file has real changes." if not real else
             f"A save would write {len(real)} file(s): " + ", ".join(row["file"] for row in real[:6]) + ".")
    if warnings:
        plain += " Careful: " + warnings[0]
    return {"ok": True, "read_only": True, "changed_layers": rows, "files_with_real_changes": len(real),
            "warnings": warnings, "plain": plain,
            "how_to_read": "role 'scene file'/'sublayer' = your own files; 'referenced/payloaded asset' = another "
                           "file your scene points to. identical=True means 'marked changed' only."}


# Steps that Ctrl+Z cannot (fully) take back, with what was seen live in this workspace.
RISKY_STEPS: dict[str, str] = {
    "scene optimizer": ("Seen 2026-11-29 on nova_opt.usda: Ctrl+Z did NOT undo it; it merged 212 instances into "
                        "101 merged meshes and also merged Composer's /Environment/ground. The way back was reopening "
                        "the file without saving."),
    "asset validator fix": ("Seen 2026-11-27: KindChecker 'Fix Selected' wrote kinds INTO the payloaded DRS40L.usd "
                            "(another file than the one open). Check which file it writes (kind_check) first."),
    "collect": "Collect copies files to a new folder; the copies stay even after Ctrl+Z.",
    "convert": "CAD/asset converters write new files on disk; Ctrl+Z does not delete them.",
}


def risky_step_check(stage: Any, step: str = "scene optimizer") -> dict[str, Any]:
    """Read-only pre-flight before a step Ctrl+Z cannot take back (Scene Optimizer, Asset Validator 'Fix', Collect,
    converters): is every file saved, so 'reopen without saving' is a full way back? Lists the unsaved files and gives
    the exact way back. step: 'scene optimizer', 'asset validator fix', 'collect', 'convert' or any text."""
    key = " ".join(str(step or "").lower().split())
    known = next((text for name, text in RISKY_STEPS.items() if name in key or key in name), None) if key else None
    check = save_check(stage)
    root = stage.GetRootLayer()
    unsaved = [row["file"] for row in check["changed_layers"]
               if row["role"] in ("scene file", "sublayer") and not row.get("identical")
               and not row.get("app_settings_only")]
    never_saved = bool(root.anonymous)
    ready = not unsaved and not never_saved
    if never_saved:
        first = "The scene was never saved: save it to a file first, or there is no way back."
    elif unsaved:
        first = (f"Save first ({', '.join(unsaved[:5])} have unsaved changes), or make a checkpoint "
                 "(scene_savepoint keeps unsaved changes too): reopening only restores what is on disk.")
    else:
        first = "Everything is saved: you can go ahead."
    way_back = (f"If the result is wrong: File > Open {root.GetDisplayName()} again and answer 'Don't Save' (or close "
                "the scene without saving). Do NOT press Ctrl+S after the step until you have checked the result.")
    return {"ok": True, "read_only": True, "step": step, "ready": ready, "unsaved_files": unsaved,
            "do_this_first": first, "way_back": way_back, "seen_before": known,
            "asset_warnings": check["warnings"],
            "plain": first + (" " + known if known else "") + " " + way_back}


PREFLIGHT_LIMIT_MB = 40.0


def save_preflight(stage: Any, limit: Any = 12) -> dict[str, Any]:
    """Read-only, before Ctrl+S: for every changed file the open scene uses, EXACTLY what a save would write, in
    plain sentences (spec by spec against the file on disk: 'Ball radius was 30, now 90', 'new prim /World/Lamp',
    'material binding now Carpaint_02'), so you save on purpose. Flags a save that would rewrite a referenced asset
    (a CAD master, a machine file), changes that are only the app's own view, and files that are marked changed but
    identical. limit = sentences shown per file (3-60)."""
    from .file_diff import diff_layers

    try:
        count = max(3, min(int(limit), 60))
    except (TypeError, ValueError):
        count = 12
    roles = _roles(stage)
    files, warnings = [], []
    for layer in stage.GetUsedLayers():
        role = roles.get(layer.identifier, "referenced/payloaded asset")
        if not layer.dirty or role == "session layer":
            continue
        if layer.anonymous:
            if role == "scene file":
                files.append({"file": "(new scene, never saved)", "role": role, "verdict": "needs Save As",
                              "plain": "This scene has no file yet: Ctrl+S asks for a name (Save As) and writes "
                                       "everything in it."})
            continue
        row: dict[str, Any] = {"file": layer.GetDisplayName(), "path": layer.realPath, "role": role}
        path = layer.realPath
        if not path or not os.path.isfile(path):
            row.update(verdict="new file", plain="Not on disk yet: a save creates it.")
            files.append(row)
            continue
        size_mb = os.path.getsize(path) / 1e6
        if size_mb > PREFLIGHT_LIMIT_MB:
            row.update(verdict="not compared", plain=f"{size_mb:.0f} MB on disk: too big to compare here.")
            if role == "referenced/payloaded asset":
                warnings.append(f"{row['file']} ({size_mb:.0f} MB) is an asset your scene points to and is marked "
                                "changed: a save would REWRITE it. Usually you did not mean to edit it.")
            files.append(row)
            continue
        try:
            from pxr import Sdf

            saved = Sdf.Layer.OpenAsAnonymous(path)
            diff = diff_layers(saved, layer, None, count)
        except Exception as exc:  # noqa: BLE001 - read-only; one unreadable file must not hide the others
            row.update(verdict="not compared", plain=f"compare failed: {type(exc).__name__}: {exc}"[:300])
            files.append(row)
            continue
        real, app_view = diff["real_changes"], diff["app_view_lines"]
        if not real and not app_view:
            row.update(verdict="identical", plain="Marked changed, but USD sees no difference: nothing new to save.")
        elif not real:
            row.update(verdict="app view only",
                       plain="Only the app's own camera/viewport settings changed: you edited nothing here.")
        else:
            row.update(verdict="real changes", plain=diff["plain"],
                       changes=[change["plain"] for change in diff["changes"] if change["change"] != "app_view"],
                       more=max(0, diff["total"] - diff["shown"]))
            if role == "referenced/payloaded asset":
                warnings.append(f"{row['file']} is an asset brought in by a reference/payload: a save would write "
                                f"{real} change(s) INTO that asset file. If you meant to change only your scene, put "
                                "the change in your own layer instead (an over), or make a .bak copy first.")
        files.append(row)
        if len(files) >= MAX_LISTED:
            break
    writes = [row for row in files if row.get("verdict") in ("real changes", "new file", "needs Save As")]
    if not files:
        plain = "Nothing is marked changed: Ctrl+S has nothing to write."
    elif not writes:
        plain = "No real changes: files are only marked changed (or hold the app's own view). Saving is not needed."
    else:
        def said(row: dict[str, Any]) -> str:
            changes = row.get("changes") or []
            if changes and len(changes) <= 2 and not row.get("more"):
                return f"{row['file']}: " + " ".join(changes)
            return f"{row['file']} ({row['plain'].rstrip('.')})"

        plain = "A save would write: " + "; ".join(said(row).rstrip(".") for row in writes[:5]) + "."
    if warnings:
        plain += " CAREFUL: " + warnings[0]
    return {"ok": True, "read_only": True, "files": files, "files_that_would_change": len(writes),
            "warnings": warnings, "plain": plain,
            "next_step": ("Make a .bak copy of the asset (or move your edit into your own layer) before saving."
                          if warnings else "If every sentence is what you meant, save (Ctrl+S)." if writes else
                          "Nothing to do."),
            "how_to_read": "role 'scene file'/'sublayer' = your own files; 'referenced/payloaded asset' = another "
                           "file your scene points to. Each sentence = one spec that differs from the file on disk."}
