"""extension_scaffold / extension_try: a working Kit extension of a chosen kind, checked before you see it, and a
session-only live test in the open app.

Advice the user got (Mercedes-Benz Omniverse interviewer): viewport UI needs a Kit EXTENSION, not the Script Editor.
extension_create already makes one fixed "Inspect stage" button. This makes four kinds, each a real pattern from
NVIDIA's own extensions (Isaac 6.1 source):

| kind            | what it does                                             | pattern it teaches                      |
|-----------------|----------------------------------------------------------|-----------------------------------------|
| window_button   | window + button that reads the stage                     | IExt on_startup/on_shutdown, omni.ui    |
| selection_panel | window that follows the selection (path, type, position) | carb.eventdispatcher SELECTION_CHANGED  |
| menu_window     | a menu item that opens/closes the window                 | omni.kit.menu.utils add/remove_menu_items|
| change_log      | window listing what changed in the stage, live           | Tf.Notice ObjectsChanged (USD notices)   |
| undoable_edit   | buttons that add a cube / lift the selection (Ctrl+Z ok) | omni.kit.commands + omni.kit.undo.group  |

Every preview is written to a temporary folder first and run through extension_check (the static checker) and
Python's compile(), so the user only ever sees code that passes both. Nothing is installed or enabled.

extension_try (runs in Kit) adds the folder to the Extension Manager FOR THIS APP SESSION ONLY (DIRECT_PATH, never
the user's saved search paths), enables it, and reports which windows appeared; action="unload" disables it and
removes the path again. Nothing in the user's settings or scene changes.
"""
from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from typing import Any

KINDS = ("window_button", "selection_panel", "menu_window", "change_log", "undoable_edit")
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")

_TOML = '''[package]
version = "0.1.0"
title = "__TITLE__"
description = "__DESC__"
category = "Examples"
keywords = ["study", "__KIND__"]

[dependencies]
__DEPS__

[[python.module]]
name = "__MOD__"
'''

_README = '''# __TITLE__

Kind: `__KIND__` (made by the MCP's extension_scaffold). __DESC__

## What each part is
- `config/extension.toml`: the extension's ID card (version, title, the extensions it needs, which Python module
  Kit should import).
- `__MOD__/__init__.py`: the code. Kit imports this module and looks for a class that subclasses `omni.ext.IExt`.
  - `on_startup(self, ext_id)` runs when you tick the extension ON.
  - `on_shutdown(self)` runs when you tick it OFF (and on every hot reload): everything made in on_startup must be
    destroyed / unsubscribed here, or it stays behind.

## Try it
- Through the MCP: `extension_try(folder="<this folder>")`, then `extension_try(folder=..., action="unload")`.
- By hand: Developer > Extensions > the hamburger/gear icon > Extension Search Paths > add the PARENT folder of
  this one, then search for "__MOD__" and tick it.

## Pattern this kind teaches
__PATTERN__
'''

_HEAD = '''"""__TITLE__: __DESC__"""
'''

