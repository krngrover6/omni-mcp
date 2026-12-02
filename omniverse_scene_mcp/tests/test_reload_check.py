"""reload_check.module_freshness: names modules a bridge hot-reload did not refresh (pure Python)."""

from __future__ import annotations

import tempfile
import types
from pathlib import Path

from omniverse_scene_mcp import reload_check


def _module(name: str, path: Path) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__file__ = str(path)
    return module


def test_fresh_reload_is_ok_and_kept_or_foreign_modules_are_named():
    root = Path(tempfile.mkdtemp()) / "omniverse_scene_mcp"
    root.mkdir()
    old_edit = _module("omniverse_scene_mcp.asset_edit", root / "asset_edit.py")
    old = {"omniverse_scene_mcp": _module("omniverse_scene_mcp", root / "__init__.py"),
           "omniverse_scene_mcp.asset_edit": old_edit}
    fresh = {"omniverse_scene_mcp": _module("omniverse_scene_mcp", root / "__init__.py"),
             "omniverse_scene_mcp.asset_edit": _module("omniverse_scene_mcp.asset_edit", root / "asset_edit.py"),
             "json": types.ModuleType("json")}
    result = reload_check.module_freshness(old, root, fresh)
    assert result["ok"] and result["modules"] == 2, result
    stale = dict(fresh, **{"omniverse_scene_mcp.asset_edit": old_edit})
    result = reload_check.module_freshness(old, root, stale)
    assert not result["ok"] and result["kept_from_before"] == ["omniverse_scene_mcp.asset_edit"]
    assert "Restart the app" in result["plain"]
    other = Path(tempfile.mkdtemp()) / "copy.py"
    foreign = dict(fresh, **{"omniverse_scene_mcp.kit_rpc": _module("omniverse_scene_mcp.kit_rpc", other)})
    result = reload_check.module_freshness(old, root, foreign)
    assert not result["ok"] and result["outside_source"][0].startswith("omniverse_scene_mcp.kit_rpc"), result
