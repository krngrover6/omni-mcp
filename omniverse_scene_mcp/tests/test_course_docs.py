"""course_doc_search + course_page_windows on a small fake course clone (the real one is not in CI)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omniverse_scene_mcp import course_docs as cd  # noqa: E402
from omniverse_scene_mcp import isaac_course as ic  # noqa: E402

PAGE = '''# Your First Dataset

## Render Twenty Frames

We render the duck's camera.

```{code-block} bash
:class: copy-code run-code

cd ~/isaacsim
./python.sh ~/microduck/synthetic-data/scripts/render_first.py
```

**Check:** the golf ball has no box in first20.

## Unlabelled Golf Ball

The golf ball is unlabelled, so it never gets a box.

```{raw} html
<div>not a command</div>
```

## Talk to ROS 2

```bash
export ROS_DOMAIN_ID=42
export FASTDDS_BUILTIN_TRANSPORTS=SHM
isaac-ros activate
for s in 1 2 3; do
  ./python.sh sim_demo.py --seed $s
done
sha256sum -c policies/duck_walk.onnx.sha256
bash sweep_sim.sh 0.25
./isaac-sim.sh
```
'''


def _clone(tmp: str) -> Path:
    root = Path(tmp) / ic.COURSE_DIR_NAME
    docs = root / "docs" / ic.MODULES["sdg"]
    docs.mkdir(parents=True)
    (docs / "02-your-first-dataset-of-the-ball.md").write_text(PAGE, encoding="utf-8")
    return root


def test_search_finds_the_right_section():
    with tempfile.TemporaryDirectory() as tmp:
        root = _clone(tmp)
        r = cd.course_doc_search("why does the golf ball have no box", course_root=str(root))
        assert r["ok"] and r["hits"], r
        top = r["hits"][0]
        assert top["section"] in ("Unlabelled Golf Ball", "Render Twenty Frames"), top
        render = next(h for h in r["hits"] if h["section"] == "Render Twenty Frames")
        assert render["checks"] and "golf ball has no box" in render["checks"][0]
        assert not cd.course_doc_search("the a of", course_root=str(root))["ok"]


def test_page_windows_steps():
    with tempfile.TemporaryDirectory() as tmp:
        root = _clone(tmp)
        r = cd.course_page_windows("sdg/02", course_root=str(root), system="windows")
        assert r["ok"], r
        by = {s["course"].split("\n")[0]: s for s in r["steps"]}
        assert by["cd ~/isaacsim"]["status"] == "windows"
        assert by["export ROS_DOMAIN_ID=42"]["powershell"] == '$env:ROS_DOMAIN_ID = "42"'
        shm = by["export FASTDDS_BUILTIN_TRANSPORTS=SHM"]
        assert shm["status"] == "windows_changed" and "UDPv4" in shm["note"]
        assert by["isaac-ros activate"]["status"] == "linux_only"
        loop = by["for s in 1 2 3; do"]
        assert loop["status"] == "windows_changed" and "foreach" in loop["powershell"]
        assert "sim_demo.py" in loop["note"]
        assert "Get-FileHash" in by["sha256sum -c policies/duck_walk.onnx.sha256"]["powershell"]
        assert by["bash sweep_sim.sh 0.25"]["status"] == "linux_only"
        assert by["./isaac-sim.sh"]["powershell"].startswith("isaac-sim.bat")
        assert not any("not a command" in s["course"] for s in r["steps"])        # html blocks are skipped
        assert r["counts"]["linux_only"] == 2 and "Linux side" in r["plain"]
        whole = cd.course_page_windows(course_root=str(root), system="windows")
        assert whole["pages"][0]["linux_only"] == 2 and "need the Linux side" in whole["plain"]


def test_page_linux_steps():
    with tempfile.TemporaryDirectory() as tmp:
        root = _clone(tmp)
        r = cd.course_page_windows("sdg/02", course_root=str(root), system="linux")
        assert r["ok"] and r["system"] == "linux", r
        by = {s["course"].split("\n")[0]: s for s in r["steps"]}
        assert by["cd ~/isaacsim"]["status"] == "as_is"
        assert "same Linux PC" in by["export FASTDDS_BUILTIN_TRANSPORTS=SHM"]["note"]
        assert by["bash sweep_sim.sh 0.25"]["status"] == "as_is"
        assert by["./isaac-sim.sh"]["status"] == "as_is" and "start-isaacsim.sh" in by["./isaac-sim.sh"]["note"]
        assert sum(r["counts"].values()) == len(r["steps"]) and "Linux PC" in r["plain"]
        whole = cd.course_page_windows(course_root=str(root), system="linux")
        assert whole["ok"] and whole["pages"] and "Linux PC" in whole["plain"]
    nothing = lambda name: None  # noqa: E731  (a PC with nothing extra installed)
    assert cd.linux_form("isaac-ros activate", which=nothing)["status"] == "needs_install"
    assert "ros-jazzy" in cd.linux_form("ros2 topic list", which=nothing)["install"]
    assert cd.linux_form("ros2 topic list", which=lambda n: "/opt/ros/jazzy/bin/ros2")["status"] == "as_is"
    assert cd.linux_form("sudo apt install git-lfs", which=nothing)["status"] == "by_hand"
    assert cd.linux_form("echo 'source x' >> ~/.bashrc", which=nothing)["status"] == "by_hand"


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    assert FEATURES["course_doc_search"].location == "local"
    assert FEATURES["course_page_windows"].module == "course_docs"