_CODE = {
    "window_button": ('''import omni.ext
import omni.ui as ui
import omni.usd


class __CLASS__(omni.ext.IExt):
    """Window with one button that reads the open stage (never edits it)."""

    def on_startup(self, ext_id):
        self._window = ui.Window("__TITLE__", width=380, height=150)
        with self._window.frame:
            with ui.VStack(spacing=6):
                self._label = ui.Label("Press the button to read the stage.", word_wrap=True)
                ui.Button("Read stage", clicked_fn=self._read, height=30)

    def _read(self):
        stage = omni.usd.get_context().get_stage()
        if stage is None:
            self._label.text = "No stage open."
            return
        prims = sum(1 for _ in stage.Traverse())
        self._label.text = f"{stage.GetRootLayer().GetDisplayName()}: {prims} prims"

    def on_shutdown(self):
        if self._window is not None:
            self._window.destroy()
        self._window = None
        self._label = None
''', ['"omni.usd" = {}', '"omni.ui" = {}'],
        "on_startup builds the window, the button calls a method, on_shutdown destroys the window."),

    "selection_panel": ('''import carb.eventdispatcher
import omni.ext
import omni.ui as ui
import omni.usd
from pxr import Usd, UsdGeom


class __CLASS__(omni.ext.IExt):
    """Window that follows the selection: path, type and world position of each selected prim (read-only)."""

    def on_startup(self, ext_id):
        self._context = omni.usd.get_context()
        self._window = ui.Window("__TITLE__", width=420, height=220)
        with self._window.frame:
            with ui.ScrollingFrame():
                self._label = ui.Label("Select something in the Stage panel or the viewport.", word_wrap=True)
        # NVIDIA's own pattern (e.g. the conveyor builder): listen for the SELECTION_CHANGED stage event.
        self._sub = carb.eventdispatcher.get_eventdispatcher().observe_event(
            event_name=self._context.stage_event_name(omni.usd.StageEventType.SELECTION_CHANGED),
            on_event=self._on_selection,
            observer_name="__MOD__._on_selection",
        )
        self._on_selection(None)

    def _on_selection(self, event):
        stage = self._context.get_stage()
        paths = self._context.get_selection().get_selected_prim_paths()
        if stage is None or not paths:
            self._label.text = "Nothing selected."
            return
        lines = []
        for path in paths[:20]:
            prim = stage.GetPrimAtPath(path)
            if not prim.IsValid():
                continue
            text = f"{path}  ({prim.GetTypeName() or 'no type'})"
            if prim.IsA(UsdGeom.Xformable):
                pos = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()
                text += f"  at ({pos[0]:.1f}, {pos[1]:.1f}, {pos[2]:.1f})"
            lines.append(text)
        if len(paths) > 20:
            lines.append(f"... and {len(paths) - 20} more")
        self._label.text = "\\n".join(lines)

    def on_shutdown(self):
        self._sub = None  # dropping the subscription object stops the listening
        if self._window is not None:
            self._window.destroy()
        self._window = None
        self._label = None
''', ['"omni.usd" = {}', '"omni.ui" = {}'],
        "carb.eventdispatcher observe_event on the SELECTION_CHANGED stage event; on_shutdown drops the "
        "subscription (= stops listening) and destroys the window."),

    "menu_window": ('''import omni.ext
import omni.ui as ui
import omni.usd
from omni.kit.menu.utils import MenuItemDescription, add_menu_items, remove_menu_items

MENU = "__MENU__"


class __CLASS__(omni.ext.IExt):
    """A menu item (top menu bar > __MENU__) that opens and closes a small window."""

    def on_startup(self, ext_id):
        self._window = None
        self._menu_items = [MenuItemDescription(name="__TITLE__", onclick_fn=self._toggle)]
        add_menu_items(self._menu_items, MENU)

    def _toggle(self, *args):
        if self._window is None:
            self._window = ui.Window("__TITLE__", width=360, height=140)
            with self._window.frame:
                with ui.VStack(spacing=6):
                    self._label = ui.Label("Opened from the menu.", word_wrap=True)
                    ui.Button("Count prims", clicked_fn=self._count, height=30)
            return
        self._window.visible = not self._window.visible

    def _count(self):
        stage = omni.usd.get_context().get_stage()
        self._label.text = f"{sum(1 for _ in stage.Traverse())} prims" if stage else "No stage open."

    def on_shutdown(self):
        remove_menu_items(self._menu_items, MENU)
        if self._window is not None:
            self._window.destroy()
        self._window = None
''', ['"omni.usd" = {}', '"omni.ui" = {}', '"omni.kit.menu.utils" = {}'],
        "omni.kit.menu.utils add_menu_items in on_startup and remove_menu_items in on_shutdown (same list, same "
        "menu name), so a hot reload never leaves a second copy of the item."),

    "undoable_edit": ('''import omni.ext
import omni.kit.commands
import omni.kit.undo
import omni.ui as ui
import omni.usd
from pxr import Gf, UsdGeom


class __CLASS__(omni.ext.IExt):
    """Buttons that CHANGE the scene through Kit commands, so Ctrl+Z (Edit > Undo) takes every change back."""

    def on_startup(self, ext_id):
        self._window = ui.Window("__TITLE__", width=380, height=170)
        with self._window.frame:
            with ui.VStack(spacing=6):
                self._label = ui.Label("Each button is one undo step (Ctrl+Z).", word_wrap=True)
                ui.Button("Add a cube", clicked_fn=self._add_cube, height=30)
                ui.Button("Lift selected by 10", clicked_fn=self._lift, height=30)

    def _add_cube(self):
        stage = omni.usd.get_context().get_stage()
        if stage is None:
            return
        path = omni.usd.get_stage_next_free_path(stage, "/World/MyCube", False)  # MyCube, MyCube_01, ...
        omni.kit.commands.execute("CreatePrim", prim_type="Cube", prim_path=path, attributes={"size": 50.0})
        self._label.text = f"Added {path}. Ctrl+Z removes it."

    def _lift(self):
        context = omni.usd.get_context()
        stage = context.get_stage()
        if stage is None:
            return
        up = 2 if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z else 1
        lifted = []
        with omni.kit.undo.group():  # all the moves below become ONE undo step
            for path in context.get_selection().get_selected_prim_paths():
                attr = stage.GetPrimAtPath(path).GetAttribute("xformOp:translate")
                if not attr.IsValid() or attr.Get() is None:
                    continue
                old = attr.Get()
                new = Gf.Vec3d(old)
                new[up] += 10
                omni.kit.commands.execute("ChangeProperty", prop_path=attr.GetPath(), value=new, prev=old)
                lifted.append(path)
        self._label.text = f"Lifted {len(lifted)} prim(s). Ctrl+Z puts them back." if lifted else \\
            "Select something that has a Translate first."

    def on_shutdown(self):
        if self._window is not None:
            self._window.destroy()
        self._window = None
''', ['"omni.usd" = {}', '"omni.ui" = {}', '"omni.kit.commands" = {}'],
        "omni.kit.commands.execute('CreatePrim' / 'ChangeProperty', ...) instead of stage.DefinePrim / attr.Set: "
        "a command goes onto Kit's undo history, so Ctrl+Z works; omni.kit.undo.group() makes several commands "
        "one undo step."),

    "change_log": ('''import carb.eventdispatcher
import omni.ext
import omni.ui as ui
import omni.usd
from pxr import Tf, Usd

MAX_LINES = 30


class __CLASS__(omni.ext.IExt):
    """Window that lists what changes in the stage while you click (a USD ObjectsChanged notice listener)."""

    def on_startup(self, ext_id):
        self._context = omni.usd.get_context()
        self._lines = []
        self._listener = None
        self._window = ui.Window("__TITLE__", width=460, height=260)
        with self._window.frame:
            with ui.VStack(spacing=4):
                ui.Button("Clear", clicked_fn=self._clear, height=24)
                with ui.ScrollingFrame():
                    self._label = ui.Label("Change something in the scene...", word_wrap=True)
        # A new stage (File > Open) needs a new listener: listen for the OPENED stage event too.
        self._opened = carb.eventdispatcher.get_eventdispatcher().observe_event(
            event_name=self._context.stage_event_name(omni.usd.StageEventType.OPENED),
            on_event=lambda event: self._listen(),
            observer_name="__MOD__._on_opened",
        )
        self._listen()

    def _listen(self):
        if self._listener is not None:
            self._listener.Revoke()
        stage = self._context.get_stage()
        self._listener = Tf.Notice.Register(Usd.Notice.ObjectsChanged, self._on_changed, stage) if stage else None

    def _on_changed(self, notice, stage):
        for path in list(notice.GetResyncedPaths())[:10]:
            self._lines.append(f"structure: {path}")
        for path in list(notice.GetChangedInfoOnlyPaths())[:10]:
            self._lines.append(f"value: {path}")
        self._lines = self._lines[-MAX_LINES:]
        self._label.text = "\\n".join(reversed(self._lines))

    def _clear(self):
        self._lines = []
        self._label.text = "Cleared."

    def on_shutdown(self):
        if self._listener is not None:
            self._listener.Revoke()
        self._listener = None
        self._opened = None
        if self._window is not None:
            self._window.destroy()
        self._window = None
''', ['"omni.usd" = {}', '"omni.ui" = {}'],
        "Tf.Notice.Register(Usd.Notice.ObjectsChanged, callback, stage): resynced paths = something was added/"
        "removed (structure), changed-info-only paths = a value changed. Revoke() it in on_shutdown."),
}

