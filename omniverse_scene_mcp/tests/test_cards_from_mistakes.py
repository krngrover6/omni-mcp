"""Wrong quiz answers become flashcards: one per question, with the right answer, the why and why the pick was wrong."""

from __future__ import annotations

import os
import tempfile

from omniverse_scene_mcp import features, study_memory
from omniverse_scene_mcp.exam.progress import ProgressStore


def _record(store: ProgressStore, qid: str, chosen: list[str], correct: list[str], ok: bool) -> None:
    store.record_answer(qid, domain="Data Modeling", objective_ids=["5.2"], chosen=chosen, correct=correct,
                        is_correct=ok, source="quiz")


def test_wrong_answers_become_one_card_each_and_later_right_answers_are_skipped():
    old = os.environ.get("OMNIVERSE_EXAM_PREP_DIR")
    old_memory = os.environ.get("OMNIVERSE_MCP_MEMORY_DIR")
    os.environ["OMNIVERSE_EXAM_PREP_DIR"] = tempfile.mkdtemp()
    os.environ["OMNIVERSE_MCP_MEMORY_DIR"] = tempfile.mkdtemp()
    try:
        store = ProgressStore()
        _record(store, "dm-013", ["0", "2"], ["0", "1"], False)
        _record(store, "comp-012", ["1"], ["2"], False)
        _record(store, "comp-012", ["2"], ["2"], True)  # fixed later: no card
        preview = study_memory.cards_from_mistakes()
        assert preview["dry_run"] and len(preview["new_cards"]) == 1, preview
        card = preview["new_cards"][0]
        assert card["front"].startswith("[dm-013] Which statements about attribute variability")
        assert "Right: A, B." in card["back"] and "You picked C: Variability is about time" in card["back"]
        assert study_memory._load("cards") == []  # preview wrote nothing
        done = study_memory.cards_from_mistakes(dry_run=False)
        assert len(done["added_ids"]) == 1
        again = study_memory.cards_from_mistakes()
        assert not again["new_cards"] and again["skipped"][0]["why"] == "already a flashcard"
        auto = study_memory.card_for_wrong_answer("dm-013", [2])
        assert auto["ok"] and not auto["added"]
        fresh = study_memory.card_for_wrong_answer("comp-033", [0])
        assert fresh["added"] and len(study_memory._load("cards")) == 2
        assert "auto" in study_memory._load("cards")[-1]["tags"]
    finally:
        if old_memory is not None:
            os.environ["OMNIVERSE_MCP_MEMORY_DIR"] = old_memory
        if old is None:
            os.environ.pop("OMNIVERSE_EXAM_PREP_DIR", None)
        else:
            os.environ["OMNIVERSE_EXAM_PREP_DIR"] = old


def test_registered_as_a_writing_tool():
    assert features.FEATURES["cards_from_mistakes"].mutates
