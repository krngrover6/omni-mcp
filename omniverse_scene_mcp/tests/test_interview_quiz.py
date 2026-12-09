"""interview_quiz / interview_answer: questions from the user's own projects, answers with key points."""
from __future__ import annotations

from omniverse_scene_mcp import features, interview_quiz


def test_quiz_then_answer():
    quiz = interview_quiz.interview_quiz(project="nova", count=2, seed=1)
    assert quiz["ok"] and len(quiz["questions"]) == 2
    assert all("answer" not in q and "points" not in q for q in quiz["questions"])
    answer = interview_quiz.interview_answer(quiz["questions"][0]["id"])
    assert answer["ok"] and answer["key_points"] and answer["model_answer"]
    assert not interview_quiz.interview_quiz(project="mars")["ok"]
    assert not interview_quiz.interview_answer("nope")["ok"]


def test_bank_is_well_formed():
    ids = [q["id"] for q in interview_quiz.QUESTIONS]
    assert len(ids) == len(set(ids)) >= 12
    for q in interview_quiz.QUESTIONS:
        assert q["q"].endswith(("?", ".")) and len(q["points"]) >= 3 and len(q["answer"]) > 100, q["id"]
    assert features.FEATURES["interview_answer"].location == "local"