_DESC = {
    "window_button": "A window with a button that reads the open stage.",
    "selection_panel": "A window that shows the selected prims: path, type and world position.",
    "menu_window": "A menu item that opens and closes a small window.",
    "change_log": "A window that lists what changes in the stage while you work.",
    "undoable_edit": "Buttons that add a cube / lift the selection, each one undo step (Ctrl+Z).",
}


def _class_name(module: str) -> str:
    return "".join(part.capitalize() for part in module.split("_") if part) + "Extension"


def _safe_text(text: Any, fallback: str, limit: int = 60) -> str:
    clean = re.sub(r"[^A-Za-z0-9 .,:()+-]", "", str(text or "")).strip()[:limit]
    return clean or fallback


def _files(name: str, kind: str, title: str, menu: str) -> dict[str, str]:
    code, deps, pattern = _CODE[kind]
    desc = _DESC[kind]
    swap = {"__TITLE__": title, "__DESC__": desc, "__KIND__": kind, "__MOD__": name,
            "__CLASS__": _class_name(name), "__MENU__": menu, "__DEPS__": "\n".join(deps), "__PATTERN__": pattern}

    def fill(text: str) -> str:
        for key, value in swap.items():
            text = text.replace(key, value)
        return text

    return {"config/extension.toml": fill(_TOML), f"{name}/__init__.py": fill(_HEAD + code),
            "README.md": fill(_README)}


