"""exam_readiness: per NCP-OUSD objective, what you have STUDIED (your own notes pages), what you have been TESTED on
(quiz progress) and what is still blank, weighted by how much of the exam each objective is worth.

learning_exam_progress only knows quiz answers (3 so far), so it cannot see that the user finished whole Learn
OpenUSD modules (Beyond the Basics 13 lessons, Creating Composition Arcs, Data Exchange, ...). This reads the headings
of the user's notes pages in exam-prep/my-notes/*/index.html (each heading = one idea they were taught), maps every
heading to the exam objectives it covers (the blueprint's own keyword matcher, top matches only), joins the quiz
accuracy per objective and the flashcards due, and answers: which domains are covered, which objectives are still
blank (ordered by exam share), and what to do next (study / quiz / review). Read-only.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

_GENERIC = {"your lessons", "the big picture", "words to know", "your turn", "what i already did (without the words "
            "yet)", "summary", "key takeaways", "check yourself", "quick check"}
_HEADING = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
TOP_MATCHES = 1
# Notes folders that are not exam study (Isaac/robot side projects, tool memory).
_NOT_EXAM = ("isaac", "robot", "mcp-memory", "digital-twin")


def _notes_root() -> Path:
    return Path(__file__).resolve().parents[3] / "exam-prep" / "my-notes"


def _headings(page: Path) -> list[str]:
    try:
        text = page.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for raw in _HEADING.findall(text):
        heading = " ".join(html.unescape(_TAG.sub(" ", raw)).split())
        if heading and heading.lower() not in _GENERIC and len(heading) > 3:
            out.append(heading)
    return out


def studied_ideas(notes_root: Path | None = None) -> list[dict[str, Any]]:
    """Every idea heading in the notes pages, with the objectives it maps to."""
    from .exam import blueprint

    root = notes_root or _notes_root()
    ideas = []
    for page in sorted(root.glob("*/index.html")):
        if page.parent.name.lower().startswith(_NOT_EXAM):
            continue
        for heading in _headings(page):
            ids = blueprint.match_objectives(heading, limit=TOP_MATCHES)
            if ids:
                ideas.append({"notes": page.parent.name, "idea": heading, "objectives": ids})
    return ideas


def exam_readiness(notes_root: Any = None, brief: Any = True) -> dict[str, Any]:
    """Read-only: per exam domain and objective, what you studied (headings of your notes pages in
    exam-prep/my-notes), quiz accuracy, flashcards due, and the blank objectives worth the most exam share: what to
    study or quiz next. brief=False adds every objective with the note headings that matched it."""
    from .exam import bank, blueprint
    from .exam.progress import ProgressStore

    root = Path(str(notes_root)) if notes_root else _notes_root()
    ideas = studied_ideas(root)
    data = blueprint.blueprint()
    try:
        store = ProgressStore()
        summary = store.summary(known_domains=list(bank.DOMAINS))
        per_objective = {row["objective_id"]: row for row in store.objective_stats()} \
            if hasattr(store, "objective_stats") else {}
    except Exception:  # noqa: BLE001 - no progress file yet: studied-only view
        summary, per_objective = {"totals": {"answered": 0}}, {}
    weakest = {row["objective_id"]: row for row in summary.get("weakest_objectives", [])}
    per_objective = {**weakest, **per_objective}
    studied: dict[str, list[str]] = {}
    for idea in ideas:
        for oid in idea["objectives"]:
            studied.setdefault(oid, []).append(f"{idea['notes']}: {idea['idea']}")
    # The blueprint lists some objectives twice, word for word, under two domains (e.g. 1.8 and 6.2 "Diagnose why a
    # value authored in some layer is ignored"; 5.5 and 6.4 surprising renders). Each heading matches only ONE id,
    # so the twin looked blank (seen 2026-12-09: 11 such pairs). Same text = same study.
    twins: dict[str, list[str]] = {}
    for dom in data["domains"]:
        for obj in dom["objectives"]:
            twins.setdefault(" ".join(str(obj["text"]).lower().split()), []).append(obj["id"])
    for ids in twins.values():
        if len(ids) > 1:
            merged = [entry for oid in ids for entry in studied.get(oid, [])]
            if merged:
                for oid in ids:
                    studied[oid] = list(dict.fromkeys(merged))
    domains, blanks = [], []
    covered_share = total_share = 0.0
    for dom in data["domains"]:
        rows = []
        for obj in dom["objectives"]:
            oid = obj["id"]
            info = blueprint.objective(oid) or {}
            share = float(info.get("estimated_exam_pct", 0))
            quiz = per_objective.get(oid)
            seen = studied.get(oid, [])
            status = ("studied + tested" if seen and quiz else "studied" if seen else "tested only" if quiz else
                      "blank")
            total_share += share
            if seen:
                covered_share += share
            row = {"id": oid, "objective": obj["text"], "exam_pct": round(share, 2), "status": status,
                   "studied_in": seen[:3], "ideas": len(seen)}
            if quiz:
                row["quiz"] = {"answered": quiz.get("answered"), "accuracy": quiz.get("accuracy")}
            rows.append(row)
            if status == "blank":
                blanks.append(row)
        done = sum(1 for r in rows if r["status"] != "blank")
        domains.append({"domain": dom["name"], "weight_pct": dom["weight"], "objectives": len(rows),
                        "covered": done, "objectives_detail": rows})
    blanks.sort(key=lambda r: -r["exam_pct"])
    total_obj = sum(d["objectives"] for d in domains)
    covered_share = 100.0 * covered_share / total_share if total_share else 0.0
    covered_obj = sum(d["covered"] for d in domains)
    answered = int(summary.get("totals", {}).get("answered", 0) or 0)
    due = int(summary.get("due_count", 0) or 0)
    next_steps = []
    if blanks:
        next_steps.append("Study next (worth the most, nothing in your notes yet): " + "; ".join(
            f"{b['id']} {b['objective'][:70]}" for b in blanks[:3]))
    if answered < 50:
        next_steps.append(f"Only {answered} quiz answers so far: what you studied is not yet TESTED. "
                          "learning_exam_quiz(objective='<id>', count=5) on a studied objective turns notes into "
                          "exam points.")
    if due:
        next_steps.append(f"{due} review(s) due: learning_exam_review.")
    weak_domains = sorted(domains, key=lambda d: d["covered"] / max(1, d["objectives"]))[:2]
    plain = (f"Your notes cover {covered_obj} of {total_obj} objectives (~{covered_share:.0f}% of the exam by weight); "
             f"{answered} quiz answers. Thinnest domains: " + ", ".join(
                 f"{d['domain']} ({d['covered']}/{d['objectives']})" for d in weak_domains) + ".")
    return {"ok": True, "read_only": True, "plain": plain, "objectives_covered": covered_obj,
            "objectives_total": total_obj, "exam_share_covered_pct": round(covered_share),
            "quiz_answers": answered, "reviews_due": due, "next_steps": next_steps,
            "blank_objectives": [{k: b[k] for k in ("id", "objective", "exam_pct")} for b in blanks[:10]],
            "domains": [{k: d[k] for k in ("domain", "weight_pct", "objectives", "covered")} for d in domains],
            **({} if brief is not False else {"detail": domains}), "ideas_read": len(ideas), "notes_pages": sorted({i["notes"] for i in ideas}),
            "how_sure": "'studied' = a heading in your notes matched the objective's keywords (the best match per "
                        "heading): a good map, not a guarantee. NVIDIA publishes no pass mark."}
