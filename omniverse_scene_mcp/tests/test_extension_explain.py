"""extension_explain: line-by-line notes for the toml and the Python of an extension (read-only)."""
from __future__ import annotations

import tempfile

from omniverse_scene_mcp import extension_scaffold as es
from omniverse_scene_mcp.extension_explain import explain_extension


def _made(kind: str) -> str:
    root = tempfile.mkdtemp()
    return es.extension_scaffold(root, name="ext_x", kind=kind, dry_run=False)["directory"]


def test_folder_gives_toml_then_python_with_kit_notes():
    result = explain_extension(_made("selection_panel"))
    assert result["ok"] and result["read_only"]
    toml, py = result["files"]
    assert toml["file"] == "config/extension.toml"
    assert any("ID card" in row.get("says", "") for row in toml["lines"])
    assert any("needs the extension omni.ui" in row.get("says", "") for row in toml["lines"])
    kit = " ".join(" ".join(row.get("kit", [])) for row in py["lines"])
    for word in ("omni.ext.IExt", "on_startup", "SELECTION_CHANGED", "observe_event", "destroy()"):
        assert word in kit, word


def test_python_notes_once_and_keyword_arguments():
    py = explain_extension(_made("change_log"), file="__init__.py")["files"][0]
    notes = [row["python"] for row in py["lines"] if "python" in row]
    assert len(notes) == len(set(notes))  # each syntax note only the first time
    assert any("keyword argument" in note for note in notes)
    assert any("Tf.Notice.Register" in " ".join(row.get("kit", [])) for row in py["lines"])


def test_paging_and_errors():
    folder = _made("menu_window")
    first = explain_extension(folder, file="__init__.py", max_lines=5)["files"][0]
    assert len(first["lines"]) == 5 and "start=" in first["more"]
    assert not explain_extension("")["ok"]
    assert not explain_extension(tempfile.mkdtemp())["ok"]
