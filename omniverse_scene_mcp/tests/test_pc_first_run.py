"""pc_first_run on a bare fake workspace: every row has a status, missing things come first with a fix."""

from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, pc_first_run


def test_pc_first_run_lists_missing_things_first_with_fixes():
    root = Path(tempfile.mkdtemp())
    (root / "script.ps1").write_text('cd "C:\\Users\\old\\Omniverse"\n', encoding="utf-8")
    result = pc_first_run.pc_first_run(workspace=str(root), old_root="C:/Users/old/Omniverse")
    assert result["ok"] and result["read_only"] and result["to_do"] > 0, result
    rows = {r["item"]: r for r in result["rows"]}
    assert rows["Isaac Sim 6.1"]["status"] == "missing" and "Install Isaac Sim 6.1" in rows["Isaac Sim 6.1"]["fix"]
    assert rows[".mcp.json"]["status"] == "missing"
    assert rows["old absolute paths"]["status"] == "warn" and "1 file(s)" in rows["old absolute paths"]["detail"]
    statuses = [r["status"] for r in result["rows"]]
    assert statuses == sorted(statuses, key={"missing": 0, "warn": 1, "ok": 2}.get)
    assert all("fix" in r for r in result["rows"] if r["status"] != "ok")
    assert pc_first_run.CONTAINER_FOR_PORT[9903] == "usd-code-mcp"
    assert features.FEATURES["pc_first_run"].location == "local" and not features.FEATURES["pc_first_run"].mutates
