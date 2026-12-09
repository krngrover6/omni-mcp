"""Let the assistant do the app's own clicks: menus, actions, windows, buttons, opening a scene, extensions.

Why (2026-12-02): the user studies in one chat while Claude checks tools live in another; every "click Window >
Browsers > Materials" or "open nova_opt.usda" needed the user. These functions run INSIDE Kit (USD Composer / Isaac
Sim) on its main thread, next to kit_bridge.py. Every omni module is imported lazily, so this module imports fine
without Kit (then each Kit function says so).

Safety:
  - Every action that does something has dry_run=True by default: the preview says exactly what would be pressed.
  - ui_click refuses ambiguous targets (lists the candidates) and "risky" ones (save, delete, quit, optimize, fix,
    collect, ...) unless allow_risky=True; quitting the app is always refused.
  - scene_open refuses while the open scene has real unsaved changes (save_check) unless discard_unsaved=True, because
    it opens through the low-level UsdContext.open_stage, which does NOT show Composer's "save changes?" prompt.
  - extension_toggle only switches extensions already on this computer (never downloads) and refuses to turn off an
    extension that other enabled extensions need.
  - viewport_visible_prims is pure pxr and read-only (also runs on a saved file).
"""

from __future__ import annotations

import importlib
import math
import os
import re
import time
from typing import Any

MAX_LIST = 60
MAX_WIDGETS = 20000  # widgets visited per button search (a big Composer layout has a few thousand)
MAX_MENU_DEPTH = 8
USD_SUFFIXES = (".usd", ".usda", ".usdc", ".usdz")
_RISKY = re.compile(
    r"\b(save|delete|remove|clear|discard|revert|reload|overwrite|optimi[sz]e|optimizer|fix|collect|publish|export|"
    r"import|replace|reset|bake|merge|flatten|convert|install|uninstall|update|log ?out|log ?in|sign|new|close|"
    r"open|run|execute|apply|commit|upload|purge|wipe|kill|restart|shutdown)\b", re.I)
_NEVER = re.compile(r"\b(quit|exit)\b", re.I)
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_LAST_CLICK: dict[str, Any] = {}
_OPEN_STATE: dict[str, Any] = {}


# ------------------------------------------------------------------------------------------------ helpers


def _kit(name: str) -> Any:
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 - not inside Kit, or the extension failed to load
        return None


def _not_kit(what: str) -> dict[str, Any]:
    return {"ok": False, "message": f"Kit not available: {what} runs inside USD Composer / Isaac Sim (needs the live "
                                    "bridge; after updating the MCP, reload the bridge in the app)."}


def _compact(text: Any) -> str:
    return _NOT_ALNUM.sub("", str(text or "").lower())


def _clean(text: Any) -> str:
    """Menu text without Kit's icon glyphs (private-use characters) and extra spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^\x20-\x7E]+", " ", str(text or ""))).strip()


def _prop(obj: Any, name: str) -> Any:
    value = getattr(obj, name, None)
    if callable(value):
        try:
            value = value()
        except Exception:  # noqa: BLE001
            return None
    return value


def _risk(*texts: Any) -> str | None:
    joined = " ".join(str(t) for t in texts if t)
    if _NEVER.search(joined):
        return "never"
    words = _RISKY.findall(joined.replace("_", " ").replace(".", " "))
    return words[0].lower() if words else None


def _score(query: str, *texts: Any) -> int:
    """3 = exact (spacing/case ignored), 2 = the end of a path matches, 1 = contains, 0 = no match."""
    q = _compact(query)
    if not q:
        return 1
    best = 0
    for text in texts:
        t = _compact(text)
        if not t:
            continue
        if t == q:
            return 3
        if t.endswith(q) and len(q) >= 3:
            best = max(best, 2)
        elif q in t:
            best = max(best, 1)
    return best


def _later(fn: Any, label: str) -> None:
    """Run fn one frame later, like Kit's own menus do (omni.ui can crash when a callback builds UI immediately)."""
    import asyncio

    app = _kit("omni.kit.app").get_app()
    _LAST_CLICK.clear()
    _LAST_CLICK.update(target=label, status="scheduled", at=time.strftime("%H:%M:%S"))

    async def run() -> None:
        await app.next_update_async()
        try:
            fn()
            _LAST_CLICK.update(status="done")
        except Exception as exc:  # noqa: BLE001 - report the app's own error back to the caller
            _LAST_CLICK.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:400])

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.get_event_loop()  # Kit main-thread callback, outside a coroutine
    loop.create_task(run())