def _static_check(files: dict[str, str], name: str) -> dict[str, Any]:
    """Write to a throwaway folder, compile the Python and run extension_check on it."""
    from .extension_check import check_extension
    with tempfile.TemporaryDirectory(prefix="ext_scaffold_") as tmp:
        root = Path(tmp) / name
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        compiled = True
        error = None
        try:
            compile(files[f"{name}/__init__.py"], f"{name}/__init__.py", "exec")
        except SyntaxError as exc:
            compiled, error = False, f"line {exc.lineno}: {exc.msg}"
        report = check_extension(str(root))
    problems = [p for p in report.get("problems", []) if p.get("severity") in ("error", "warning")]
    return {"compiles": compiled, "compile_error": error, "verdict": report.get("verdict"),
            "problems": problems[:8]}


def extension_scaffold(project_dir: str, name: str = "", kind: str = "selection_panel", title: str = "",
                       menu: str = "Window", *, dry_run: bool = True) -> dict[str, Any]:
    """A checked Kit extension of one kind (window_button, selection_panel, menu_window, change_log,
    undoable_edit) in a new
    folder project_dir/name. Preview first; then extension_try."""
    kind = str(kind or "").strip()
    if kind not in KINDS:
        return {"ok": False, "error": f"kind must be one of {list(KINDS)}",
                "kinds": {k: _DESC[k] for k in KINDS}}
    name = str(name or "").strip() or f"my_{kind}"
    if not _NAME.match(name):
        return {"ok": False, "error": "name must be lower_case letters, digits and _ (2-41 chars, starts with a "
                                      "letter), e.g. 'my_selection_panel'"}
    if not isinstance(project_dir, str) or not project_dir.strip():
        return {"ok": False, "error": "project_dir is the folder that will hold the new extension folder"}
    title = _safe_text(title, name.replace("_", " ").title())
    menu = _safe_text(menu, "Window", 30)
    files = _files(name, kind, title, menu)
    check = _static_check(files, name)
    if not check["compiles"] or check["verdict"] == "errors":
        return {"ok": False, "error": "The generated code failed its own check (a bug in this tool, please report).",
                "check": check}
    from .day5_io import bundle
    try:
        result = bundle(project_dir.strip(), name, files, dry_run)
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc), "written": False}
    folder = result.get("directory")
    result.update({
        "kind": kind, "what_it_does": _DESC[kind], "check": check,
        "code_preview": files[f"{name}/__init__.py"] if dry_run is not False else None,
        "next_step": (f"Preview only: dry_run=False writes {folder}." if dry_run is not False else
                      f"Written. Try it in the open app: extension_try(folder={folder!r}); remove it again with "
                      "action='unload'. README.md explains each part."),
    })
    return result


