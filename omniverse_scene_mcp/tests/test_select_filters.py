"""scene_select by filter: only the Xforms named like the fences, never their Mesh rows (fake scene, offline)."""

from __future__ import annotations

import asyncio
from unittest.mock import patch


def _tool(app, name):
    return lambda **kw: asyncio.run(app._tool_manager.get_tool(name).run(kw))


def test_scene_select_filters_by_name_and_type():
    from omniverse_scene_mcp.server import build_server

    with patch.dict("os.environ", {"OMNIVERSE_MCP_PROFILE": "all"}):
        app = build_server()
    create, select = _tool(app, "scene_create"), _tool(app, "scene_select")
    create(path="/World/Fences", type_name="Xform", dry_run=False)
    for i in range(3):
        assert create(path=f"/World/Fences/MetalFencing_A2_{i}", type_name="Xform", dry_run=False)
        assert create(path=f"/World/Fences/MetalFencing_A2_{i}/MetalFencing_mesh", type_name="Mesh", dry_run=False)
    result = select(name_contains="MetalFencing", type_name="xform")
    assert result["selected"] == 3 and result["matched"] == 3, result
    assert all(p.rsplit("/", 1)[-1].startswith("MetalFencing_A2_") for p in result["examples"])
    assert select(type_name="Mesh", under="/World/Fences", limit=2)["truncated"] is True
    assert select(name_contains="NoSuchThing")["ok"] is False
    assert select()["ok"] is False  # no paths and no filter
