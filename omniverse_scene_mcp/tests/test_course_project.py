"""course_milestone_diff / course_where_am_i on tiny fake milestones (the real course files are not in CI)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from pxr import Usd  # noqa: F401
except ImportError:  # pragma: no cover
    raise unittest.SkipTest("pxr not available")

from omniverse_scene_mcp import course_project as cp  # noqa: E402
from omniverse_scene_mcp import isaac_course as ic  # noqa: E402

START = '''#usda 1.0
(
    defaultPrim = "World"
    doc = """SDG milestone sdg-00-start: the playroom."""
    metersPerUnit = 1
    upAxis = "Z"
)
def Xform "World"
{
    def Sphere "Golf"
    {
        double radius = 0.02
    }
    def Cube "Toy"
    {
    }
}
'''
END = START.replace("sdg-00-start: the playroom.", "sdg-02-end: golf ball labeled.").replace(
    "double radius = 0.02", 'double radius = 0.02\n        custom string course:class = "ball"')
PAGE = "# Your First Dataset\n\nWe render frames.\n\n## Label It\n\nGive `/World/Golf` the `course:class` ball.\n"


def _setup(tmp: str):
    duck = Path(tmp) / "microduck"
    ms = duck / "synthetic-data" / "milestones"
    ms.mkdir(parents=True)
    (ms / "sdg-00-start.usda").write_text(START, encoding="utf-8")
    (ms / "sdg-02-end.usda").write_text(END, encoding="utf-8")
    (duck / "synthetic-data" / "playroom_sdg.usda").write_text(START, encoding="utf-8")
    clone = Path(tmp) / ic.COURSE_DIR_NAME
    docs = clone / "docs" / ic.MODULES["sdg"]
    docs.mkdir(parents=True)
    for stem in ("00-before-you-start", "02-your-first-dataset", "03-randomization"):
        (docs / f"{stem}.md").write_text(PAGE, encoding="utf-8")
    return duck, clone


def test_milestone_diff_shows_what_is_missing():
    with tempfile.TemporaryDirectory() as tmp:
        duck, clone = _setup(tmp)
        r = cp.course_milestone_diff("sdg/02", course_root=str(clone), microduck=str(duck))
        assert r["ok"], r
        assert r["answer_file"].endswith("sdg-02-end.usda") and r["your_file"].endswith("playroom_sdg.usda")
        assert not r["same"] and any("course:class" in d for d in r["differences"]), r["differences"]
        assert r["nvidia_note"].startswith("SDG milestone sdg-02-end")
        hint = r["how_the_page_says"][0]
        assert hint["section"] == "Label It" and "/World/Golf" in hint["page_says"], r["how_the_page_says"]
        (duck / "synthetic-data" / "playroom_sdg.usda").write_text(END, encoding="utf-8")
        assert cp.course_milestone_diff("sdg/02", course_root=str(clone), microduck=str(duck))["same"]
        gone = cp.course_milestone_diff("sdg/02", mine=str(Path(tmp) / "nope.usda"),
                                        course_root=str(clone), microduck=str(duck))
        assert not gone["ok"] and "not saved yet" in gone["error"]


def test_where_am_i():
    with tempfile.TemporaryDirectory() as tmp:
        duck, clone = _setup(tmp)
        w = cp.course_where_am_i(str(duck / "synthetic-data" / "playroom_sdg.usda"),
                                 microduck=str(duck), course_root=str(clone))
        assert w["closest"]["milestone"] == "sdg-00-start.usda" and "start of sdg/00" in w["where"]
        (duck / "synthetic-data" / "playroom_sdg.usda").write_text(END, encoding="utf-8")
        w = cp.course_where_am_i(str(duck / "synthetic-data" / "playroom_sdg.usda"),
                                 microduck=str(duck), course_root=str(clone))
        assert "finished sdg/02" in w["where"] and w["next_lesson"] == "sdg/03-randomization"
        other = Path(tmp) / "robot.usda"
        other.write_text('#usda 1.0\ndef Xform "duck"\n{\n    def Xform "leg"\n    {\n    }\n}\n', encoding="utf-8")
        w = cp.course_where_am_i(str(other), microduck=str(duck), course_root=str(clone))
        assert w["where"] is None and "asset" in w["plain"]


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    assert FEATURES["course_milestone_diff"].module == "course_project"
    assert FEATURES["course_where_am_i"].location == "local"
    assert FEATURES["course_project_status"].module == "course_project"


def test_project_status_lists_saves():
    with tempfile.TemporaryDirectory() as tmp:
        duck, clone = _setup(tmp)
        page = clone / "docs" / ic.MODULES["sdg"] / "00-before-you-start.md"
        page.write_text(
            "# Setup\n\n"
            "3. Save a copy as `~/microduck/synthetic-data/playroom_sdg.usda`.\n"
            "Open `milestones/sdg-00-start.usda` and save it beside it as `backdrop.usda` (the supplied "
            "`other.usda` is the finished version).\n"
            "Save your file as `~/microduck/x/<your_object>.usda`.\n", encoding="utf-8")
        r = cp.course_project_status(course_root=str(clone), microduck=str(duck))
        names = [f["file"] for f in r["files"]]
        assert names == ["~/microduck/synthetic-data/playroom_sdg.usda", "backdrop.usda"], names
        assert r["files"][0]["saved"] and not r["files"][1]["saved"]
        assert r["next_file_to_make"]["file"] == "backdrop.usda" and r["plain"].startswith("1 of 2")
        d = cp.course_milestone_diff("sdg/00", course_root=str(clone), microduck=str(duck))
        assert d["answer_file"].endswith("sdg-00-start.usda") and d["same"], d
