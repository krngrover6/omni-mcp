"""bridge_reload: the app runs its own reload script one moment later; the router waits for the result file."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

from omniverse_scene_mcp import bridge_reload, features


def _workspace() -> Path:
    root = Path(tempfile.mkdtemp())
    folder = root / "composer-study"
    folder.mkdir()
    # A stand-in reload script: writes the result file like the real one does at its end.
    (folder / "reload_composer_bridge.py").write_text(
        "import json, time, pathlib\n"
        "path = pathlib.Path(__file__).with_name('bridge-reload-result.json')\n"
        "path.write_text(json.dumps({'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'status': 'reloaded',\n"
        "    'self_tests': {'passed': ['a', 'b'], 'passed_not_listed': 3, 'failed': []}}))\n",
        encoding="utf-8")
    return root


def _with_root(root: Path):
    old = os.environ.get("OMNIVERSE_ROOT")
    os.environ["OMNIVERSE_ROOT"] = str(root)
    return old


def _restore(old):
    if old is None:
        os.environ.pop("OMNIVERSE_ROOT", None)
    else:
        os.environ["OMNIVERSE_ROOT"] = old


def test_reload_self_runs_the_apps_own_script_later_and_router_reads_it():
    root = _workspace()
    old = _with_root(root)
    try:
        async def scenario():
            since = __import__("time").strftime(bridge_reload.STAMP)
            reply = bridge_reload.bridge_reload_self("composer", delay_seconds=0.2)
            assert reply["ok"] and reply["scheduled"]
            assert not (root / "composer-study" / "bridge-reload-result.json").exists()  # not yet: runs later
            report = await bridge_reload.wait_for_result(bridge_reload.result_path("composer"), since, 5,
                                                         sleep=lambda _s: asyncio.sleep(0.1))
            return report

        report = asyncio.run(scenario())
        summary = bridge_reload.summarize("composer", report, 5)
        assert summary["ok"] and summary["status"] == "reloaded"
        assert summary["self_tests"] == {"passed": 5, "failed": 0}
    finally:
        _restore(old)


def test_reload_self_refuses_unknown_app_and_missing_script():
    root = _workspace()
    old = _with_root(root)
    try:
        assert not bridge_reload.bridge_reload_self("blender")["ok"]
        assert "not found" in bridge_reload.bridge_reload_self("isaac")["error"]  # no isaacsim-study folder here
    finally:
        _restore(old)


def test_old_result_is_not_taken_for_a_new_reload():
    path = Path(tempfile.mkdtemp()) / "bridge-reload-result.json"
    path.write_text(json.dumps({"started": "2026-12-02 17:34:44", "status": "reloaded"}), encoding="utf-8")
    later = asyncio.run(bridge_reload.wait_for_result(path, "2026-12-02 20:00:00", 0))
    assert later is None
    summary = bridge_reload.summarize("isaac", later, 90)
    assert summary["status"] == "no_result_yet" and "Script Editor" in summary["plain"]
    same = asyncio.run(bridge_reload.wait_for_result(path, "2026-12-02 17:34:44", 0))
    assert same["status"] == "reloaded"


def test_summaries_say_what_happened():
    kept = bridge_reload.summarize("isaac", {"status": "kept_old_bridge", "error": "AssertionError: x"}, 1)
    assert not kept["ok"] and "old bridge keeps running" in kept["plain"] and kept["error"].endswith("x")
    restart = bridge_reload.summarize("composer", {"status": "reloaded_restart_recommended",
                                                   "modules": {"ok": False, "plain": "2 modules kept from before"}}, 1)
    assert not restart["ok"] and restart["modules"] == "2 modules kept from before"


def test_registered_as_a_kit_feature_only():
    spec = features.FEATURES["bridge_reload_self"]
    assert spec.location == "kit" and spec.module == "bridge_reload"
    result = features.invoke("bridge_reload_self", {"app": "composer"})
    assert result.get("needs_bridge_update")  # the router itself never runs it: only the app's bridge does
