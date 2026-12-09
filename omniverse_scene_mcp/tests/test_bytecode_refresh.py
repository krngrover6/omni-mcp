"""bytecode_refresh: an old .pyc whose header no longer matches its source is rewritten from the source."""
from __future__ import annotations

import importlib.util
import os
import py_compile
import tempfile
from pathlib import Path

from omniverse_scene_mcp import bytecode_refresh


def test_stale_pyc_is_found_and_rewritten():
    folder = Path(tempfile.mkdtemp())
    source = folder / "mod_a.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    cached = Path(importlib.util.cache_from_source(str(source)))
    py_compile.compile(str(source), cfile=str(cached), doraise=True)
    assert bytecode_refresh.stale_bytecode(folder) == []
    source.write_text("VALUE = 2  # longer now\n", encoding="utf-8")
    os.utime(source, (1_900_000_000, 1_900_000_000))
    assert [s.name for s, _ in bytecode_refresh.stale_bytecode(folder)] == ["mod_a.py"]
    result = bytecode_refresh.refresh_stale_bytecode(folder)
    assert result == {"refreshed": ["mod_a"], "failed": []}, result
    assert bytecode_refresh.stale_bytecode(folder) == []


def test_reload_scripts_carry_the_same_check():
    root = Path(__file__).resolve().parents[2]
    for script in (root / "composer-study" / "reload_composer_bridge.py", root / "isaacsim-study" / "reload_mcp_bridge.py"):
        if script.is_file():  # untracked workspace files: only checked where they exist
            text = script.read_text(encoding="utf-8")
            assert "def refresh_stale_bytecode" in text and "refresh_stale_bytecode(" in text.split(
                "def refresh_stale_bytecode")[1], script
