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


def test_answer_check_finds_covered_and_missed_points():
    good = interview_quiz.interview_answer_check(
        "factory-3", "The 56 fence references were identical, so I ticked instanceable on all 56 in FactoryProps. "
                     "USD made one prototype shared by 56 instances, and the prim count went from 30918 to 30694.")
    assert good["ok"] and good["score"] == "3/3" and good["verdict"] == "strong", good
    assert "56" in good["real_numbers_used"]
    weak = interview_quiz.interview_answer_check("factory-3", "I made the fences instanceable so it is faster now.")
    assert weak["ok"] and weak["missed"] and weak["verdict"] != "strong", weak
    assert not interview_quiz.interview_answer_check("factory-3", "too short")["ok"]


def test_answer_check_knows_other_words():
    result = interview_quiz.interview_answer_check(
        "nova-1", "I kept the converted nova_master.usd untouched and put my material changes as overs in a sublayer "
                  "nova_mat.usda, so a new CAD export can replace the master without losing them.")
    assert result["score"] == "3/3", result
