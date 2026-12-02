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


def test_scene_layers_brief_drops_usual_fields_only():
    from omniverse_scene_mcp.server import _brief_layers

    full = {"ok": True, "layers": [{"strength_rank": 1, "display_name": "nova_opt.usda", "is_edit_target": False,
                                    "muted": False, "missing": False, "offset": {"offset": 0, "scale": 1},
                                    "permission_to_edit": True, "dirty": True},
                                   {"strength_rank": 2, "display_name": "nova_mat.usda", "is_edit_target": True,
                                    "muted": True, "offset": {"offset": 10, "scale": 1}, "permission_to_edit": False}]}
    brief = _brief_layers(full)
    first, second = brief["layers"]
    assert first == {"strength_rank": 1, "display_name": "nova_opt.usda", "is_edit_target": False, "dirty": True}
    assert second["muted"] is True and second["offset"] == {"offset": 10, "scale": 1}  # unusual values stay
    assert second["permission_to_edit"] is False and "brief=False" in brief["brief_note"]
    assert _brief_layers({"ok": False, "error": "x"}) == {"ok": False, "error": "x"}