# ------------------------------------------------------------------------------------------------ UI targets


def _menu_targets() -> list[dict[str, Any]]:
    utils = _kit("omni.kit.menu.utils")
    merged = _prop(utils, "get_merged_menus") if utils else None
    if not isinstance(merged, dict):
        return []
    found: list[dict[str, Any]] = []

    def name_of(item: Any) -> str:
        fn = getattr(item, "name_fn", None)
        if callable(fn):
            try:
                return _clean(fn())
            except Exception:  # noqa: BLE001
                pass
        return _clean(getattr(item, "name", ""))

    def flag(item: Any, fn_name: str, value_name: str, default: bool) -> bool:
        fn = getattr(item, fn_name, None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:  # noqa: BLE001
                return default
        value = getattr(item, value_name, default)
        return default if value is None else bool(value)

    def walk(key: str, trail: list[str], depth: int) -> None:
        for item in (merged.get(key) or {}).get("items", []):
            name = name_of(item)
            if not name or not flag(item, "show_fn", "_never_", True):
                continue
            path = trail + [name]
            sub = getattr(item, "sub_menu", None)
            if isinstance(sub, str) and sub in merged and depth < MAX_MENU_DEPTH:
                walk(sub, path, depth + 1)
                continue
            action = getattr(item, "onclick_action", None)
            onclick = getattr(item, "onclick_fn", None)
            if not action and not callable(onclick):
                continue
            entry = {"kind": "menu", "label": " > ".join(path), "enabled": flag(item, "enable_fn", "enabled", True),
                     "_item": item}
            if getattr(item, "ticked", False):
                entry["ticked"] = flag(item, "ticked_fn", "ticked_value", False)
            if action:
                entry["action"] = [a for a in action if not str(a).startswith("@MenuActionControl")]
            found.append(entry)

    for key, block in merged.items():
        if isinstance(block, dict) and not block.get("sub_menu"):
            walk(key, [_clean(block.get("prefix_name") or key)], 0)
    return found


def _action_targets() -> list[dict[str, Any]]:
    core = _kit("omni.kit.actions.core")
    registry = _prop(core, "get_action_registry") if core else None
    found = []
    for action in (_prop(registry, "get_all_actions") or []) if registry else []:
        ext, ident = _prop(action, "extension_id"), _prop(action, "id")
        if not ext or not ident:
            continue
        found.append({"kind": "action", "label": _clean(_prop(action, "display_name")) or ident,
                      "action": [ext, ident], "description": _clean(_prop(action, "description"))[:160]})
    return found


def _windows(ui: Any) -> list[Any]:
    try:
        return list(ui.Workspace.get_windows())
    except Exception:  # noqa: BLE001
        return []


def _window_targets(ui: Any) -> list[dict[str, Any]]:
    rows = []
    for window in _windows(ui):
        title = _prop(window, "title")
        if title and title not in ("DockSpace", "MainWindow"):
            rows.append({"kind": "window", "label": title, "visible": bool(_prop(window, "visible"))})
    return rows


def _button_targets(ui: Any) -> list[dict[str, Any]]:
    found, total = [], 0
    for window in _windows(ui):
        if not _prop(window, "visible") or total >= MAX_WIDGETS * 3:
            continue
        title = _prop(window, "title") or "?"
        stack = [getattr(window, "frame", None)]
        seen = 0  # a budget PER window: one huge panel must not hide the buttons of windows listed after it
        while stack and seen < MAX_WIDGETS // 4:
            widget = stack.pop()
            if widget is None:
                continue
            seen += 1
            total += 1
            if not _prop(widget, "visible"):
                continue
            if isinstance(widget, ui.Button):
                text = _clean(_prop(widget, "text"))
                tip = _clean(_prop(widget, "tooltip"))
                name = _clean(_prop(widget, "name"))
                ident = _clean(_prop(widget, "identifier"))
                label = text or tip or ident or name
                if label and _prop(widget, "has_clicked_fn"):
                    found.append({"kind": "button", "label": f"{title} > {label}", "window": title, "text": text,
                                  "tooltip": tip, "enabled": bool(_prop(widget, "enabled")), "_widget": widget,
                                  "_names": [label, text, tip, name, ident]})
            try:
                stack.extend(ui.Inspector.get_children(widget))
            except Exception:  # noqa: BLE001
                pass
    return found


def _collect(ui: Any, kind: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if kind in ("all", "auto", "menu"):
        rows += _menu_targets()
    if kind in ("all", "auto", "window"):
        rows += _window_targets(ui)
    if kind in ("all", "auto", "action"):
        rows += _action_targets()
    if kind in ("all", "auto", "button"):
        rows += _button_targets(ui)
    return rows


def _public(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if not k.startswith("_") and v not in ("", None)}
    risk = _risk(row["label"], *(row.get("action") or []))
    if risk:
        out["risky"] = risk
    return out


def _match(rows: list[dict[str, Any]], query: str) -> list[tuple[int, dict[str, Any]]]:
    query = query.replace(">", " ").replace("/", " ")
    scored = []
    for row in rows:
        names = [row["label"], *(row.get("_names") or [])]
        if row["kind"] == "action":
            names.append(row["action"][1])
        score = _score(query, *names)
        if score:
            scored.append((score, row))
    scored.sort(key=lambda pair: -pair[0])
    return scored


_KINDS = ("all", "menu", "window", "action", "button")


def ui_targets(query: str = "", kind: str = "all", limit: int = 30) -> dict[str, Any]:
    """Read-only: what ui_click can press in the open app: menu items (full path like 'Window > Browsers >
    Materials', with ticked/enabled state), windows (visible or not), Kit actions and visible buttons. query filters
    (spacing/case ignored). Also returns the result of the last ui_click."""
    ui = _kit("omni.ui")
    if ui is None:
        return _not_kit("ui_targets")
    if kind not in _KINDS:
        return {"ok": False, "error": f"kind must be one of {', '.join(_KINDS)}"}
    limit = max(1, min(int(limit), MAX_LIST))
    rows = _collect(ui, kind)
    hits = [row for _, row in _match(rows, query)] if query else rows
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {"ok": True, "read_only": True, "query": query, "found": len(hits), "counts": counts,
            "targets": [_public(row) for row in hits[:limit]], "last_click": dict(_LAST_CLICK) or None,
            "how_to_use": "ui_click(target='<label>') previews; dry_run=False presses it. kind= narrows the search."}


def ui_click(target: str, kind: str = "auto", allow_risky: bool = False, dry_run: bool = True) -> dict[str, Any]:
    """Press a menu item ('Window > Browsers > Materials'), open/focus a window by title, run a Kit action
    ('ext.id action_id' or its name) or press a visible button, like a user click. Preview first (dry_run=True);
    ambiguous targets list the candidates; save/delete/optimize/fix/... need allow_risky=True; quit is never
    pressed. It runs one frame later like Kit's own menus: check the result with ui_targets (last_click)."""
    ui = _kit("omni.ui")
    if ui is None:
        return _not_kit("ui_click")
    if not isinstance(target, str) or not target.strip():
        return {"ok": False, "error": "target is required, e.g. 'Window > Browsers > Materials'"}
    if kind not in _KINDS + ("auto",):
        return {"ok": False, "error": f"kind must be auto or one of {', '.join(_KINDS)}"}
    scored = _match(_collect(ui, kind), target.strip())
    if not scored:
        return {"ok": False, "written": False, "error": f"Nothing called {target!r} found.",
                "hint": "ui_targets(query=...) lists what can be pressed (menus, windows, actions, buttons)."}
    top = scored[0][0]
    best = [row for score, row in scored if score == top]
    # The same thing reachable twice (a menu item and the action it runs) is one target: keep the menu item.
    menu_actions = {tuple(row["action"]) for row in best if row["kind"] == "menu" and row.get("action")}
    best = [row for row in best if not (row["kind"] == "action" and tuple(row["action"]) in menu_actions)]
    if len(best) > 1:
        return {"ok": False, "written": False, "ambiguous": True,
                "error": f"{len(best)} things match {target!r}: name one exactly (full menu path) or set kind=.",
                "candidates": [_public(row) for row in best[:15]]}
    row = best[0]
    preview = _public(row)
    risk = preview.get("risky")
    if risk == "never":
        return {"ok": False, "written": False, "refused": True, "target": preview,
                "error": "Quitting the app is never pressed by a tool: ask the user to do it."}
    if risk and not allow_risky:
        return {"ok": False, "written": False, "refused": True, "target": preview,
                "error": f"'{row['label']}' looks risky ({risk}): ask the user first, then repeat with allow_risky=True."}
    if row.get("enabled") is False:
        return {"ok": False, "written": False, "target": preview, "error": "That item is greyed out (disabled) now."}
    if dry_run:
        return {"ok": True, "dry_run": True, "written": False, "target": preview,
                "note": "Preview only: repeat with dry_run=False to press it."}
    if row["kind"] == "window":
        def press() -> None:
            ui.Workspace.show_window(row["label"], True)
            window = ui.Workspace.get_window(row["label"])
            if window is not None and hasattr(window, "focus"):
                window.focus()
    elif row["kind"] == "button":
        press = row["_widget"].call_clicked_fn
    elif row.get("action"):
        core = _kit("omni.kit.actions.core")
        if core is None:
            return {"ok": False, "written": False, "error": "omni.kit.actions.core is not loaded"}
        parts = row["action"]
        def press() -> None:
            core.execute_action(*parts)
    else:
        press = row["_item"].onclick_fn
    _later(press, row["label"])
    return {"ok": True, "dry_run": False, "written": True, "pressed": preview, "status": "scheduled",
            "note": "Pressed one frame later (like a real click). ui_targets shows last_click (done / failed + error)."}


# ------------------------------------------------------------------------------------------------ viewport


def viewport_visible_prims(stage: Any, camera_path: str, limit: int = 25, max_checked: int = 3000) -> dict[str, Any]:
    """Read-only, pure pxr: which prims the camera sees (bounding box inside its view frustum, visible, not
    guide), biggest on screen first, with distance in metres. Works on a saved file too (scene_file=)."""
    from pxr import Gf, Usd, UsdGeom

    prim = stage.GetPrimAtPath(camera_path) if isinstance(camera_path, str) and camera_path.startswith("/") else None
    if not prim or not prim.IsA(UsdGeom.Camera):
        return {"ok": False, "error": f"No camera at {camera_path!r}"}
    time_code = Usd.TimeCode.Default()
    gf_camera = UsdGeom.Camera(prim).GetCamera(time_code)
    frustum = gf_camera.frustum
    eye = frustum.GetPosition()
    mpu = float(UsdGeom.GetStageMetersPerUnit(stage))
    cache = UsdGeom.BBoxCache(time_code, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render], useExtentsHint=True)
    seen, checked, stack = [], 0, list(reversed(stage.GetPseudoRoot().GetChildren()))
    lights: list[dict[str, Any]] = []
    helpers: list[dict[str, Any]] = []
    while stack and checked < max_checked:
        current = stack.pop()
        checked += 1
        if current.GetTypeName() in ("Material", "Shader", "NodeGraph", "GeomSubset", "RenderSettings"):
            continue
        if current.IsA(UsdGeom.Camera) or not current.IsA(UsdGeom.Imageable):
            if not current.IsA(UsdGeom.Imageable) and current.GetChildren():  # Scope/typeless groups still nest
                stack.extend(reversed(current.GetChildren()))
            continue
        imageable = UsdGeom.Imageable(current)
        if imageable.ComputeVisibility(time_code) == UsdGeom.Tokens.invisible:
            continue
        if imageable.ComputePurpose() in (UsdGeom.Tokens.guide, UsdGeom.Tokens.proxy):
            continue
        light = _is_light(current)
        helper = not light and _is_helper(current)
        box = cache.ComputeWorldBound(current)
        aligned = box.ComputeAlignedRange()
        if light or helper:
            # Lights and helper volumes are not objects you see in the picture: list them apart, never descend.
            if aligned.IsEmpty() or frustum.Intersects(box):  # dome/distant lights have no box: they light all
                (lights if light else helpers).append(
                    {"path": str(current.GetPath()), "type": current.GetTypeName() or "(none)"})
            continue
        if aligned.IsEmpty():
            if current.IsA(UsdGeom.Boundable):
                continue
            stack.extend(reversed(current.GetChildren()))
            continue
        if not frustum.Intersects(box):
            continue
        children = [c for c in current.GetChildren() if c.IsA(UsdGeom.Imageable)]
        kind = Usd.ModelAPI(current).GetKind()
        if current.IsA(UsdGeom.Gprim) or not children or kind in ("component", "subcomponent") or current.IsInstance():
            centre = aligned.GetMidpoint()
            size = aligned.GetSize().GetLength()
            distance = max((Gf.Vec3d(centre) - eye).GetLength(), 1e-9)
            seen.append({"path": str(current.GetPath()), "type": current.GetTypeName() or "(none)",
                         "distance_m": round(distance * mpu, 2), "size_m": round(size * mpu, 2),
                         "screen_weight": round(size / distance, 3)})
        else:
            stack.extend(reversed(children))
    seen.sort(key=lambda row: -row["screen_weight"])
    direction = frustum.ComputeViewDirection()
    return {"ok": True, "read_only": True, "camera": camera_path, "camera_position_m": [round(v * mpu, 3) for v in eye],
            "looking_toward": [round(v, 3) for v in direction], "visible_count": len(seen),
            "visible": seen[:max(1, min(int(limit), MAX_LIST))], "checked_prims": checked,
            "lights_in_view": lights[:20], "helpers_in_view": len(helpers),
            "helper_examples": [row["path"] for row in helpers[:5]], "complete": not stack,
            "note": "Bounding boxes in the camera's view (not pixel-exact: something hidden behind a wall still counts). "
                    "Lights and helper volumes (NavMesh, physics/trigger volumes) are listed apart, not as objects."}


def _is_light(prim: Any) -> bool:
    from pxr import UsdLux

    if prim.HasAPI(UsdLux.LightAPI):
        return True
    return any(prim.IsA(getattr(UsdLux, name)) for name in ("BoundableLightBase", "NonboundableLightBase")
               if hasattr(UsdLux, name))


def _is_helper(prim: Any) -> bool:
    """Invisible-in-render helper shapes: NavMesh data and *Volume types other than UsdVol's real 'Volume'."""
    type_name = prim.GetTypeName()
    if type_name.endswith("Volume") and type_name != "Volume":
        return True
    return any("navmesh" in part.lower() for part in str(prim.GetPath()).split("/"))


def viewport_view_info(limit: int = 25) -> dict[str, Any]:
    """Read-only, live: the active viewport's camera, resolution, render mode, selection and the prims it sees
    (viewport_visible_prims). viewport_look combines it with a screenshot."""
    utility, usd = _kit("omni.kit.viewport.utility"), _kit("omni.usd")
    if utility is None or usd is None:
        return _not_kit("viewport_view_info")
    viewport = utility.get_active_viewport()
    if viewport is None:
        return {"ok": False, "error": "No active viewport (is a Viewport window open?)"}
    context = usd.get_context()
    stage = context.get_stage()
    if stage is None:
        return {"ok": False, "error": "No open stage"}
    camera = str(_prop(viewport, "camera_path") or "")
    result = viewport_visible_prims(stage, camera, limit=limit) if camera else {"ok": False, "error": "no camera"}
    try:
        selection = list(context.get_selection().get_selected_prim_paths())
    except Exception:  # noqa: BLE001
        selection = []
    result.update(stage=context.get_stage_url(), selected=selection[:20],
                  resolution=list(_prop(viewport, "resolution") or []) or None,
                  render_mode=str(_prop(viewport, "render_mode") or "") or None)
    return result


# ------------------------------------------------------------------------------------------------ open a scene


def scene_open(path: str, discard_unsaved: bool = False, dry_run: bool = True, undo_stack: Any = None) -> dict[str, Any]:
    """Open a saved USD file in the live app (like File > Open). Refuses while the open scene has real unsaved
    changes (save_check) unless discard_unsaved=True: this route shows no 'save changes?' prompt. Preview first;
    then check scene_open_status / scene_summary."""
    usd = _kit("omni.usd")
    if usd is None:
        return _not_kit("scene_open")
    if not isinstance(path, str) or not os.path.isabs(path.strip()):
        return {"ok": False, "error": "path must be an absolute file path"}
    path = os.path.normpath(path.strip())
    if not path.lower().endswith(USD_SUFFIXES):
        return {"ok": False, "error": f"Not a USD file ({', '.join(USD_SUFFIXES)})"}
    if not os.path.isfile(path):
        return {"ok": False, "error": f"File not found: {path}"}
    context = usd.get_context()
    stage = context.get_stage()
    current = context.get_stage_url() if stage is not None else None
    unsaved: list[str] = []
    if stage is not None:
        from .save_check import save_check

        report = save_check(stage)
        unsaved = [row["file"] for row in report.get("changed_layers", [])
                   if row["role"] != "session layer" and not row.get("identical") and not row.get("app_settings_only")]
    plan = {"open": path, "currently_open": current, "unsaved_files": unsaved,
            "size_mb": round(os.path.getsize(path) / 1e6, 2)}
    if unsaved and not discard_unsaved:
        return {"ok": False, "written": False, "refused": True, "plan": plan,
                "error": f"The open scene has unsaved changes in {', '.join(unsaved[:5])}: opening another file "
                         "would throw them away. Ask the user to save (or say they may be lost), then repeat with "
                         "discard_unsaved=True."}
    if dry_run:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan,
                "note": "Preview only: dry_run=False opens it (big files take a while)."}
    _OPEN_STATE.clear()
    _OPEN_STATE.update(path=path, status="opening", started=time.strftime("%H:%M:%S"))
    started = time.perf_counter()

    def finished(ok: bool, error: str) -> None:
        _OPEN_STATE.update(status="opened" if ok else "failed", finished=time.strftime("%H:%M:%S"),
                           seconds=round(time.perf_counter() - started, 2))
        if not ok:
            _OPEN_STATE["error"] = str(error)[:400]

    if undo_stack is not None and hasattr(undo_stack, "clear"):
        undo_stack.clear()  # undo entries of the old scene must never be replayed on the new one
    context.open_stage(path, finished)
    return {"ok": True, "dry_run": False, "written": True, "status": "opening", "plan": plan,
            "note": "Opening started. scene_open_status says opened/failed; nothing was saved. The MCP undo list was "
                    "cleared (it belonged to the old scene)."}


