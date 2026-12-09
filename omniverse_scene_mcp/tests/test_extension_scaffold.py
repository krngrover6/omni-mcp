"""extension_scaffold: every kind compiles and passes extension_check; bad input refused; never overwrites."""
from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import extension_scaffold as es
from omniverse_scene_mcp import features


def test_every_kind_passes_its_own_check():
    root = tempfile.mkdtemp()
    for kind in es.KINDS:
        result = es.extension_scaffold(root, name=f"my_{kind}", kind=kind, title=f"My {kind}")
        assert result["ok"], result
        assert result["check"]["compiles"] and result["check"]["verdict"] == "ok", (kind, result["check"])
        assert result["dry_run"] and not result["written"]
        assert "omni.ext.IExt" in result["code_preview"]
    assert list(Path(root).iterdir()) == []  # previews write nothing


def test_written_once_never_overwritten():
    root = tempfile.mkdtemp()
    first = es.extension_scaffold(root, name="sel", kind="selection_panel", dry_run=False)
    assert first["ok"] and first["code_preview"] is None
    folder = Path(first["directory"])
    toml = (folder / "config" / "extension.toml").read_text(encoding="utf-8")
    assert 'name = "sel"' in toml and '"omni.ui" = {}' in toml
    assert "SELECTION_CHANGED" in (folder / "sel" / "__init__.py").read_text(encoding="utf-8")
    again = es.extension_scaffold(root, name="sel", kind="selection_panel", dry_run=False)
    assert not again["ok"]


def test_menu_kind_needs_menu_utils_dependency():
    files = es._files("menu_x", "menu_window", "Menu X", "Tools")
    assert '"omni.kit.menu.utils" = {}' in files["config/extension.toml"]
    assert 'MENU = "Tools"' in files["menu_x/__init__.py"]


def test_bad_input_refused_and_title_cleaned():
    root = tempfile.mkdtemp()
    assert not es.extension_scaffold(root, name="x", kind="rocket")["ok"]
    assert not es.extension_scaffold(root, name="Bad-Name", kind="window_button")["ok"]
    assert not es.extension_scaffold("", name="ok_name")["ok"]
    files = es._files("t", "window_button", es._safe_text('Evil" \\ title', "x"), "Window")
    assert '"' not in files["config/extension.toml"].split("title = ")[1].split("\n")[0][1:-1]


def test_try_outside_kit_says_so_and_features_registered():
    assert es.extension_try("C:/nowhere")["ok"] is False
    assert {"extension_scaffold", "extension_try", "window_text"} <= set(features.FEATURES)
    assert features.FEATURES["extension_try"].mutates and not features.FEATURES["window_text"].mutates


def test_undoable_kind_uses_commands_not_direct_edits():
    files = es._files("undo_x", "undoable_edit", "Undo X", "Window")
    code = files["undo_x/__init__.py"]
    assert '"omni.kit.commands" = {}' in files["config/extension.toml"]
    assert 'execute("CreatePrim"' in code and 'execute("ChangeProperty"' in code
    assert "omni.kit.undo.group()" in code and "GetStageUpAxis" in code
    assert "DefinePrim" not in code and ".Set(" not in code  # direct edits would skip Ctrl+Z


def test_errors_from_the_kit_log_and_the_line_in_your_code():
    root = tempfile.mkdtemp()
    folder = Path(es.extension_scaffold(root, name="broken", kind="window_button", dry_run=False)["directory"])
    init = folder / "broken" / "__init__.py"
    init.write_text(init.read_text(encoding="utf-8").replace("ui.Label(", "ui.Lable("), encoding="utf-8")
    log = Path(root) / "kit.log"
    log.write_text("old line [Error] before\n", encoding="utf-8")
    offset = log.stat().st_size
    with log.open("a", encoding="utf-8") as stream:
        stream.write("[Info] fine\n[Error] [carb.scripting-python.plugin] AttributeError: module 'omni.ui' has no "
                     "attribute 'Lable'\n[Error] [omni.ext.plugin] [ext: broken-0.1.0] Failed to startup\n")
    errors = es._new_errors(log, offset, "broken")
    assert len(errors) == 2 and "Lable" in errors[0]  # the old [Error] before the offset is not repeated
    where = es._where_in_code(folder, errors)
    assert len(where) == 1 and where[0].startswith("broken/__init__.py:") and "ui.Lable(" in where[0]