# --------------------------------------------------------------------------------------------------- Kit side

def _window_titles() -> set[str]:
    try:
        import omni.ui as ui
        return {w.title for w in ui.Workspace.get_windows() if getattr(w, "title", None)}
    except Exception:  # noqa: BLE001
        return set()


def _widget_texts(widget: Any, ui: Any, out: list[str], depth: int = 0) -> None:
    if depth > 30 or len(out) >= 40:
        return
    kind = type(widget).__name__
    text = getattr(widget, "text", None) if kind in ("Label", "Button", "StringField") else None
    if kind == "StringField":
        try:
            text = widget.model.get_value_as_string()
        except Exception:  # noqa: BLE001
            text = None
    if isinstance(text, str) and text.strip():
        out.append(f"{kind}: {text.strip()}")
    try:
        children = ui.Inspector.get_children(widget)
    except Exception:  # noqa: BLE001
        children = []
    for child in children or []:
        _widget_texts(child, ui, out, depth + 1)


def window_text(title: str) -> dict[str, Any]:
    """Read-only: the labels and buttons an app window (by title) shows."""
    try:
        import omni.ui as ui
    except Exception:  # noqa: BLE001
        return {"ok": False, "message": "Kit not available."}
    window = ui.Workspace.get_window(str(title or ""))
    if window is None:
        return {"ok": False, "error": f"No window titled {title!r}.",
                "windows": sorted(_window_titles())[:60]}
    if not hasattr(window, "frame"):
        return {"ok": True, "read_only": True, "window": title, "visible": bool(getattr(window, "visible", False)),
                "texts": [], "closed": True,
                "note": "Only Kit's docking placeholder is left (the window was destroyed, e.g. its extension was "
                        "turned off): nothing to read."}
    out: list[str] = []
    _widget_texts(window.frame, ui, out)
    return {"ok": True, "read_only": True, "window": title, "visible": bool(window.visible), "texts": out}


def _log_path() -> Path | None:
    try:
        import carb.settings
        value = carb.settings.get_settings().get("/log/file")
    except Exception:  # noqa: BLE001
        return None
    return Path(value) if value and Path(value).is_file() else None


def _new_errors(log: Path | None, offset: int, name: str) -> list[str]:
    """[Error] lines (and Python exception lines) Kit wrote to its log since offset."""
    if log is None:
        return []
    try:
        with log.open("rb") as stream:
            stream.seek(offset)
            text = stream.read(400_000).decode("utf-8", "replace")
    except OSError:
        return []
    from .kit_logs import redact
    keep = []
    for line in text.splitlines():
        mine = name in line and any(key in line for key in ("Error", "Traceback", 'File "'))
        if "[Error]" in line or mine or re.match(r"^\s*\w+Error: ", line):
            keep.append(redact(line.strip())[:300])
    return keep[-12:]


def _where_in_code(ext: Path, errors: list[str]) -> list[str]:
    """Kit logs only the last line of a Python error; find the named attribute/name in the extension's .py files."""
    names = set()
    for line in errors:
        for pattern in (r"has no attribute '(\w+)'", r"name '(\w+)' is not defined", r"No module named '([\w.]+)'"):
            names.update(re.findall(pattern, line))
    hits = []
    for py in sorted(ext.rglob("*.py"))[:50]:
        try:
            lines = py.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for number, text in enumerate(lines, 1):
            if any(re.search(rf"\b{re.escape(n)}\b", text) for n in names):
                hits.append(f"{py.relative_to(ext).as_posix()}:{number}: {text.strip()[:120]}")
    return hits[:8]


