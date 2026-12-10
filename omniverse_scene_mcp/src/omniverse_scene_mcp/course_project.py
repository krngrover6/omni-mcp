"""Hands-on helpers for the microduck project in NVIDIA's "Getting Started With Isaac Sim" (6.2) course.

NVIDIA ships finished scenes ("milestones") next to the course: authoring-04-end.usda, sdg-02-end.usda,
building-05-end.usda, sil-02-start.usda ... The START file of a later lesson is the finished state of the lesson
before it. Each hands-on page also says which file you save (File > Save As ... `my_toys.usda`).

course_milestone_diff(lesson, mine=None): your saved file vs NVIDIA's finished file for that lesson, as composed
scenes (scene_compare under the hood), turned around into "what NVIDIA's answer has that yours does not yet".

course_where_am_i(mine): which milestone your file is closest to = which lesson you are at, with the next lesson.

Both read files only; they never open or change the scene in Isaac Sim. Save your work first (the page's own
File > Save As step), because they read the file on disk.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from . import composer_review as cr
from . import isaac_course as ic

PREFIX = {"building": "building", "authoring": "authoring", "sdg": "sdg", "sil": "sil"}
_MILESTONE = re.compile(r"^(building|authoring|sdg|sil)-([0-9]+[a-z0-9]*)-(?:[a-z]+-)?(start|end)\.usda$")
_SAVE_AS = re.compile(r"`(~/microduck/[^`]+\.usda?|[\w./-]+\.usda?)`")


def _milestones(duck: Path) -> list[dict]:
    out = []
    for p in sorted(duck.rglob("*.usda")):
        m = _MILESTONE.match(p.name)
        if m:
            out.append({"module": m.group(1), "lesson": m.group(2), "kind": m.group(3), "path": p})
    return out


def _lesson_num(stem: str) -> str:
    m = re.match(r"^([0-9]+[a-z0-9]*)", stem)
    return m.group(1) if m else stem


def _order(num: str) -> tuple:
    m = re.match(r"^(\d+)(.*)$", num)
    return (int(m.group(1)), m.group(2)) if m else (999, num)


def _answer_for(module: str, num: str, duck: Path, setup_page: bool = False) -> tuple[Path | None, str]:
    """NVIDIA's finished state of lesson <num>: its own -end file; for a 'before you start' page its own -start
    file (the setup MAKES the start state); else the NEAREST later milestone (a next lesson's -start = the state
    before it; a later lesson's -end also holds that lesson's work, said so)."""
    ms = [m for m in _milestones(duck) if m["module"] == module]
    end = [m for m in ms if m["lesson"] == num and m["kind"] == "end"]
    if end:
        return end[0]["path"], f"{end[0]['path'].name} (NVIDIA's end of this lesson)"
    own_start = [m for m in ms if m["lesson"] == num and m["kind"] == "start"]
    if setup_page and own_start:
        return own_start[0]["path"], f"{own_start[0]['path'].name} (the state this setup page builds)"
    later = sorted((m for m in ms if _order(m["lesson"]) > _order(num)),
                   key=lambda m: (_order(m["lesson"]), m["kind"] == "end"))
    if not later:
        return None, ""
    m = later[0]
    if m["kind"] == "start":
        return m["path"], f"{m['path'].name} (start of lesson {m['lesson']} = NVIDIA's finished state before it)"
    return m["path"], (f"{m['path'].name} (end of lesson {m['lesson']}: ALSO holds the work of the lessons after "
                       "this one, so expect extra 'missing in yours' lines from them)")


# The file a module keeps working in when a page has no Save As step of its own.
WORKING_FILE = {"sdg": "synthetic-data/playroom_sdg.usda", "building": "robot-import/my_microduck.usda"}


# "Save it as", "Save the stage as", "Save to", "save it beside it as" (up to 3 small words in between)
_SAVE_VERB = re.compile(r"\b[Ss]ave[sd]?(?:\s+[a-z]+){0,3}?\s+(?:as|to|into)\b")
# where a module's files live in ~/microduck (a bare `06-sensors.usda` "in the same folder" goes here)
MODULE_FOLDER = {"building": "robot-import", "authoring": "authoring", "sdg": "synthetic-data", "sil": "sil"}


def _saved_files(page: Path, duck: Path) -> list[dict]:
    """Every file a page tells you to save: only what comes AFTER 'Save ... as/to' counts (a sentence that opens
    NVIDIA's authoring-04-end.usda and saves it as playroom_backdrop.usda gives the backdrop), placeholders like
    <your_object> are skipped."""
    module = next((k for k, v in ic.MODULES.items() if v == page.parent.name), "")
    out, seen = [], set()
    for i, line in enumerate(page.read_text(encoding="utf-8", errors="replace").splitlines()):
        m = _SAVE_VERB.search(line)
        if not m:
            continue
        sentence = re.split(r"(?<=[.!?])\s|\(", line[m.end():], maxsplit=1)[0]   # same sentence, not "(the supplied ...)"
        refs = _SAVE_AS.findall(sentence)
        if not refs or "<" in refs[0] or refs[0] in seen:      # only the FIRST file after the verb is the save
            continue
        ref = refs[0]
        seen.add(ref)
        row = {"course_name": ref, "line": i + 1}
        if ref.startswith("~/microduck/"):
            row["path"] = duck / ref.split("~/microduck/", 1)[1]
        elif "/" in ref:                                     # work/my_robot_01_import.usd: the page names no root
            hits = list(duck.rglob(os.path.basename(ref)))
            row["path"] = hits[0] if hits else duck / MODULE_FOLDER.get(module, "") / ref
            row["folder_not_stated"] = True
        else:
            row["path"] = duck / MODULE_FOLDER.get(module, "") / ref
        out.append(row)
    return out


def _saved_file(page: Path, duck: Path) -> Path | None:
    """The page's first saved SCENE file (the one to compare with NVIDIA's milestone)."""
    files = _saved_files(page, duck)
    return files[0]["path"] if files else None


def course_milestone_diff(lesson: str, mine: Any = None, max_lines: int = 40,
                          course_root: Any = None, microduck: Any = None) -> dict[str, Any]:
    """Read-only: what NVIDIA's finished file for a lesson has that your saved file does not (and the other way)."""
    clone = ic.course_clone(course_root)
    page = ic._find_page(clone, str(lesson))
    if not page:
        return {"ok": False, "error": f"No course page matches {lesson!r}", "hint": "e.g. 'authoring/04'"}
    duck = ic.microduck_root(microduck)
    module = next((k for k, v in ic.MODULES.items() if v == page.parent.name), "")
    if module not in PREFIX:
        return {"ok": False, "error": f"{module or page.parent.name} has no milestone files (only building, "
                                      "authoring, sdg, sil do)"}
    num = _lesson_num(page.stem)
    answer, why = _answer_for(module, num, duck, setup_page="before-you-start" in page.stem)
    if not answer:
        return {"ok": False, "lesson": f"{module}/{page.stem}",
                "error": "NVIDIA ships no finished file at or after this lesson in this module",
                "milestones": sorted(m["path"].name for m in _milestones(duck) if m["module"] == module)}
    if mine:
        mine_path = Path(os.path.expanduser(str(mine)))
        if str(mine).startswith("~/microduck/"):
            mine_path = duck / str(mine).split("~/microduck/", 1)[1]
    else:
        mine_path = _saved_file(page, duck)
        if mine_path is None and module in WORKING_FILE:
            mine_path = duck / WORKING_FILE[module]
        if mine_path is None:
            return {"ok": False, "lesson": f"{module}/{page.stem}", "answer_file": str(answer),
                    "error": "this page has no File > Save As step: give mine='<your file>'"}
    if not mine_path.exists():
        return {"ok": False, "lesson": f"{module}/{page.stem}", "your_file": str(mine_path),
                "answer_file": str(answer),
                "error": "your file is not saved yet (the page's File > Save As step) or has another name",
                "hint": "save it, or pass mine='<path>'"}
    try:
        res = cr.scene_compare(str(mine_path), str(answer), max_lines=max_lines)
    except Exception as exc:  # noqa: BLE001  (a file USD cannot read)
        return {"ok": False, "your_file": str(mine_path), "answer_file": str(answer),
                "error": f"USD could not open a file: {str(exc).strip().splitlines()[-1][:300]}"}
    if not res.get("ok"):
        return {**res, "your_file": str(mine_path), "answer_file": str(answer)}
    changes = res.get("lines") or []
    turned = []
    for line in changes:
        s = str(line)
        s = re.sub(r"^added\b", "missing in yours (NVIDIA has it):", s)
        s = re.sub(r"^removed\b", "extra in yours (not in NVIDIA's):", s)
        turned.append(s)
    same = not changes
    page_lines = page.read_text(encoding="utf-8", errors="replace").splitlines()
    hints = [{"difference": d, **h} for d in turned for h in [_page_hint(d, page_lines)] if h]
    return {"ok": True, "lesson": f"{module}/{page.stem}", "your_file": str(mine_path), "answer_file": str(answer),
            "answer_is": why, "same": same, "nvidia_note": _doc(duck, answer.name),
            "differences": turned[:max_lines],
            "how_the_page_says": hints[:max_lines],
            "counts": {"missing_in_yours": res.get("added"), "extra_in_yours": res.get("removed"),
                       "values_differ": res.get("prims_with_changed_values"), "moved": res.get("prims_moved_in_world")},
            "read_as": "A = your file, B = NVIDIA's answer: 'added' = only in NVIDIA's, 'removed' = only in yours, "
                       "'a -> b' = your value -> NVIDIA's value",
            "plain": ("your file matches NVIDIA's finished scene" if same else
                      f"vs {answer.name}: {res.get('added')} prim(s) missing in yours, {res.get('removed')} extra, "
                      f"{res.get('prims_with_changed_values')} with other values")}


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _page_hint(diff: str, lines: list[str]) -> dict | None:
    """The line on the lesson page that tells you how to make this difference go away: a line naming the prim
    AND the property wins, then the property, then the prim ('PingPong' also finds 'ping-pong ball')."""
    paths = re.findall(r"(/[A-Za-z_][\w/]*)", diff)
    prim = paths[0].rstrip("/").rsplit("/", 1)[-1] if paths else ""
    prop = next((p for p in re.findall(r"\b([a-z][\w]*(?::[\w]+)+)\b", diff)), "")
    if "active" in diff and not prop:
        prop = "activ"                                        # Activate / active / inactive
    if not prim and not prop:
        return None
    section, best, best_score = "", None, 0
    for i, line in enumerate(lines):
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            continue
        flat = _squash(line)
        score = ((4 if paths and paths[0] in line else 0)            # the exact prim path beats a word
                 + (2 if prim and _squash(prim) in flat else 0) + (1 if prop and _squash(prop) in flat else 0))
        if score > best_score:
            best, best_score = (i, section, line), score
            if score == 7:
                break
    if not best:
        return None
    i, sec, line = best
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", ic._clean(line.strip()))
    return {"section": sec, "line": i + 1, "page_says": text[:300]}


