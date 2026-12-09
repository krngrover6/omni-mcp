"""extension_explain: a Kit extension explained line by line in plain words (read-only, nothing is run).

The user is a beginner in Python and Kit; the rule they set is "explain every line and its syntax piece by piece".
usda_explain does that for .usda files; this does it for an extension: config/extension.toml and the Python files.

Each line gets up to two short notes:
- `python`: the Python syntax on the line (import, class ... (Base):, def, self., with, lambda, f-string, ...),
- `kit`: what the Kit / omni.ui / USD call does (ui.Window, observe_event, add_menu_items, Tf.Notice.Register, ...).
Lines with nothing new (blank, closing code) are skipped; comments are shown as comments. Long files are paged with
start / max_lines so an answer stays small.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

MAX_LINES = 120

# (regex on the stripped line, python note). First match wins; most specific first.
_PY: list[tuple[re.Pattern[str], str]] = [(re.compile(p), n) for p, n in [
    (r"^from __future__ import", "Turns on newer Python behaviour for this file (here: type hints are not "
                                 "evaluated at run time). Safe to ignore."),
    (r"^from (\S+) import (.+)$", "from A import B: take only B out of the module A, so later you can write B "
                                  "instead of A.B."),
    (r"^import (\S+) as (\S+)$", "import A as B: load module A and give it the short nickname B."),
    (r"^import (\S+)$", "import A: load the module A (a file of ready-made code) so this file can use A.something."),
    (r"^class (\w+)\((.+)\):$", "class Name(Base): defines a new kind of object called Name that inherits everything "
                                "from Base (the brackets) and adds its own methods below (the indented block)."),
    (r"^class (\w+):$", "class Name: defines a new kind of object; the indented block below is its contents."),
    (r"^async def (\w+)\((.*)\)", "async def: a function that can wait (await) without freezing the app."),
    (r"^def (\w+)\(self(, .*)?\)", "def name(self, ...): a method = a function that belongs to the class. self is "
                                   "the object itself, so self._x means 'my own _x'."),
    (r"^def (\w+)\((.*)\)", "def name(...): defines a function; the words in brackets are its inputs."),
    (r"^@", "A decorator (@...): wraps the function below with extra behaviour."),
    (r"^with (.+):$", "with X: everything indented below happens inside X (for omni.ui: the widgets below go "
                      "INSIDE this container)."),
    (r"^for (.+) in (.+):$", "for item in list: repeat the indented block once per item."),
    (r"^if (.+):$", "if condition: run the indented block only when the condition is true."),
    (r"^elif (.+):$", "elif: 'else if', checked only when the earlier if was false."),
    (r"^else:$", "else: runs when every if/elif above was false."),
    (r"^try:$", "try: run the block; if it raises an error, jump to except instead of crashing."),
    (r"^except", "except: what to do when the try block failed."),
    (r"^return\b", "return: give this value back to whoever called the function, and stop here."),
    (r"^\w+=.*,?$", "name=value inside a call's brackets: a keyword argument, it fills the input called 'name'."),
    (r"^[\w.\[\]]+\s*\+=", "x += y: add y to x (for text: glue y onto the end)."),
    (r"^(\w+(?:\.\w+)*)\s*=\s*None$", "= None: empty the slot (None = 'nothing'), so the old object can be freed."),
    (r"^self\.[\w.]+\s*=", "self._name = ...: store something on the object so other methods can use it later. "
                          "The leading _ is a convention for 'internal'."),
    (r"^[A-Z_][A-Z0-9_]*\s*=", "ALL_CAPS = value: a constant (a setting that never changes), by convention."),
    (r"^(\w+)\s*=", "name = value: store the value under that name."),
    (r"^pass$", "pass: do nothing (a placeholder where Python needs a line)."),
]]

# (substring, kit note). Every match is listed (a line can use several).
_KIT: list[tuple[str, str]] = [
    ("omni.ext.IExt", "omni.ext.IExt is Kit's extension base class: Kit looks for a class built on it and calls its "
                      "on_startup / on_shutdown."),
    ("def on_startup", "on_startup(self, ext_id) runs when the extension is turned ON (ext_id = its name-version)."),
    ("def on_shutdown", "on_shutdown(self) runs when it is turned OFF and on every hot reload: undo everything "
                        "on_startup made (windows, menus, subscriptions)."),
    ("ui.Window(", "ui.Window(title, width, height): a dockable window in the app."),
    (".frame:", "window.frame: the window's content area; widgets made inside this 'with' appear in it."),
    ("ui.VStack(", "ui.VStack: a vertical stack, children are placed top to bottom (HStack = left to right)."),
    ("ui.HStack(", "ui.HStack: children are placed left to right."),
    ("ui.ScrollingFrame(", "ui.ScrollingFrame: adds a scroll bar when the content is taller than the window."),
    ("ui.Label(", "ui.Label: a piece of text; change label.text later to update it."),
    ("ui.Button(", "ui.Button(text, clicked_fn=...): a button; clicked_fn is the function called on click "
                   "(given WITHOUT brackets: you pass the function, you don't call it)."),
    ("ui.StringField(", "ui.StringField: a text box; read it with field.model.get_value_as_string()."),
    (".destroy()", "destroy(): removes the widget/window for good (needed in on_shutdown)."),
    (".visible", "visible: show (True) or hide (False) a window without destroying it."),
    ("omni.usd.get_context()", "omni.usd.get_context(): the app's open-scene manager (stage, selection, events)."),
    (".get_stage()", "get_stage(): the open stage (the composed scene), or None when nothing is open."),
    (".get_selection().get_selected_prim_paths()", "get_selected_prim_paths(): the paths of the selected prims "
                                                   "(Stage panel or viewport)."),
    ("stage.Traverse()", "stage.Traverse(): walks every active prim, depth first (Beyond the Basics lesson 11)."),
    ("GetRootLayer()", "GetRootLayer(): the scene file itself (the bottom sheet of the layer stack)."),
    ("GetDisplayName()", "GetDisplayName(): the layer's file name without the folder."),
    ("carb.eventdispatcher", "carb.eventdispatcher: Kit's message board; observe_event(...) asks to be called "
                             "when a named event happens."),
    ("observe_event(", "observe_event(event_name, on_event, observer_name): subscribe; keep the returned object "
                       "(setting it to None later unsubscribes)."),
    ("stage_event_name(", "stage_event_name(StageEventType.X): the event's name for this scene manager."),
    ("SELECTION_CHANGED", "SELECTION_CHANGED: fired every time the selection changes."),
    ("StageEventType.OPENED", "OPENED: fired when a scene is opened (File > Open / New)."),
    ("Tf.Notice.Register(", "Tf.Notice.Register(Usd.Notice.ObjectsChanged, fn, stage): USD calls fn after every "
                            "change in that stage. Keep the returned listener; .Revoke() stops it."),
    ("GetResyncedPaths()", "Resynced paths: structure changed (prim/property added, removed, or composition)."),
    ("GetChangedInfoOnlyPaths()", "Changed-info-only paths: just a value or metadata changed."),
    (".Revoke()", "Revoke(): stop the USD notice listener."),
    ("add_menu_items(", "add_menu_items(items, 'Window'): puts the items into that top menu."),
    ("remove_menu_items(", "remove_menu_items(items, 'Window'): takes the same items out again (on_shutdown)."),
    ("MenuItemDescription(", "MenuItemDescription(name=..., onclick_fn=...): one menu entry and what clicking does."),
    ("UsdGeom.Xformable", "UsdGeom.Xformable: any prim that can be moved (has xformOps)."),
    ("ComputeLocalToWorldTransform(", "ComputeLocalToWorldTransform(time): the prim's full placement in the world "
                                      "(its own + all parents' transforms)."),
    ("ExtractTranslation()", "ExtractTranslation(): the position part of that 4x4 matrix."),
    ("Usd.TimeCode.Default()", "Usd.TimeCode.Default(): the plain (non-animated) value."),
    ("IsA(", "prim.IsA(Type): is this prim of that schema type (or a subtype)?"),
    ("GetTypeName()", "GetTypeName(): the prim's type word in the .usda (Sphere, Xform, ...); '' if none."),
    ("omni.kit.commands.execute(", "omni.kit.commands.execute(name, ...): run a Kit command = undoable with Ctrl+Z."),
    ("omni.kit.undo.group()", "omni.kit.undo.group(): every command inside this 'with' becomes ONE Ctrl+Z step."),
    ("get_stage_next_free_path(", "get_stage_next_free_path(stage, path, False): a free path (MyCube, MyCube_01, "
                                  "...) so nothing is overwritten."),
    ("\"CreatePrim\"", "CreatePrim command: defines a new prim (undoable)."),
    ("\"ChangeProperty\"", "ChangeProperty command: sets an attribute; prev = the value Ctrl+Z puts back."),
    ("GetStageUpAxis(", "UsdGeom.GetStageUpAxis(stage): 'Y' or 'Z', read from the file (never assume)."),
    ("carb.log_", "carb.log_info/warn/error: write to the Console window (Window > Console)."),
    ("print(", "print(...): writes text to the Console / Script Editor output."),
    (":.1f}", "{x:.1f} inside an f-string: show the number with 1 decimal place."),
    (" is None", "x is None: checks whether x is empty (nothing stored)."),
    ("lambda", "lambda args: expr = a tiny one-line function without a name."),
    ("f\"", "f\"...{x}...\": an f-string; the {...} parts are replaced by the values."),
    ("\"\\n\".join(", "\"\\n\".join(list): glue the strings together with a line break between each."),
]

_TOML_KEYS = {
    "package": "[package] = the extension's ID card.",
    "version": "version: x.y.z; Kit uses it to pick between versions.",
    "title": "title: the name shown in Developer > Extensions.",
    "description": "description: one line shown under the title.",
    "category": "category: the group it is listed under.",
    "keywords": "keywords: words the Extensions search finds it by.",
    "dependencies": "[dependencies] = other extensions that must be ON first; Kit turns them on for you.",
    "python.module": "[[python.module]] name = the Python package Kit imports (a folder with __init__.py).",
    "settings": "[settings] = default values readable with carb.settings.",
}


def _explain_toml(text: str) -> list[dict[str, Any]]:
    rows = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        section = re.match(r"^\[\[?([\w.]+)\]?\]$", line)
        key = section.group(1) if section else line.split("=")[0].strip().strip('"')
        note = _TOML_KEYS.get(key)
        if not note and not section and line.startswith('"') and "=" in line:
            note = f"needs the extension {key} (= {{}} means any version)."
        if not note and key == "name":
            note = "name: the Python package Kit imports for this extension."
        rows.append({"line": number, "code": line, **({"says": note} if note else {})})
    return rows


def _once(row: dict[str, Any], seen: dict[str, int], number: int, note: str) -> dict[str, Any]:
    if note in seen:
        row["python_seen"] = seen[note]
    else:
        seen[note] = number
        row["python"] = note
    return row


def _explain_python(text: str, start: int, max_lines: int) -> tuple[list[dict[str, Any]], int]:
    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    lines = text.splitlines()
    in_doc = False
    for number in range(max(1, start), len(lines) + 1):
        raw = lines[number - 1]
        line = raw.strip()
        if not line:
            continue
        quotes = line.count('"""') + line.count("'''")
        if in_doc or line.startswith(('"""', "'''")):
            if not in_doc:
                rows.append(_once({"line": number, "code": line[:100]}, seen, number,
                                  "A docstring: text in triple quotes that describes the module/class/function "
                                  "(shown by help()); Python ignores it when running."))
            if quotes == 1:
                in_doc = not in_doc
            if len(rows) >= max_lines:
                return rows, number
            continue
        if line.startswith("#"):
            rows.append(_once({"line": number, "code": line[:100]}, seen, number, "A comment (# ...): only for people."))
        else:
            row: dict[str, Any] = {"line": number, "code": line[:120]}
            for pattern, note in _PY:
                if pattern.search(line):
                    if note in seen:
                        row["python_seen"] = seen[note]
                    else:
                        seen[note] = number
                        row["python"] = note
                    break
            kit = [note for needle, note in _KIT if needle in line]
            if kit:
                row["kit"] = kit[:3]
            if "python" not in row and "kit" not in row and (len(raw) - len(raw.lstrip()) or "python_seen" in row):
                continue  # an ordinary indented line with nothing new
            rows.append(row)
        if len(rows) >= max_lines:
            return rows, number
    return rows, len(lines)


