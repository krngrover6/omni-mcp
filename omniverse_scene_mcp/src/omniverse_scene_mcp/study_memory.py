"""Tested-code library and lesson log: what worked live, kept so it is reused instead of rewritten.

Two small JSON files in the workspace (exam-prep/my-notes/mcp-memory/), readable by the user and by any MCP client:
- snippets.json: code that ran live (name, tags, where and when it was seen working, a note). snippet_find searches
  them before new code is written; snippet_save statically checks the code with usd_code_verify first.
- lessons.json: things learned by testing in Composer / Isaac ("seen live"), optionally tied to scene_diagnose finding
  codes; scene_diagnose then shows the matching lesson under that finding.
Writes follow the MCP's rule: dry_run=True (the default) only shows what would be saved.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .exam.progress import workspace_root

MAX_CODE_CHARS = 20000
MAX_TEXT_CHARS = 2000
MAX_ENTRIES = 500
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,79}$")


def memory_dir() -> Path:
    configured = os.environ.get("OMNIVERSE_MCP_MEMORY_DIR", "").strip()
    return Path(configured) if configured else workspace_root() / "exam-prep" / "my-notes" / "mcp-memory"


def _load(kind: str) -> list[dict[str, Any]]:
    path = memory_dir() / f"{kind}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _save(kind: str, items: list[dict[str, Any]]) -> str:
    folder = memory_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}.json"
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(items, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(tmp, path)  # never a half-written file
    return str(path)


def _tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+", tags)
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("tags must be a list of words or a comma-separated string")
    return sorted({t.strip().lower() for t in tags if t.strip()})[:12]


def _text(value: Any, field: str, limit: int = MAX_TEXT_CHARS, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required")
    if len(value) > limit:
        raise ValueError(f"{field} is longer than {limit} characters")
    return value


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]+", text.lower()) if len(w) > 1}


def _score(query: set[str], *fields: str) -> int:
    score = 0
    for weight, field in zip((5, 3, 2, 1), fields):
        score += weight * len(query & _words(field))
    return score


# ------------------------------------------------------------------------------------------------ snippets
def save_snippet(name: str, code: str, tags: Any = None, note: Any = "", verified: Any = "",
                 dry_run: Any = True) -> dict[str, Any]:
    """Keep code that WORKED LIVE in the tested-code library (replaces an entry with the same name). verified says where
    and when it was seen working, e.g. "Isaac 6.1, 2026-11-20, robot_wasd.usda". The code is first checked with
    usd_code_verify (static); problems are shown and saving still needs dry_run=False."""
    from .code_verify import verify_code

    if not isinstance(name, str) or not _NAME.match(name.strip()):
        return {"ok": False, "error": "name: 1-80 letters, digits, spaces, _ . -"}
    try:
        code = _text(code, "code", MAX_CODE_CHARS, required=True)
        entry = {"name": name.strip(), "tags": _tags(tags), "note": _text(note, "note"),
                 "verified": _text(verified, "verified", 300, required=True)}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    check = verify_code(code, run=False)
    entry.update({"code": code, "saved": _dt.date.today().isoformat(),
                  "static_check": check.get("verdict"), "problems": [p["message"] for p in check.get("problems", [])][:5]})
    items = [s for s in _load("snippets") if s.get("name", "").lower() != entry["name"].lower()]
    replaced = len(items) < len(_load("snippets"))
    if len(items) >= MAX_ENTRIES:
        return {"ok": False, "error": f"the library is full ({MAX_ENTRIES} snippets); delete some by hand first"}
    plan = {"ok": True, "dry_run": dry_run is not False, "name": entry["name"], "replaces": replaced,
            "static_check": entry["static_check"], "problems": entry["problems"],
            "file": str(memory_dir() / "snippets.json")}
    if dry_run is not False:
        plan["next_step"] = "Call again with dry_run=False to save." + (
            " The static check found problems: fix them first unless they are known false alarms." if entry["problems"]
            else "")
        return plan
    plan["written"] = _save("snippets", items + [entry])
    return plan


def find_snippets(query: Any = "", tag: Any = None, limit: Any = 5) -> dict[str, Any]:
    """Search the tested-code library (code that worked live) by words and/or a tag. Look here BEFORE writing new code;
    the best matches come back with their full code, where they were verified, and notes."""
    if not isinstance(query, str):
        return {"ok": False, "error": "query must be text"}
    words = _words(query)
    wanted = tag.strip().lower() if isinstance(tag, str) and tag.strip() else None
    scored = []
    for item in _load("snippets"):
        if wanted and wanted not in item.get("tags", []):
            continue
        score = _score(words, item.get("name", ""), " ".join(item.get("tags", [])), item.get("note", ""),
                       item.get("code", "")[:3000]) if words else 1
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: -pair[0])
    count = max(1, min(20, int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 5))
    hits = [item for _, item in scored[:count]]
    return {"ok": True, "count": len(scored), "snippets": hits,
            "all_names": [s.get("name") for s in _load("snippets")][:60],
            "note": "Each snippet worked where 'verified' says; re-check paths with usd_code_verify(scene_file=...) "
                    "before using it on another scene." if hits else "No match: write the code, test it live, then "
                    "save it with snippet_save."}


# ------------------------------------------------------------------------------------------------ lessons
def add_lesson(title: str, lesson: str, seen: Any = "", tags: Any = None, codes: Any = None,
               dry_run: Any = True) -> dict[str, Any]:
    """Record something learned by testing live (title, the lesson in plain words, where/when it was seen). codes ties it
    to scene_diagnose finding codes (e.g. ["orient_not_keyable"]) so that finding shows the lesson."""
    try:
        entry = {"title": _text(title, "title", 120, required=True), "lesson": _text(lesson, "lesson", required=True),
                 "seen": _text(seen, "seen", 300), "tags": _tags(tags), "codes": _tags(codes),
                 "added": _dt.date.today().isoformat()}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    items = [x for x in _load("lessons") if x.get("title", "").lower() != entry["title"].lower()]
    replaced = len(items) < len(_load("lessons"))
    if len(items) >= MAX_ENTRIES:
        return {"ok": False, "error": f"the lesson log is full ({MAX_ENTRIES} lessons)"}
    plan = {"ok": True, "dry_run": dry_run is not False, "title": entry["title"], "replaces": replaced,
            "codes": entry["codes"], "file": str(memory_dir() / "lessons.json")}
    if dry_run is not False:
        plan["next_step"] = "Call again with dry_run=False to save."
        return plan
    plan["written"] = _save("lessons", items + [entry])
    return plan


def find_lessons(query: Any = "", code: Any = None, limit: Any = 8) -> dict[str, Any]:
    """Search the lesson log (things seen live in Composer / Isaac) by words, or by a scene_diagnose finding code."""
    if not isinstance(query, str):
        return {"ok": False, "error": "query must be text"}
    words = _words(query)
    wanted = code.strip().lower() if isinstance(code, str) and code.strip() else None
    scored = []
    for item in _load("lessons"):
        if wanted and wanted not in item.get("codes", []):
            continue
        score = _score(words, item.get("title", ""), " ".join(item.get("tags", [])), item.get("lesson", ""),
                       item.get("seen", "")) if words else 1
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: -pair[0])
    count = max(1, min(30, int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 8))
    return {"ok": True, "count": len(scored), "lessons": [item for _, item in scored[:count]]}


# ------------------------------------------------------------------------------------------------ flashcards
# Personal cards for the user's own weak spots (say-back mistakes from lessons), separate from the exam question bank.
# Leitner boxes: a right answer moves the card up one box (seen again later), a wrong one back to box 1 (tomorrow).
INTERVAL_DAYS = (1, 2, 4, 8, 16, 32)


def _today() -> _dt.date:
    return _dt.date.today()


def add_card(front: str, back: str, tags: Any = None, source: Any = "", dry_run: Any = True) -> dict[str, Any]:
    """Add a personal flashcard for one of YOUR weak spots (a question on the front, the answer on the back), e.g.
    front="What does uniform mean?", back="One value for all time: it cannot be animated." source = where the
    mistake happened (e.g. "Day 4 quiz"). Replaces a card with the same front."""
    try:
        entry = {"front": _text(front, "front", 300, required=True), "back": _text(back, "back", 800, required=True),
                 "tags": _tags(tags), "source": _text(source, "source", 200)}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    cards = _load("cards")
    old = next((c for c in cards if c.get("front", "").lower() == entry["front"].lower()), None)
    cards = [c for c in cards if c is not old]
    if len(cards) >= MAX_ENTRIES:
        return {"ok": False, "error": f"you already have {MAX_ENTRIES} cards"}
    entry.update({"id": (old or {}).get("id") or (max([c.get("id", 0) for c in cards] + [0]) + 1),
                  "box": (old or {}).get("box", 1), "due": (old or {}).get("due", _today().isoformat()),
                  "right": (old or {}).get("right", 0), "wrong": (old or {}).get("wrong", 0)})
    plan = {"ok": True, "dry_run": dry_run is not False, "card": {k: entry[k] for k in ("id", "front", "back", "tags")},
            "replaces": old is not None, "file": str(memory_dir() / "cards.json")}
    if dry_run is not False:
        plan["next_step"] = "Call again with dry_run=False to add it."
        return plan
    plan["written"] = _save("cards", cards + [entry])
    return plan


def due_cards(limit: Any = 5, tag: Any = None) -> dict[str, Any]:
    """Your personal flashcards due today, most overdue first: only the front is shown. Answer out loud (or say it back
    in one sentence), then call card_answer with the id and whether you were right."""
    today = _today().isoformat()
    wanted = tag.strip().lower() if isinstance(tag, str) and tag.strip() else None
    cards = [c for c in _load("cards") if c.get("due", today) <= today and (not wanted or wanted in c.get("tags", []))]
    cards.sort(key=lambda c: (c.get("due", today), c.get("box", 1)))
    count = max(1, min(20, int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 5))
    upcoming = sorted((c.get("due", today) for c in _load("cards") if c.get("due", today) > today))
    return {"ok": True, "due_count": len(cards),
            "cards": [{"id": c["id"], "front": c["front"], "box": c.get("box", 1), "tags": c.get("tags", [])}
                      for c in cards[:count]],
            "next_due": upcoming[0] if upcoming else None,
            "note": "Back sides are hidden on purpose: answer first, then card_answer shows the right answer."
            if cards else "Nothing due today."}


def answer_card(card_id: Any, correct: Any) -> dict[str, Any]:
    """Record your answer to a personal flashcard: correct=True moves it up a box (seen again later), False sends it
    back to box 1 (tomorrow). Shows the back of the card. Writes only your cards file."""
    if isinstance(card_id, bool) or not isinstance(card_id, int):
        return {"ok": False, "error": "card_id must be the card's number"}
    if not isinstance(correct, bool):
        return {"ok": False, "error": "correct must be true or false"}
    cards = _load("cards")
    card = next((c for c in cards if c.get("id") == card_id), None)
    if card is None:
        return {"ok": False, "error": f"No card {card_id}"}
    box = min(len(INTERVAL_DAYS), card.get("box", 1) + 1) if correct else 1
    card.update({"box": box, "due": (_today() + _dt.timedelta(days=INTERVAL_DAYS[box - 1])).isoformat(),
                 "right": card.get("right", 0) + int(correct), "wrong": card.get("wrong", 0) + int(not correct),
                 "last": _today().isoformat()})
    _save("cards", cards)
    return {"ok": True, "id": card_id, "front": card["front"], "back": card["back"], "box": box, "due": card["due"],
            "message": (f"Right! Next time: {card['due']}." if correct else
                        f"Not yet: here is the answer. You will see it again tomorrow ({card['due']}).")}


def lessons_for_codes(codes: set[str]) -> dict[str, list[dict[str, str]]]:
    """{finding code: [{title, lesson, seen}]} for scene_diagnose. Never raises."""
    out: dict[str, list[dict[str, str]]] = {}
    try:
        for item in _load("lessons"):
            for code in item.get("codes", []):
                if code in codes:
                    out.setdefault(code, []).append({k: item.get(k, "") for k in ("title", "lesson", "seen")})
    except Exception:  # noqa: BLE001 - lessons are extra; a broken file must not break a diagnosis
        return {}
    return out


# ------------------------------------------------------------------------------------------------ cards from mistakes
# A wrong quiz answer becomes a personal flashcard by itself (learning_exam_answer calls card_for_wrong_answer), and
# cards_from_mistakes turns older wrong answers from exam progress into cards (preview first). One card per question:
# source "quiz <id>", so answering wrong again never makes a second card (card_answer moves it as usual).
_LETTERS = "ABCDEFGH"


def _quiz_card(question: dict[str, Any], chosen: Any = None) -> dict[str, Any]:
    qid = question["id"]
    options = list(question.get("options") or [])
    answer = [int(a) for a in (question.get("answer") or [])]
    why = list(question.get("explanations") or [])
    front = " ".join(str(question.get("stem", "")).split())
    if question.get("usda"):
        front += " (It has .usda files: open it with learning_exam_review.)"
    letters = ", ".join(_LETTERS[i] for i in answer if i < len(_LETTERS))
    front = f"[{qid}] {front}"[:300]
    parts = [f"Right: {letters}."]
    for index in answer:
        if index < len(options):
            parts.append(f"{_LETTERS[index]}: {options[index]}" + (f" ({why[index]})" if index < len(why) else ""))
    picked = []
    for value in chosen or []:
        try:
            index = _LETTERS.index(str(value).upper()) if str(value).isalpha() else int(value)
        except (ValueError, TypeError):
            continue
        if index not in answer and index < len(options):
            picked.append(f"You picked {_LETTERS[index]}: {why[index] if index < len(why) else options[index]}")
    back = " ".join(parts + picked)[:800]
    tags = ["auto", "quiz"] + [str(o) for o in question.get("objective_ids", [])][:4]
    return {"front": front, "back": back, "tags": tags, "source": f"quiz {qid}"}


def _has_source(cards: list[dict[str, Any]], source: str) -> bool:
    return any(card.get("source") == source for card in cards)


def card_for_wrong_answer(question_id: str, chosen: Any = None) -> dict[str, Any]:
    """Called after a WRONG quiz answer: adds one flashcard for that question unless it already has one."""
    from .exam import bank

    question = bank._index().get(str(question_id))
    if question is None:
        return {"ok": False, "error": f"unknown question {question_id!r}"}
    card = _quiz_card(question, chosen)
    if _has_source(_load("cards"), card["source"]):
        return {"ok": True, "added": False, "note": "This question already has a flashcard; it comes back with card_due."}
    result = add_card(card["front"], card["back"], card["tags"], card["source"], dry_run=False)
    return {"ok": result.get("ok", False), "added": bool(result.get("ok")), "card_id": result.get("card", {}).get("id"),
            "note": "Saved as a flashcard: it comes back tomorrow with card_due."}


def cards_from_mistakes(limit: Any = 20, dry_run: Any = True) -> dict[str, Any]:
    """Turn your wrong practice-quiz answers (saved exam progress) into personal flashcards, one per question, skipping
    questions that already have a card or that you answered right later. Preview first; dry_run=False adds them. New
    wrong answers become cards by themselves (learning_exam_answer)."""
    from .exam import bank
    from .exam.progress import ProgressStore

    count = max(1, min(100, int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 20))
    history = ProgressStore().history(limit=500)
    latest: dict[str, dict[str, Any]] = {}
    for entry in history:  # newest first: the first one seen per question is its latest answer
        latest.setdefault(str(entry.get("question_id")), entry)
    cards = _load("cards")
    plan, skipped = [], []
    index = bank._index()
    for qid, entry in latest.items():
        if entry.get("is_correct"):
            continue
        question = index.get(qid)
        if question is None:
            skipped.append({"question": qid, "why": "not in the question bank any more"})
            continue
        card = _quiz_card(question, entry.get("chosen"))
        if _has_source(cards, card["source"]):
            skipped.append({"question": qid, "why": "already a flashcard"})
            continue
        plan.append(card)
    plan = plan[:count]
    result = {"ok": True, "dry_run": dry_run is not False, "new_cards": [{"front": c["front"], "back": c["back"]}
                                                                        for c in plan], "skipped": skipped}
    if dry_run is not False:
        result["plain"] = (f"{len(plan)} wrong answer(s) would become flashcards. Call again with dry_run=False."
                           if plan else "No wrong answers without a card: nothing to add.")
        return result
    added = []
    for card in plan:
        done = add_card(card["front"], card["back"], card["tags"], card["source"], dry_run=False)
        if done.get("ok"):
            added.append(done["card"]["id"])
    result.update({"added_ids": added, "plain": f"Added {len(added)} flashcard(s): card_due shows them."})
    return result