def _prim_set(path: Path) -> dict[str, Any]:
    """prim path -> its composed facts (type, values, material, world position ...), app-view prims left out."""
    stage = cr._open(str(path))
    snap = cr._snapshot(stage, None)
    return {p: repr(v) for p, v in snap.items() if not p.startswith(("/OmniverseKit", "/Render"))}


def _match(yours: dict, theirs: dict) -> float:
    """Shared prims count 0.5, shared prims with the SAME values count 1, over all prims of both."""
    union = set(yours) | set(theirs)
    if not union:
        return 0.0
    shared = set(yours) & set(theirs)
    same = sum(yours[p] == theirs[p] for p in shared)
    return (0.5 * len(shared) + 0.5 * same) / len(union)


def course_where_am_i(mine: str, microduck: Any = None, course_root: Any = None) -> dict[str, Any]:
    """Read-only: which NVIDIA milestone your saved file is closest to (shared prims), so which lesson you are at."""
    duck = ic.microduck_root(microduck)
    p = Path(os.path.expanduser(str(mine)))
    if str(mine).startswith("~/microduck/"):
        p = duck / str(mine).split("~/microduck/", 1)[1]
    if not p.exists():
        return {"ok": False, "error": f"file not found: {p}"}
    try:
        yours = _prim_set(p)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"cannot open your file: {exc}"}
    scores = []
    for m in _milestones(duck):
        try:
            theirs = _prim_set(m["path"])
        except Exception:  # noqa: BLE001
            continue
        if not theirs:
            continue
        scores.append({"milestone": m["path"].name, "module": m["module"], "lesson": m["lesson"], "kind": m["kind"],
                       "match": round(_match(yours, theirs), 3),
                       "only_in_milestone": len(set(theirs) - set(yours)),
                       "only_in_yours": len(set(yours) - set(theirs)),
                       "values_differ": sum(yours[q] != theirs[q] for q in set(yours) & set(theirs))})
    if not scores:
        return {"ok": False, "error": f"no milestone files under {duck}"}
    # best match first; on a tie the LATER lesson wins (an end file holds everything its start file has)
    scores.sort(key=lambda s: -s["match"])
    top = scores[0]["match"]
    tied = [s for s in scores if abs(s["match"] - top) < 1e-9]
    # several milestones can hold the SAME scene (sdg-06-end = "the start playroom unchanged"): the scene alone
    # cannot say which of those lessons you did, so take the EARLIEST and say so
    tied.sort(key=lambda s: (s["module"] != scores[0]["module"], _order(s["lesson"]), s["kind"] == "end"))
    best = tied[0]
    same_as = [s["milestone"] for s in tied if s is not best and s["module"] == best["module"]]
    if top < 0.2:
        return {"ok": True, "your_file": str(p), "closest": best, "where": None, "next_lesson": None,
                "plain": f"your file does not look like any of NVIDIA's milestone scenes (best {round(top * 100)}% "
                         f"with {best['milestone']}): it is probably an asset (the robot or a prop), not the "
                         "lesson's scene; give the scene file you saved"}
    clone = ic.course_clone(course_root)
    folder = ic.MODULES.get(best["module"], "")
    pages = sorted(p.stem for p in (clone / "docs" / folder).glob("*.md") if p.stem != "index")
    here = next((s for s in pages if _lesson_num(s) == best["lesson"]), None)
    if best["kind"] == "end" and here in pages:
        i = pages.index(here)
        nxt = pages[i + 1] if i + 1 < len(pages) else None
        where = f"you have finished {best['module']}/{here}"
    else:
        nxt = here
        where = f"you are at the start of {best['module']}/{here}"
    out = {"ok": True, "your_file": str(p), "closest": best, "runner_up": [s for s in scores if s is not best][:2],
           "where": where, "next_lesson": f"{best['module']}/{nxt}" if nxt else None,
           "nvidia_note": _doc(duck, best["milestone"]),
           "plain": f"{where} (match {round(best['match'] * 100)}% with {best['milestone']}: "
                    f"{best['only_in_milestone']} prims only in NVIDIA's, {best['only_in_yours']} only in yours, "
                    f"{best['values_differ']} with other values)"
                    + (f"; next: {best['module']}/{nxt}" if nxt else "")}
    if same_as:
        out["same_scene_as"] = same_as
        out["plain"] += (f". NOTE: {', '.join(same_as)} hold the SAME scene, so the file alone cannot say whether "
                         "you did those lessons too (they change no scene, only scripts/results)")
    return out