def explain_extension(folder: str, file: str = "", start: int = 1, max_lines: int = 60) -> dict[str, Any]:
    """Read-only: your Kit extension explained line by line (Python syntax + what each Kit/omni.ui/USD call does).
    folder = the extension folder (or a .py / extension.toml file); file picks one .py inside it."""
    if not isinstance(folder, str) or not folder.strip():
        return {"ok": False, "error": "folder = the extension folder (with config/extension.toml) or a .py file"}
    path = Path(folder.strip())
    max_lines = max(5, min(int(max_lines or 60), MAX_LINES))
    files: list[Path] = []
    if path.is_file():
        files = [path]
        folder_root = path.parent
    elif (path / "config" / "extension.toml").is_file():
        folder_root = path
        toml = path / "config" / "extension.toml"
        try:
            data = tomllib.loads(toml.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            return {"ok": False, "error": f"extension.toml does not parse: {exc}"}
        modules = [m.get("name", "") for m in data.get("python", {}).get("module", []) if isinstance(m, dict)]
        pys = [py for module in modules if module for py in sorted(path.joinpath(*module.split(".")).rglob("*.py"))]
        if file:
            pys = [py for py in pys if py.name == file or py.as_posix().endswith(file)] or [path / file]
            files = pys[:1]
        else:
            files = [toml] + pys[:1]
    else:
        return {"ok": False, "error": f"No config/extension.toml in {path} (and it is not a file)."}
    out = []
    for item in files:
        if not item.is_file():
            return {"ok": False, "error": f"File not found: {item}"}
        if item.stat().st_size > 2_000_000:
            return {"ok": False, "error": f"{item.name} is too big to explain"}
        text = item.read_text(encoding="utf-8", errors="replace")
        if item.suffix == ".toml":
            out.append({"file": item.relative_to(folder_root).as_posix() if item.is_relative_to(folder_root) else item.name,
                        "lines": _explain_toml(text)})
        else:
            rows, last = _explain_python(text, int(start or 1), max_lines)
            total = len(text.splitlines())
            entry: dict[str, Any] = {"file": item.name, "lines": rows, "total_lines": total}
            if last < total:
                entry["more"] = f"Lines {last + 1}-{total} not shown: call again with start={last + 1}."
            out.append(entry)
    return {"ok": True, "read_only": True, "files": out,
            "how_to_read": "python = the syntax on that line (explained once; later lines with the same syntax are "
                           "skipped unless they use a new Kit call); kit = what the Kit/omni.ui/USD call does. "
                           "Nothing was run."}
