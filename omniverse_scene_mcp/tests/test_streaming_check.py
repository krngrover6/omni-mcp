"""streaming_ready_check: streaming layer found, base app, build, and a cache link whose target was deleted."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from omniverse_scene_mcp.streaming_check import streaming_ready_check

BASE = '''[package]
title = "My Editor"
version = "0.1.0"
[dependencies]
"omni.kit.uiapp" = {}
'''
STREAM = '''[package]
title = "My Editor Streaming"
template_name = "omni.streaming_configuration"
[dependencies]
"my_company.my_editor" = {}  # Application kit file
"omni.kit.livestream.app" = {}
[settings.app.exts]
folders.'++' = ["${app}/../exts"]
########
# BEGIN GENERATED PART (Remove from 'BEGIN' to 'END' to regenerate)
[settings.app.exts]
enabled = [
	"omni.kit.livestream.app-10.2.0",
	"omni.warp.core-1.12.0",
]
'''


def _project(dead_link: bool) -> Path:
    root = Path(tempfile.mkdtemp())
    apps = root / "source" / "apps"
    apps.mkdir(parents=True)
    (apps / "my_company.my_editor.kit").write_text(BASE, encoding="utf-8")
    (apps / "my_company.my_editor_streaming.kit").write_text(STREAM, encoding="utf-8")
    (root / "repo.toml").write_text('[repo_precache_exts]\napps = ["${root}/source/apps/'
                                    'my_company.my_editor_streaming.kit"]\n', encoding="utf-8")
    build = root / "_build" / "windows-x86_64" / "release"
    cache = build / "extscache"
    cache.mkdir(parents=True)
    (build / "kit").mkdir()
    (build / "my_company.my_editor_streaming.kit.bat").write_text("", encoding="utf-8")
    (cache / "omni.warp.core-1.12.0+110.1.2").mkdir()
    link = cache / "omni.kit.livestream.app-10.2.0+110.1.2.wx64.r.cp312"
    target = root / "downloads" / "livestream"
    target.mkdir(parents=True)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)
    if dead_link:
        target.rmdir()  # the download cache was cleaned: the link stays, its folder is gone
    return root


def test_dead_livestream_link_is_an_error_with_the_rebuild_fix():
    result = streaming_ready_check(str(_project(dead_link=True)), network=False)
    assert result["ok"] and result["verdict"] == "not ready"
    app = result["streaming_apps"][0]
    assert app["title"] == "My Editor Streaming" and app["base_app"] == "my_company.my_editor"
    assert app["built"] and app["in_precache_list"] and app["broken_count"] == 1
    assert "repo.bat build" in result["next_step"]
    assert result["network"] == {}


def test_healthy_project_is_ready():
    result = streaming_ready_check(str(_project(dead_link=False)), network=False)
    assert result["verdict"] == "ready", result["findings"]
    assert result["streaming_apps"][0]["broken_count"] == 0


def test_not_a_project():
    assert not streaming_ready_check(tempfile.mkdtemp(), network=False)["ok"]
