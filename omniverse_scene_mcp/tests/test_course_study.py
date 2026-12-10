"""course_lesson_brief / course_glossary / course_progress on a small fake course clone."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omniverse_scene_mcp import course_study as cs  # noqa: E402
from omniverse_scene_mcp import isaac_course as ic  # noqa: E402

LESSON_01 = """---
pager-prev: 00-before-you-start
pager-next: 02-your-first-dataset
---

# Why the Duck Needs Perception

```{raw} html
:file: ../_includes/module-types/lecture.html
```

The duck must find the ball.

## A Seed

A seed fixes the random-number generator's starting value, so the same seed gives the same layout.
We use the articulation of the duck in many places.

**Predict:** What happens with the same seed twice?

:::{dropdown} Answer
The same layout.
:::

**Check:** the layouts match.
"""

LESSON_02 = """---
pager-prev: 01-why
pager-next: 03-next
---

# Your First Dataset

```{raw} html
:file: ../_includes/module-types/hands-on.html
```

We open `~/microduck/synthetic-data/playroom_sdg.usda` and score with `models/duck_ball_person.onnx`.
A **render product** is a camera plus a resolution that Replicator renders each step.

## Render

```{code-block} bash
./python.sh ~/microduck/synthetic-data/scripts/render_first.py
```

**Check:** the golf ball has no box. Then compare the runs with diff_labels.
"""


def _setup(tmp: str) -> tuple[Path, Path]:
    clone = Path(tmp) / ic.COURSE_DIR_NAME
    docs = clone / "docs" / ic.MODULES["sdg"]
    docs.mkdir(parents=True)
    (docs / "01-why.md").write_text(LESSON_01, encoding="utf-8")
    (docs / "02-your-first-dataset.md").write_text(LESSON_02, encoding="utf-8")
    (docs / "index.md").write_text("# Index\n", encoding="utf-8")
    duck = Path(tmp) / "microduck" / "synthetic-data"
    duck.mkdir(parents=True)
    (duck / "playroom_sdg.usda").write_text("#usda 1.0\n")
    return clone, Path(tmp) / "microduck"


def test_lesson_brief():
    with tempfile.TemporaryDirectory() as tmp:
        clone, duck = _setup(tmp)
        with mock.patch.object(ic, "microduck_root", lambda *a, **k: duck):
            b = cs.course_lesson_brief("sdg/02", course_root=str(clone))
        assert b["ok"] and b["title"] == "Your First Dataset" and b["kind"] == "hands-on"
        assert b["sections"] == ["Render"] and b["check_lines"] == 1
        status = {f["file"].split("/")[-1]: f["status"] for f in b["files"]}
        assert status["playroom_sdg.usda"] == "on disk" and status["render_first.py"] == "missing"
        assert "synthetic-data/models/duck_ball_person.onnx" in b["not_published"]
        assert "BLOCKED" in b["plain"] and b["previous"] == "01-why" and b["next"] == "03-next"
        assert "course_dataset_check(run_b=...)" in b["mcp_tools"]
        lecture = cs.course_lesson_brief("sdg/01", course_root=str(clone))
        assert lecture["kind"] == "lecture" and lecture["predict_questions"] == ["What happens with the same seed twice?"]
        assert "clicks in Isaac Sim only" in lecture["windows"]


def test_glossary():
    with tempfile.TemporaryDirectory() as tmp:
        clone, _ = _setup(tmp)
        g = cs.course_glossary("seed", course_root=str(clone))
        assert g["plain"].startswith("A seed fixes the random-number generator's starting value")
        assert g["definitions"][0]["lesson"] == "sdg/01-why" and g["first_used_in"] == "sdg/01-why"
        rp = cs.course_glossary("render product", course_root=str(clone))
        assert "camera plus a resolution" in rp["plain"]
        art = cs.course_glossary("articulation", course_root=str(clone))
        assert not art["definitions"] and art["used_like"] and "never defines" in art["plain"]
        assert "does not appear" in cs.course_glossary("quaternion", course_root=str(clone))["plain"]


def test_progress_mark_and_runs():
    with tempfile.TemporaryDirectory() as tmp:
        clone, _ = _setup(tmp)
        runs = Path(tmp) / "runs"
        runs.mkdir()
        (runs / "job.json").write_text(json.dumps({"command": "./python.sh ~/microduck/x/render_first.py"}))
        progress = Path(tmp) / "notes" / "progress.json"
        with mock.patch.object(cs, "PROGRESS_FILE", progress), mock.patch.object(ic, "_runs_dir", lambda: runs):
            p = cs.course_progress(course_root=str(clone))
            assert p["done"] == 0 and p["lessons"] == 2 and p["next_lesson"] == "sdg/01-why"
            assert p["script_runs"] == {"sdg/02-your-first-dataset": ["render_first.py"]}
            preview = cs.course_progress(mark="sdg/01", course_root=str(clone))
            assert "preview" in preview["change"] and not progress.exists()
            saved = cs.course_progress(mark="sdg/01", note="said back seeds", dry_run=False, course_root=str(clone))
            assert progress.exists() and saved["done"] == 1 and saved["next_lesson"] == "sdg/02-your-first-dataset"
            assert saved["modules"][0]["percent"] == 50
            back = cs.course_progress(unmark="sdg/01", dry_run=False, course_root=str(clone))
            assert back["done"] == 0


def test_cards_and_words():
    with tempfile.TemporaryDirectory() as tmp:
        clone, _ = _setup(tmp)
        c = cs.course_cards("sdg/01", course_root=str(clone))
        assert c["cards"] == 1 and c["preview"][0]["front"] == "What happens with the same seed twice?"
        assert c["preview"][0]["back"] == "The same layout." and "dry_run=False" in c["next_step"]
        from omniverse_scene_mcp import study_memory as sm
        with mock.patch.object(sm, "memory_dir", lambda: Path(tmp) / "mem"):
            (Path(tmp) / "mem").mkdir()
            added = cs.course_cards(module="sdg", dry_run=False, course_root=str(clone))
            assert added["added"] == 1
            cards = json.loads((Path(tmp) / "mem" / "cards.json").read_text(encoding="utf-8"))
            assert cards[0]["source"] == "isaac course sdg/01-why" and "isaac-course" in cards[0]["tags"]
        w = cs.course_words("sdg/02", course_root=str(clone))
        assert [x["word"] for x in w["words"]] == ["render product"]
        assert "camera plus a resolution" in w["words"][0]["means"]
        # a value list or a mid-sentence mention is not a definition
        assert not cs.course_glossary("layout", course_root=str(clone))["definitions"]


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    for name in ("course_lesson_brief", "course_glossary", "course_progress", "course_cards", "course_words"):
        assert FEATURES[name].module == "course_study"