def extension_try(folder: str, action: str = "load", dry_run: bool = True) -> dict[str, Any]:
    """Load your extension folder into the open app for this session only and show its windows;
    action='unload' removes it again. Preview first."""
    try:
        import omni.ext
        import omni.kit.app
    except Exception:  # noqa: BLE001
        return {"ok": False, "message": "Kit not available: extension_try runs inside USD Composer / Isaac Sim."}
    if action not in ("load", "unload"):
        return {"ok": False, "error": "action must be 'load' or 'unload'"}
    ext = Path(str(folder or "").strip())
    if ext.name == "extension.toml":
        ext = ext.parent.parent
    if not (ext / "config" / "extension.toml").is_file():
        return {"ok": False, "error": f"No config/extension.toml in {ext}: give the extension's own folder."}
    name = ext.name.split("-")[0]
    manager = omni.kit.app.get_app().get_extension_manager()
    enabled_now = bool(manager.is_extension_enabled(name))
    plan = {"extension": name, "folder": str(ext), "action": action, "enabled_now": enabled_now,
            "lasts": "this app session only (DIRECT_PATH search path, not saved)"}
    if action == "load":
        from .extension_check import check_extension
        report = check_extension(str(ext))
        plan["static_check"] = report.get("verdict")
        if report.get("verdict") == "errors":
            return {"ok": False, "written": False, "plan": plan, "problems": report.get("problems", [])[:6],
                    "error": "extension_check found errors: fix them first (Kit would fail quietly)."}
    if dry_run:
        return {"ok": True, "dry_run": True, "written": False, "plan": plan,
                "note": "Preview only: dry_run=False does it."}
    if action == "unload":
        ext_id = manager.get_enabled_extension_id(name) if enabled_now else ""
        if ext_id:
            manager.set_extension_enabled_immediate(ext_id, False)
        manager.remove_path(str(ext))
        for step in ("process_and_apply_all_changes", "refresh_registry"):
            try:
                getattr(manager, step)()
            except Exception:  # noqa: BLE001
                pass
        still = bool(manager.is_extension_enabled(name))
        known = any(e.get("name") == name for e in manager.get_extensions() or [])
        return {"ok": not still, "written": True, "plan": plan, "enabled_after": still, "still_listed": known,
                "note": ("Disabled and its search path removed: the app is as before" + (" (Kit still lists it until the "
                         "next restart; harmless)." if known else ".")) if not still else
                        "Kit kept it enabled: check the Console."}
    before = _window_titles()
    log = _log_path()
    log_offset = log.stat().st_size if log else 0
    manager.add_path(str(ext), omni.ext.ExtensionPathType.DIRECT_PATH)
    listed: list[Any] = []
    for _ in range(15):  # Kit scans new folders on its own update; make it apply now, then look again
        for step in ("process_and_apply_all_changes", "refresh_registry"):
            try:
                getattr(manager, step)()
            except Exception:  # noqa: BLE001
                pass
        listed = [e for e in manager.get_extensions() or [] if e.get("name") == name]
        if listed:
            break
        time.sleep(0.1)
    if not listed:
        folders = [str(f.get("path") if isinstance(f, dict) else f) for f in (manager.get_folders() or [])]
        manager.remove_path(str(ext))
        return {"ok": False, "written": False, "plan": plan,
                "path_was_added": any(str(ext).lower() in f.lower() for f in folders),
                "error": "Kit did not list the extension after adding its folder (the folder name must match the "
                         "extension name). Try again in a moment; the search path was removed again."}
    ok = bool(manager.set_extension_enabled_immediate(listed[0]["id"], True))
    time.sleep(0.2)
    new_windows = sorted(_window_titles() - before)
    enabled = bool(manager.is_extension_enabled(name))
    shows = {title: window_text(title).get("texts", []) for title in new_windows[:3]}
    errors = _new_errors(log, log_offset, name)
    return {"ok": enabled and not errors, "written": True, "plan": plan, "enabled_after": enabled,
            "kit_said_ok": ok, "new_windows": new_windows, "windows_show": shows,
            **({"console_errors": errors, "where_in_your_code": _where_in_code(ext, errors),
                "fix_hint": "Kit's own error lines from the moment it started your extension (newest last). The "
                            "Python error name + line usually point at the exact typo. Unload, fix, load again."}
               if errors else {}),
            "note": "Kit turned it on but its on_startup FAILED (see console_errors): nothing it builds exists. "
                    "Unload with action='unload', fix the line, load again." if errors else
                    ("Enabled for this session. " + (f"New window(s): {', '.join(new_windows)}. " if new_windows else
                     "No new window yet (a menu_window opens from its menu item). ") +
                     "Undo with action='unload'.") if enabled else
                    "Kit could not enable it: the app's Console (Window > Console) says why."}