def scene_open_status() -> dict[str, Any]:
    """Read-only: the last scene_open (opening / opened / failed) and the stage that is open now."""
    usd = _kit("omni.usd")
    if usd is None:
        return _not_kit("scene_open_status")
    context = usd.get_context()
    return {"ok": True, "read_only": True, "last_open": dict(_OPEN_STATE) or None,
            "open_now": context.get_stage_url() if context.get_stage() is not None else None}


# ------------------------------------------------------------------------------------------------ extensions


def _manager() -> Any:
    app = _kit("omni.kit.app")
    return app.get_app().get_extension_manager() if app else None


def _ext_rows(manager: Any) -> list[dict[str, Any]]:
    rows = []
    for ext in manager.get_extensions() or []:
        rows.append({"name": ext.get("name"), "id": ext.get("id"), "version": ext.get("version"),
                     "enabled": bool(ext.get("enabled")), "title": ext.get("title") or ""})
    return rows


def _dependents(manager: Any, name: str, rows: list[dict[str, Any]]) -> list[str]:
    users = []
    for row in rows:
        if not row["enabled"] or row["name"] == name:
            continue
        try:
            info = manager.get_extension_dict(row["id"])
            info = info.get_dict() if hasattr(info, "get_dict") else dict(info or {})
            deps = info.get("dependencies") or {}
        except Exception:  # noqa: BLE001
            continue
        if name in (deps or {}):
            users.append(row["name"])
    return users


