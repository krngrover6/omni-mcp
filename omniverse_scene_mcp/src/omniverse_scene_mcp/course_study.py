"""Study helpers for NVIDIA's "Getting Started With Isaac Sim" (6.2) course, read from the LOCAL clone.

course_lesson_brief(lesson): one screen before you start a lesson: title, kind (hands-on / lecture), sections,
the Predict questions (answers hidden), how many Check lines, the files it uses and whether they are on this
laptop, files NVIDIA has not published yet, how many terminal steps run on Windows, reading time, the MCP tools
that check this lesson, and the previous / next lesson.

course_glossary(word): what a word means in the course, from the course's OWN sentences ("A seed fixes the
random-number generator's starting value"), earliest lesson first, with where it appears.

course_progress(mark=None): where you are. Lessons you marked done (a small JSON in your notes), lessons whose
scripts were run through course_run (shown apart: a tool test is not study), percent per module, and the next
lesson. mark='sdg/02' + dry_run=False records a lesson as studied.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
from pathlib import Path
from typing import Any

from . import course_docs as cdocs
from . import isaac_course as ic

PROGRESS_FILE = Path(__file__).resolve().parents[3] / "exam-prep" / "my-notes" / "isaac-sim-course" / "progress.json"
_FRONT = re.compile(r"^---\s*$")
_FILE_REF = re.compile(r"~/microduck/[\w./-]+\.(?:usda|usd|py|json|jsonl|onnx|yaml|csv|sh)\b")
_PREDICT = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?\*\*Predict(?: [^*]*)?:\*\*\s*(.*)$")
WPM = 180   # reading speed for a beginner, words per minute

# Which MCP tool checks what (by words on the page).
TOOL_HINTS = {
    "Snap to Limits": "robot_snap_to_limits",
    "pose error": "robot_pose_errors",
    "check_asset": "prop_check",
    "drop test": "prop_drop_test",
    "collider": "collider_fit_check",
    "Wrong Units": "scale_trap_check",
    "metersPerUnit": "units_check",
    "SimReady Validat": "simready_validate",
    "package_duck": "simready_package",
    "check_playroom": "scene_contract_check",
    "render_first": "course_dataset_check",
    "diff_labels": "course_dataset_check(run_b=...)",
    "split.py": "course_dataset_check(train=, val=)",
    "URDF": "robot_vs_source",
    "joint propert": "robot_joint_properties",
    "Fixed Base": "robot_test_stage",
    "camera_card": "camera_math",
    "IMU": "sensor_mount_check",  # whole word only (not maxIMUm)
    "walk_verdict": "sil_results",
    "sweep_table": "sil_results",
    "inspect_policy": "policy_inspect",
    ".onnx": "course_models_status",
    "python_server": "isaac_remote_check",
}


def _clone(course_root: Any = None) -> Path:
    return ic.course_clone(course_root)


def _front(text: str) -> dict:
    lines = text.splitlines()
    out = {}
    if lines and _FRONT.match(lines[0]):
        for line in lines[1:20]:
            if _FRONT.match(line):
                break
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip()
    return out


def _key(clone: Path, path: Path) -> str:
    module = path.parent.name
    short = next((k for k, v in ic.MODULES.items() if v == module), module)
    return f"{short}/{path.stem}"


def _ordered(clone: Path) -> list[tuple[str, Path]]:
    """Course order: modules in MODULES order, each module's pages by file name (00, 01, 01b ..., O1 ... last),
    index pages left out."""
    return [(k, p) for k, p in ic._lessons(clone) if p.stem != "index"]


def _microduck_path(ref: str) -> Path:
    return ic.microduck_root() / ref.split("~/microduck/", 1)[1]


def course_lesson_brief(lesson: str, course_root: Any = None) -> dict[str, Any]:
    """Read-only: everything to know before starting one lesson."""
    clone = _clone(course_root)
    path = ic._find_page(clone, str(lesson))
    if not path:
        return {"ok": False, "error": f"No course page matches {lesson!r}", "hint": "e.g. 'sdg/02', 'building/04a2'"}
    text = path.read_text(encoding="utf-8", errors="replace")
    front = _front(text)
    title = next((m.group(1).strip() for m in re.finditer(r"^#\s+(.+)$", text, re.M)), path.stem)
    kind = (re.search(r"module-types/([a-z-]+)", text) or [None, "page"])[1]
    sections = [m.group(1).strip() for m in re.finditer(r"^##\s+(.+)$", text, re.M)]
    predicts = [ic._clean(m.group(1)) for m in map(_PREDICT.match, text.splitlines()) if m]
    checks = sum(1 for ln in text.splitlines() if ic._CHECK.match(ln) and "**Check" in ln)
    words = len(re.findall(r"[A-Za-z]{2,}", re.sub(r"```.*?```", " ", text, flags=re.S)))
    files, missing, held = [], [], []
    for ref in sorted(set(_FILE_REF.findall(text))):
        local = _microduck_path(ref)
        rel = ref.split("~/microduck/", 1)[1]
        status = "on disk" if local.exists() else "missing"
        if rel in ic.HELD_BACK or any(rel.startswith(h.rsplit("/", 1)[0]) and rel.endswith(".onnx")
                                      for h in ic.HELD_BACK):
            status = "not published by NVIDIA yet"
            held.append(rel)
        elif status == "missing":
            missing.append(rel)
        files.append({"file": ref, "status": status})
    for rel in ic.HELD_BACK:                       # pages name model files without ~/microduck (models/x.onnx)
        if os.path.basename(rel) in text and rel not in held and not _microduck_path("~/microduck/" + rel).exists():
            held.append(rel)
    win = cdocs.course_page_windows(str(lesson), course_root=course_root)
    tools = sorted({tool for hint, tool in TOOL_HINTS.items()
                    if re.search(r"(?<![A-Za-z])" + re.escape(hint) + r"(?![a-z])", text, re.I)})
    made_by_course = [f for f in missing if re.search(r"/(datasets|runs|results)/|_coco|my_|playroom_sdg", f)]
    return {"ok": True, "lesson": _key(clone, path), "title": title, "kind": kind,
            "reading_min": max(1, round(words / WPM)), "sections": sections,
            "predict_questions": predicts, "check_lines": checks,
            "files": files[:25], "not_published": held,
            "missing_you_make_in_the_course": made_by_course,
            "missing_other": [f for f in missing if f not in made_by_course],
            "terminal_steps": win.get("counts") if win.get("ok") else None,
            "windows": win.get("plain") if win.get("ok") and win.get("counts", {}) and sum(win["counts"].values())
                       else "no terminal steps (clicks in Isaac Sim only)",
            "mcp_tools": tools, "previous": front.get("pager-prev"), "next": front.get("pager-next"),
            "plain": (f"{title} ({kind}, ~{max(1, round(words / WPM))} min reading, {len(sections)} sections, "
                      f"{len(predicts)} predict questions, {checks} checks)"
                      + (f"; BLOCKED: needs {len(held)} file(s) NVIDIA has not published" if held else "")
                      + (f"; {len(missing)} file(s) not on disk yet" if missing else ""))}


# ---------------------------------------------------------------- glossary
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*(])|(?<=[a-z][.!?])(?=[A-Z][a-z ])")   # also "up.A drive"


def _sentences(text: str) -> list[str]:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)                 # code blocks
    text = re.sub(r"\A---\s*\n.*?\n---\s*\n", " ", text, flags=re.S)    # front matter only
    text = re.sub(r"^\s*(?::::.*|:[a-z-]+:.*)$", " ", text, flags=re.M)  # MyST fences and options, one line each
    out = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(ln.strip() for ln in para.splitlines() if not ln.strip().startswith(("#", "|", "![")))
        out.extend(s.strip() for s in _SENT.split(para) if len(s.strip()) > 20)
    return out


def course_glossary(word: str, limit: int = 3, course_root: Any = None) -> dict[str, Any]:
    """Read-only: the course's own sentences that define a word, earliest lesson first."""
    clone = _clone(course_root)
    if not clone.is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}"}
    w = word.strip().strip("`*").lower()
    if len(w) < 2:
        return {"ok": False, "error": "Give a word or short phrase."}
    esc = re.escape(w).replace(r"\ ", r"[\s-]+")
    defining = re.compile(
        rf"(?:^|\b(?:a|an|the|this|each|every)\s+)[`*]*{esc}(?:e?s)?[`*]*(?:\s*\([^)]*\))?[,]?\s+"
        rf"(?:is|are|means|fixes|holds|says|describes|tells|stores|lets|gives|sets|measures|counts|checks|"
        rf"keeps|decides|turns|maps|records|controls|marks|names)\b", re.I)
    mention = re.compile(rf"\b{esc}", re.I)
    found, uses, examples = [], 0, []
    for order, (key, path) in enumerate(_ordered(clone)):
        text = path.read_text(encoding="utf-8", errors="replace")
        for s in _sentences(text):
            if not mention.search(s):
                continue
            uses += 1
            if len(examples) < 2 and 40 < len(s) < 300:
                examples.append({"lesson": _key(clone, path),
                                 "sentence": re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", ic._clean(s))})
            strength = 2 if defining.search(s) else (1 if re.search(rf"\*\*{esc}\*\*", s, re.I) else 0)
            if strength:
                clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", ic._clean(s))
                found.append({"lesson": _key(clone, path), "order": order, "strength": strength,
                              "sentence": clean[:400]})
    found.sort(key=lambda f: (-f["strength"], f["order"]))
    seen, best = set(), []
    for f in found:
        if f["sentence"] not in seen:
            seen.add(f["sentence"])
            best.append({k: v for k, v in f.items() if k not in ("order", "strength")})
        if len(best) >= limit:
            break
    first = None
    for key, path in _ordered(clone):
        if mention.search(path.read_text(encoding="utf-8", errors="replace")):
            first = _key(clone, path)
            break
    out = {"ok": True, "word": word, "definitions": best, "first_used_in": first, "mentions": uses,
           "plain": (best[0]["sentence"] if best else
                     (f"the course uses '{word}' {uses} times but never defines it in one sentence; how it is "
                      "used first:" if uses else f"'{word}' does not appear in the course"))}
    if not best and examples:
        out["used_like"] = examples
    return out


# ---------------------------------------------------------------- progress
def _load() -> dict:
    try:
        return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"done": {}}


def _script_runs(clone: Path) -> dict[str, list[str]]:
    """lesson -> scripts run through course_run (any reason: study or a tool test)."""
    runs_dir = ic._runs_dir()
    scripts = set()
    for f in sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []:
        try:
            cmd = json.loads(f.read_text(encoding="utf-8")).get("command", "")
        except (OSError, ValueError):
            continue
        name = next((Path(t).name for t in cmd.split() if t.endswith(".py")), None)
        if name:
            scripts.add(name)
    out: dict[str, list[str]] = {}
    for key, path in _ordered(clone):
        text = path.read_text(encoding="utf-8", errors="replace")
        blocks = "\n".join("\n".join(b["body"]) for b in cdocs._blocks(path))
        hit = sorted(s for s in scripts if s in blocks)
        if hit:
            out[_key(clone, path)] = hit
    return out


def course_progress(mark: Any = None, unmark: Any = None, note: str = "", dry_run: bool = True,
                    course_root: Any = None) -> dict[str, Any]:
    """Where you are in the course; mark / unmark a lesson as studied (dry_run=False writes your notes file)."""
    clone = _clone(course_root)
    if not clone.is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}"}
    data = _load()
    changed = None
    for target, value in ((mark, True), (unmark, False)):
        if not target:
            continue
        path = ic._find_page(clone, str(target))
        if not path:
            return {"ok": False, "error": f"No course page matches {target!r}"}
        key = _key(clone, path)
        if value:
            data["done"][key] = {"date": _dt.date.today().isoformat(), "note": note}
        else:
            data["done"].pop(key, None)
        changed = f"{'marked' if value else 'unmarked'} {key}"
    if changed and dry_run is False:
        PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
        PROGRESS_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    runs = _script_runs(clone)
    modules, order = [], _ordered(clone)
    next_lesson = None
    for short, folder in ic.MODULES.items():
        keys = [_key(clone, p) for k, p in order if k == short]
        if not keys:
            continue
        done = [k for k in keys if k in data["done"]]
        modules.append({"module": short, "lessons": len(keys), "done": len(done),
                        "percent": round(100 * len(done) / len(keys)),
                        "scripts_run_in": [k for k in keys if k in runs and k not in data["done"]]})
    all_keys = [_key(clone, p) for _, p in order]
    last_done = max((i for i, k in enumerate(all_keys) if k in data["done"]), default=-1)
    next_lesson = next((k for k in all_keys[last_done + 1:] if k not in data["done"]), None)
    total, done_n = len(all_keys), sum(k in data["done"] for k in all_keys)
    out = {"ok": True, "done": done_n, "lessons": total, "percent": round(100 * done_n / total) if total else 0,
           "modules": modules, "next_lesson": next_lesson, "marked": data["done"],
           "script_runs": runs,
           "note_on_runs": "scripts run through course_run (by you OR by Claude's tool tests): shown apart, never "
                           "counted as studied; mark a lesson yourself when you have studied it",
           "plain": f"{done_n} of {total} lessons studied ({round(100 * done_n / total) if total else 0}%); "
                    f"next: {next_lesson}"}
    if changed:
        out["change"] = changed + ("" if dry_run is False else " (preview: dry_run=False saves it)")
        out["file"] = str(PROGRESS_FILE)
    return out
