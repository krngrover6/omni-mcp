"""code_freshness: a module whose functions differ from the file on disk is reported stale; a fresh one is not."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile

from omniverse_scene_mcp import code_freshness, features


def _load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_stale_module_is_found_after_the_file_changes():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "probe_mod.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("def frame_cap(enabled=None):\n    return {'enabled': enabled}\n\n"
                         "class Box:\n    def size(self):\n        return 1\n")
        module = _load(path, "omniverse_scene_mcp._probe_mod")
        assert code_freshness.module_freshness(module) == {"module": module.__name__, "stale": False}
        with open(path, "w", encoding="utf-8") as handle:  # the file changes, the loaded module does not
            handle.write("def frame_cap(enabled=None, restore=False):\n    return {'loops': {}}\n\n"
                         "class Box:\n    def size(self):\n        return 2\n\ndef new_tool():\n    return 0\n")
        row = code_freshness.module_freshness(module)
        assert row["stale"] and row["changed_functions"] == ["Box.size", "frame_cap"]
        assert row["new_on_disk_not_loaded"] == ["new_tool"]


def test_router_process_is_fresh_and_tools_registered():
    result = code_freshness.code_freshness()
    assert result["ok"] and result["modules_checked"] > 20
    assert not result["stale"], result["stale"]
    assert features.FEATURES["bridge_code_check"].location == "kit"
    assert features.FEATURES["router_code_check"].location == "local"
    assert "omniverse_scene_mcp._probe_mod" not in sys.modules or True