def extension_find(query: str = "", limit: int = 20) -> dict[str, Any]:
    """Read-only: extensions installed on this computer whose name/title matches query, with enabled state and
    version (what extension_toggle can switch)."""
    manager = _manager()
    if manager is None:
        return _not_kit("extension_find")
    rows = _ext_rows(manager)
    hits = [row for row in rows if not query or _score(query, row["name"], row["title"])]
    hits.sort(key=lambda row: (-_score(query, row["name"], row["title"]), row["name"] or ""))
    return {"ok": True, "read_only": True, "found": len(hits), "installed": len(rows),
            "extensions": hits[:max(1, min(int(limit), MAX_LIST))]}


def extension_toggle(name: str, enabled: bool = True, dry_run: bool = True) -> dict[str, Any]:
    """Turn an extension that is ALREADY on this computer on or off (Developer > Extensions' toggle). Never
    downloads; refuses to turn off one that other enabled extensions need. Lasts until the app restarts (tick
    Autoload in the Extensions window to keep it). Preview first."""
    manager = _manager()
    if manager is None:
        return _not_kit("extension_toggle")
    if not isinstance(name, str) or not name.strip() or not isinstance(enabled, bool):
        return {"ok": False, "error": "name (e.g. 'omni.kit.waypoint.core') and enabled=True/False are required"}
    rows = _ext_rows(manager)
    exact = [row for row in rows if row["name"] == name.strip() or row["id"] == name.strip()]
    if not exact:
        close = sorted((row for row in rows if _score(name, row["name"], row["title"])),
                       key=lambda row: -_score(name, row["name"], row["title"]))
        return {"ok": False, "written": False,
                "error": f"No installed extension named {name!r}. Installing new ones needs the user (Extensions "
                         "window); this tool only switches installed ones.",
                "did_you_mean": [row["name"] for row in close[:8]]}
    row = next((item for item in exact if item["enabled"]), exact[0])  # several versions: the one in use
    plan = {"extension": row["name"], "id": row["id"], "version": row["version"], "enabled_now": row["enabled"],
            "will_be": "on" if enabled else "off"}
    if row["enabled"] == enabled:
        return {"ok": True, "written": False, "plan": plan, "note": f"Already {'on' if enabled else 'off'}: nothing to do."}
    if not enabled:
        users = _dependents(manager, row["name"], rows)
        if users:
            return {"ok": False, "written": False, "refused": True, "plan": plan, "needed_by": users[:15],
                    "error": f"{len(users)} enabled extension(s) need {row['name']}: turning it off would break them."}
    if dry_run:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan,
                "note": "Preview only: dry_run=False switches it (until the app restarts)."}
    manager.set_extension_enabled_immediate(row["id"], enabled)
    now = bool(manager.is_extension_enabled(row["name"]))
    return {"ok": now == enabled, "dry_run": False, "written": True, "plan": plan, "enabled_after": now,
            "note": "Switched for this app session; to keep it after a restart tick Autoload in Developer > Extensions."
            if now == enabled else "Kit did not switch it: check the app's Console for the reason."}