def _doc(duck: Path, name: str) -> str:
    """NVIDIA's own note at the top of a milestone file (the layer doc string)."""
    hit = next((p for p in duck.rglob(name)), None)
    if not hit:
        return ""
    m = re.search(r'doc\s*=\s*"""(.*?)"""', hit.read_text(encoding="utf-8", errors="replace")[:6000], re.S)
    return " ".join(m.group(1).split())[:600] if m else ""


def course_project_status(with_diff: bool = False, module: Any = None, course_root: Any = None,
                          microduck: Any = None) -> dict[str, Any]:
    """Read-only project dashboard: every file the course tells you to save, lesson by lesson: saved yet?
    when? size? With with_diff=True each saved scene is also compared with NVIDIA's milestone for its lesson
    (slower: opens both)."""
    import datetime as _dt
    clone = ic.course_clone(course_root)
    if not clone.is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}"}
    duck = ic.microduck_root(microduck)
    rows, saved, total = [], 0, 0
    for key, page in ic._lessons(clone):
        if module and key != str(module):
            continue
        for f in _saved_files(page, duck):
            total += 1
            p = f["path"]
            row = {"lesson": f"{key}/{page.stem}", "file": f["course_name"], "line": f["line"],
                   "saved": p.exists()}
            if p.exists():
                saved += 1
                st = p.stat()
                row["modified"] = _dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                row["kb"] = round(st.st_size / 1024, 1)
                if with_diff and p.suffix == ".usda" and key in PREFIX:
                    d = course_milestone_diff(f"{key}/{page.stem}", mine=str(p), max_lines=3,
                                              course_root=course_root, microduck=microduck)
                    row["vs_nvidia"] = (d.get("plain", "")
                                        if d.get("ok") else d.get("error"))
            rows.append(row)
    nxt = next((r for r in rows if not r["saved"]), None)
    return {"ok": True, "files": rows, "saved": saved, "total": total,
            "next_file_to_make": nxt,
            "note": "a file can exist because a TOOL TEST built it (my_microduck.usda was built by course_run on "
                    "2026-12-10), not because you did the lesson: course_progress tracks what you studied",
            "plain": f"{saved} of {total} course files saved"
                     + (f"; next: {nxt['file']} ({nxt['lesson']}, page line {nxt['line']})" if nxt else "")}
