"""guide_cards: the reading guides' own "Guess first" / "Say it back" boxes and their Answer boxes as flashcards.

Every guide in exam-prep/reading-guides/ writes a question box (class "box say") directly followed by an answer box
(class "box ans"). Those pairs become cards for the personal card box (card_due / card_answer), tagged
"guide-NN". Preview by default; dry_run=False adds them (a card with the same front is replaced, its box kept).
Reads the HTML files only.
"""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

GUIDES = Path(__file__).resolve().parents[3] / "exam-prep" / "reading-guides"
# The question part may not run over another box (a "Say it back" box with no Answer after it would otherwise
# swallow the next question: seen on guide 19, 2026-12-11).
_PAIR = re.compile(r'<div class="box (?:say|exam)">((?:(?!<div class="box).)*?)</div>\s*<div class="box ans">'
                   r'((?:(?!<div class="box).)*?)</div>', re.S)
_LABEL = re.compile(r'^\s*<b class="t">.*?</b>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _plain(fragment: str) -> str:
    fragment = _LABEL.sub("", fragment, count=1)
    fragment = re.sub(r"<br\s*/?>|</li>|</p>", " ", fragment)
    text = html.unescape(_TAG.sub("", fragment))
    return " ".join(text.split())


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


def _guides(root: Path) -> list[Path]:
    files = [p for p in root.glob("*.html") if re.match(r"^\d+_", p.name)]
    return sorted(files, key=lambda p: int(p.name.split("_", 1)[0]))


def _pairs(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    for q, a in _PAIR.findall(text):
        front, back = _plain(q), _plain(a)
        if len(front) >= 8 and len(back) >= 2:
            out.append({"front": _cut(front, 300), "back": _cut(back, 800)})
    return out


def guide_cards(guide: Any = None, dry_run: Any = True, limit: Any = 60, guides_root: Any = None) -> dict[str, Any]:
    """Flashcards from a reading guide's own question + Answer boxes. guide: its number (19) or part of its name
    ("Instancing"); none = list every guide with how many cards it has. Preview by default; dry_run=False adds
    them to your card box, tag guide-NN (then card_due(tag='guide-19'))."""
    root = Path(guides_root) if guides_root else GUIDES
    if not root.is_dir():
        return {"ok": False, "error": f"Reading-guide folder not found: {root}"}
    files = _guides(root)
    if guide is None or guide == "":
        rows = [{"guide": int(p.name.split("_", 1)[0]), "file": p.name, "cards": len(_pairs(p))} for p in files]
        return {"ok": True, "guides": rows, "total": sum(r["cards"] for r in rows),
                "next_step": "guide_cards(guide=19) previews one guide's cards; dry_run=False adds them."}
    key = str(guide).strip().lower()
    match = [p for p in files if p.name.split("_", 1)[0] == key] or [p for p in files if key in p.name.lower()]
    if not match:
        return {"ok": False, "error": f"No guide matches {guide!r}; call guide_cards() for the list"}
    path = match[0]
    num = path.name.split("_", 1)[0]
    cards = _pairs(path)[:max(1, int(limit))]
    out = {"ok": True, "guide": path.name, "cards": len(cards), "tag": f"guide-{num}",
           "preview": cards[:5]}
    if not cards:
        out["plain"] = "This guide has no question + Answer box pairs (its quizzes keep answers elsewhere)."
        return out
    if dry_run is not False:
        out["next_step"] = f"guide_cards(guide={num}, dry_run=False) adds them; then card_due(tag='guide-{num}')"
        return out
    from . import study_memory as sm
    added = 0
    for c in cards:
        r = sm.add_card(c["front"], c["back"], tags=[f"guide-{num}"], source=f"reading guide {path.stem}",
                        dry_run=False)
        added += bool(r.get("ok"))
    out.update({"added": added, "plain": f"added {added} card(s); card_due(tag='guide-{num}') to practise"})
    return out
