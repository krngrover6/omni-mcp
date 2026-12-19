"""Read NVIDIA's "Getting Started With Isaac Sim" (6.2) pages from the LOCAL clone, for a Windows user.

course_doc_search(query): finds the sections of the course pages that answer a question (works with no Docker and
no internet: the NVIDIA doc MCP containers are not needed). Each hit: page, section, line, snippet, and the
**Check:** lines of that section.

course_page_windows(lesson): walks one course page step by step and says, for EVERY terminal block, how to do it
on Windows: runs as is / the Windows (PowerShell) form / the MCP tool that runs it (course_run) / Linux only (the
ROS 2 + Isaac ROS side needs WSL2 Ubuntu or a container). With no lesson it maps the whole course: how many
steps of each page run on Windows. Read-only, pure text: nothing is run.

On Linux (the course's own OS) the same tool says, per step: runs as written / needs a program installed first
(ros2, colcon, ffmpeg, hf...: checked on this PC) / do it by hand (API keys, sudo, shell start file).
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from . import isaac_course as ic

_FENCE = re.compile(r"^(\s*)(```+|:::+)\s*(\{code-block\}\s*)?(\w+)?")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_WORD = re.compile(r"[a-z0-9_.:/-]+")
_STOP = {"the", "a", "an", "to", "of", "and", "in", "on", "is", "it", "for", "how", "do", "i", "what", "with",
         "we", "my", "can", "does", "why", "when", "be", "this", "that", "or", "from", "at", "by", "as"}

LINUX_ONLY = ("sudo", "apt", "apt-get", "systemctl", "usermod", "newgrp", "isaac-ros", "colcon", "ros2", "rosdep",
              "source", "chmod", "printenv", "nvidia-ctk")
SAME_ON_WINDOWS = ("git", "nvidia-smi", "docker", "uv", "pip", "curl")


def _pages(clone: Path) -> list[tuple[str, Path]]:
    return [(key, path) for key, path in ic._lessons(clone)]


def _sections(path: Path) -> list[dict]:
    """Split a page into sections by heading (code blocks kept inside their section)."""
    out, cur, fence = [], {"title": path.stem, "line": 1, "text": []}, False
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.lstrip().startswith(("```", ":::")):
            fence = not fence if line.lstrip().startswith("```") else fence
        m = _HEADING.match(line)
        if m and not fence:
            if cur["text"]:
                out.append(cur)
            cur = {"title": m.group(2).strip(), "line": n, "text": []}
            continue
        cur["text"].append(line)
    if cur["text"]:
        out.append(cur)
    return out


def _terms(text: str) -> list[str]:
    return [w.strip(".:/") for w in _WORD.findall(text.lower()) if w.strip(".:/") not in _STOP and len(w) > 1]


def course_doc_search(query: str, module: Any = None, limit: int = 6, course_root: Any = None) -> dict[str, Any]:
    """Search the local course pages; best sections first."""
    clone = ic.course_clone(course_root)
    if not clone.is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}"}
    terms = _terms(query)
    if not terms:
        return {"ok": False, "error": "Give a few words to search for."}
    import math
    hits = []
    sections = []
    for key, path in _pages(clone):
        if module and str(module).lower() not in (key, ic.MODULES.get(key, "")):
            continue
        for sec in _sections(path):
            low = (sec["title"] + "\n" + "\n".join(sec["text"])).lower()
            sections.append((key, path, sec, low))
    # rare words count more (golf) than words on every page (ball): inverse document frequency
    idf = {t: math.log(1 + len(sections) / (1 + sum(t in s[3] for s in sections))) for t in terms}
    for key, path, sec, low in sections:
        if True:
            score = 0.0
            for t in terms:
                c = low.count(t)
                if c:
                    score += idf[t] * (1 + min(c, 5) * 0.2 + (1 if t in sec["title"].lower() else 0))
            matched = sum(t in low for t in terms)
            if not matched:
                continue
            score *= matched / len(terms)                           # all words present beats one word many times
            if query.lower() in low:
                score += 3
            best = max(sec["text"], key=lambda ln: sum(t in ln.lower() for t in terms), default="")
            checks = [ic._clean(ln) for ln in sec["text"] if ic._CHECK.match(ln)]
            hits.append({"score": round(score, 2), "module": ic.MODULES.get(key, key), "page": path.stem,
                         "section": sec["title"], "line": sec["line"], "snippet": ic._clean(best)[:240],
                         "checks": [c[:200] for c in checks[:3]],
                         "file": str(path.relative_to(clone)).replace("\\", "/")})
    hits.sort(key=lambda h: -h["score"])
    return {"ok": True, "query": query, "hits": hits[:limit], "searched_pages": len(_pages(clone)),
            "plain": (f"best match: {hits[0]['module']} / {hits[0]['page']} > {hits[0]['section']}" if hits
                      else "no section mentions these words")}


# ---------------------------------------------------------------- Windows guide
def _blocks(path: Path) -> list[dict]:
    """Terminal code blocks (bash/shell/console) with the heading above them and the next **Check:** line."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out, heading, i = [], path.stem, 0
    while i < len(lines):
        m = _HEADING.match(lines[i])
        if m:
            heading = m.group(2).strip()
        f = re.match(r"^\s*```+\s*(.*)$", lines[i])
        if f:
            info = f.group(1).strip().lower().split()
            if info and info[0] == "{code-block}":
                info = info[1:]
            lang = info[0] if info else ""
            j, body = i + 1, []
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                if not lines[j].lstrip().startswith(":"):          # MyST options (:class: ...)
                    body.append(lines[j])
                j += 1
            if lang in ("bash", "shell", "sh", "console"):
                check = next((ic._clean(ln) for ln in lines[j + 1:j + 12] if ic._CHECK.match(ln)), "")
                if any(b.strip() for b in body):
                    out.append({"line": i + 1, "heading": heading, "lang": lang or "?", "body": body,
                                "check": check})
            i = j
        i += 1
    return out


def _commands(body: list[str]) -> list[str]:
    """Logical commands: joins '\\' continuations, drops comments, keeps heredoc bodies with their command."""
    cmds, cur, heredoc, loop = [], "", None, 0
    for raw in body:
        line = raw.rstrip()
        word = line.strip().split(" ", 1)[0] if line.strip() else ""
        if loop or word in ("for", "while", "until"):
            if word in ("for", "while", "until"):
                loop += 1
            cur = (cur + "\n" + line.strip()) if cur else line.strip()
            if word == "done" or line.strip().endswith("done"):
                loop -= 1
                if loop <= 0:
                    cmds.append(cur)
                    cur, loop = "", 0
            continue
        if heredoc:
            cur += "\n" + line
            if line.strip() == heredoc:
                cmds.append(cur)
                cur, heredoc = "", None
            continue
        if not line.strip() or line.strip().startswith("#"):
            continue
        cur = (cur + " " + line.strip()) if cur else line.strip()
        if cur.endswith("\\"):
            cur = cur[:-1].rstrip()
            continue
        hd = re.search(r"<<-?\s*'?(\w+)'?", cur)
        if hd:
            heredoc = hd.group(1)
            continue
        cmds.append(cur)
        cur = ""
    if cur:
        cmds.append(cur)
    return cmds


def windows_form(cmd: str) -> dict:
    """How one course command is done on Windows: status + the PowerShell form or the reason it is Linux only."""
    first = cmd.split("\n")[0]
    parts = re.split(r"\s*(?:&&|;)\s*", first)
    words = parts[-1].split() if parts else []
    prog = words[0] if words else ""
    if first.split() and first.split()[0] in ("for", "while", "until"):     # "for s in 1 2 3; do": the loop
        prog, words = first.split()[0], first.split()
    if prog == "cd" and len(parts) == 1:
        return {"status": "windows", "powershell": "Set-Location " + _ps_path(words[1] if len(words) > 1 else "~")}
    if prog == "export" or re.match(r"^\w+=\S", first):
        m = re.match(r"(?:export\s+)?(\w+)=(.*)$", first)
        if m:
            name, value = m.group(1), m.group(2).strip().strip('"')
            note = ""
            if name == "FASTDDS_BUILTIN_TRANSPORTS" and value == "SHM":
                note = ("SHM (shared memory) only works when Isaac and the ROS nodes are on the SAME Linux machine. "
                        "Windows Isaac + nodes in WSL2: use UDPv4 on BOTH sides and leave out the shm profile "
                        "file (plan, not tested yet).")
            if name == "FASTRTPS_DEFAULT_PROFILES_FILE" and "shm" in value:
                note = "the shared-memory profile: not for Windows <-> WSL2 (see FASTDDS_BUILTIN_TRANSPORTS)."
            return {"status": "windows" if not note else "windows_changed",
                    "powershell": f'$env:{name} = "{_ps_path(value)}"', "note": note}
    if prog in LINUX_ONLY or any(w in LINUX_ONLY for w in (p.split()[0] for p in parts if p.split())):
        return {"status": "linux_only",
                "why": f"{prog}: runs on the Linux side (WSL2 Ubuntu 24.04 or the Isaac ROS container), not in "
                       "PowerShell"}
    if prog == "sha256sum":
        return {"status": "windows_changed", "powershell": "Get-FileHash -Algorithm SHA256 <file>  (compare with "
                "the hash on the page; or course_models_status checks them all)"}
    if prog in ("ls", "cat", "mkdir", "cp", "rm", "mv"):
        forms = {"ls": "Get-ChildItem", "cat": "Get-Content", "mkdir": "New-Item -ItemType Directory -Force",
                 "cp": "Copy-Item -Recurse", "rm": "(delete by hand, exact path only)", "mv": "Move-Item"}
        rest = " ".join(_ps_path(w) for w in words[1:] if not w.startswith("-"))
        return {"status": "windows_changed", "powershell": f"{forms[prog]} {rest}".strip()}
    if (prog.endswith(".sh") and not prog.endswith(("python.sh", "isaac-sim.sh", "post_install.sh"))) or (
            prog == "bash" and len(words) > 1 and words[1].endswith(".sh")):
        return {"status": "linux_only",
                "why": "a bash script: run it in WSL2 Ubuntu (sweep_sim.sh / sweep_runner.sh start Isaac Sim many "
                       "times; a PowerShell port is not built yet; cosmos_run.sh is for the optional Linux GPU box)"}
    if first.startswith("(umask") or "api_key" in first.lower() or "API key" in first:
        return {"status": "windows_changed",
                "powershell": "type the key yourself where the page says (never paste it into a chat)",
                "note": "this step stores YOUR NVIDIA API key: do it by hand"}
    if prog == "echo" and ".bashrc" in first:
        return {"status": "linux_only", "why": "adds a line to the Linux shell's start file (~/.bashrc): Linux side"}
    if prog in ("for", "while", "until"):
        return {"status": "windows_changed", "powershell": "a bash loop: in PowerShell use foreach ($x in ...) { ... } "
                "around the inner command's Windows form (course_run takes one command at a time)",
                "note": "inner command: " + (cmd.split("\n")[1].strip() if "\n" in cmd else first)[:160]}
    if prog in ("done", "do", "fi", "then", "else"):
        return {"status": "windows_changed", "powershell": "(part of the loop above)"}
    simple = {
        "sleep": ("Start-Sleep -Seconds " + (words[1] if len(words) > 1 else "1"), ""),
        "./isaac-sim.sh": ("isaac-sim.bat " + " ".join(words[1:]) + "   (in the Isaac Sim folder)", ""),
        "./post_install.sh": ("post_install.bat   (in the Isaac Sim folder)", ""),
        "grep": ("Select-String -Pattern <text> <files>   (or pipe: ... | Select-String <text>)", ""),
        "unzip": ("Expand-Archive <file.zip> -DestinationPath <folder>", ""),
        "ln": ("New-Item -ItemType Junction -Path <link> -Target <folder>   (a folder link; files: "
               "-ItemType SymbolicLink needs admin or Developer Mode)", ""),
        "diff": ("Compare-Object (Get-Content <a>) (Get-Content <b>)", ""),
        "ffmpeg": (first, "ffmpeg is not installed on this laptop (winget install ffmpeg, ask first)"),
    }
    if prog in simple:
        form, note = simple[prog]
        return {"status": "windows_changed", "powershell": form.strip(), "note": note}
    if prog in ("ssh", "scp", "npx", "uvx", "hf", "huggingface-cli"):
        notes = {"ssh": "Windows has OpenSSH built in", "scp": "Windows has OpenSSH built in",
                 "npx": "needs Node.js (installed here)", "uvx": "comes with uv (installed here)",
                 "hf": "Hugging Face CLI: pip install huggingface_hub, then the same command (downloads: ask first)",
                 "huggingface-cli": "pip install huggingface_hub"}
        return {"status": "windows", "powershell": first, "note": notes[prog]}
    if re.match(r"^\.?/?venv/bin/\w+", prog) and not prog.endswith("/python"):
        tool = prog.rsplit("/", 1)[1]
        return {"status": "windows_changed",
                "powershell": f"venv\\Scripts\\{tool}.exe " + " ".join(words[1:]),
                "note": "a venv's tools live in venv\\Scripts on Windows (bin on Linux)"}
    if prog in SAME_ON_WINDOWS:
        note = ""
        if prog == "docker":
            note = "Docker Desktop runs Linux containers through WSL2: the same command, but GPU containers need " \
                   "the WSL2 backend."
        return {"status": "windows", "powershell": first, "note": note}
    translated = ic.course_command(first)
    if translated.get("ok"):
        return {"status": "windows_changed", "powershell": translated["powershell"],
                "mcp": f"course_run(command={first!r})", "note": "; ".join(translated.get("notes", []))}
    if translated.get("kind") == "setup":
        return {"status": "windows_changed", "powershell": "(setup) " + translated.get("error", "")}
    return {"status": "unknown", "why": translated.get("error", "no Windows form known"),
            "fix": translated.get("fix", "")}


# Programs a Linux course step may need that a fresh Ubuntu lacks, with how to get them (install = ask first).
LINUX_NEEDS = {
    "ros2": "ROS 2 Jazzy (Ubuntu 24.04: sudo apt install ros-jazzy-desktop after adding the ROS apt source; ask first)",
    "colcon": "colcon (sudo apt install python3-colcon-common-extensions, comes with a ROS 2 setup; ask first)",
    "rosdep": "rosdep (sudo apt install python3-rosdep; ask first)",
    "isaac-ros": "the Isaac ROS 4.6 CLI + its Docker container (SIL 00 page sets it up; ask first)",
    "ffmpeg": "ffmpeg (sudo apt install ffmpeg; ask first)",
    "hf": "Hugging Face CLI (pip install huggingface_hub into a venv; downloads: ask first)",
    "huggingface-cli": "pip install huggingface_hub into a venv",
    "npx": "Node.js (sudo apt install nodejs npm; ask first)",
    "uvx": "uv (pip install uv, or the astral.sh installer; ask first)",
    "git-lfs": "git lfs (sudo apt install git-lfs; ask first)",
    "nvidia-ctk": "NVIDIA Container Toolkit (for GPU Docker containers; ask first)",
}
BY_HAND = ("sudo", "apt", "apt-get", "usermod", "newgrp", "systemctl")


def linux_form(cmd: str, which: Any = shutil.which) -> dict:
    """How one course command is done on a Linux PC: as written, after installing something, or by hand."""
    first = cmd.split("\n")[0]
    parts = [p.split() for p in re.split(r"\s*(?:&&|;|\|)\s*", first) if p.split()]
    progs = [p[0] for p in parts if not re.match(r"^\w+=", p[0])]
    if first.startswith("(umask") or "api_key" in first.lower() or "API key" in first:
        return {"status": "by_hand", "why": "this step stores YOUR NVIDIA API key: type it yourself (never paste it "
                "into a chat)"}
    if progs and progs[0] in BY_HAND:
        return {"status": "by_hand", "terminal": first, "why": f"{progs[0]} changes the system (needs your password / "
                "admin rights): run it yourself in a terminal after reading what it installs"}
    if progs and progs[0] == "echo" and ".bashrc" in first:
        return {"status": "by_hand", "terminal": first, "why": "adds a line to your shell start file ~/.bashrc: "
                "fine to do, but run it once only (twice = the line twice)"}
    for prog in progs:
        name = "git-lfs" if prog == "git" and len(parts[0]) > 1 and parts[0][1] == "lfs" else prog
        if name in LINUX_NEEDS and not which(name):
            return {"status": "needs_install", "terminal": first, "why": f"{name} is not installed on this PC",
                    "install": LINUX_NEEDS[name]}
    note = ""
    m = re.match(r"(?:export\s+)?(\w+)=(.*)$", first)
    if m and m.group(1) == "FASTDDS_BUILTIN_TRANSPORTS" and m.group(2).strip('"') == "SHM":
        note = "SHM (shared memory) works here: Isaac and the ROS nodes run on the same Linux PC."
    if progs and (progs[0].endswith("python.sh") or progs[0].endswith("venv/bin/python") or progs[0] in ("python3", "python")):
        translated = ic.course_command(first)
        if translated.get("ok"):
            return {"status": "as_is", "terminal": first, "mcp": f"course_run(command={first!r})",
                    "note": "; ".join(translated.get("notes", []))}
    if progs and progs[0] == "./isaac-sim.sh":
        note = "in the Isaac Sim folder; ./start-isaacsim.sh (workspace) starts it WITH the MCP bridge + local assets"
    return {"status": "as_is", "terminal": first, "note": note}


LINUX_WORDS = {"as_is": "runs as written in a terminal", "needs_install": "install a program first",
               "by_hand": "do it yourself (system change or your key)"}


def _ps_path(text: str) -> str:
    return text.replace("~/", "$HOME/") if text.startswith("~/") else ("$HOME" if text == "~" else text)


STATUS_WORDS = {"windows": "runs as is on Windows", "windows_changed": "Windows form below",
                "linux_only": "Linux side only (WSL2/container)", "unknown": "no Windows form known"}


def course_page_windows(lesson: Any = None, course_root: Any = None, max_steps: int = 40,
                        system: Any = None) -> dict[str, Any]:
    """Step-by-step guide for one page's terminal steps on THIS computer (Windows: PowerShell forms; Linux: as
    written / install first / by hand), or (no lesson) a map of every page. system='windows'|'linux' overrides."""
    clone = ic.course_clone(course_root)
    if not clone.is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}"}
    system = str(system or ("windows" if os.name == "nt" else "linux")).lower()
    if system == "linux":
        return _course_page_linux(clone, lesson, max_steps)
    if not lesson:
        rows = []
        for key, path in _pages(clone):
            counts = {"windows": 0, "windows_changed": 0, "linux_only": 0, "unknown": 0}
            for block in _blocks(path):
                for cmd in _commands(block["body"]):
                    counts[windows_form(cmd)["status"]] += 1
            total = sum(counts.values())
            if total:
                rows.append({"module": ic.MODULES.get(key, key), "page": path.stem, "commands": total, **counts,
                             "verdict": "Windows" if not counts["linux_only"] else
                                        f"needs Linux for {counts['linux_only']} command(s)"})
        linux = [r for r in rows if r["linux_only"]]
        return {"ok": True, "pages": rows,
                "plain": f"{len(rows)} pages have terminal steps; {len(rows) - len(linux)} run fully on Windows, "
                         f"{len(linux)} need the Linux side for some steps ("
                         + ", ".join(sorted({r['module'] for r in linux})) + ")"}
    path = ic._find_page(clone, str(lesson))
    if not path:
        return {"ok": False, "error": f"No course page matches {lesson!r}",
                "hint": "use e.g. 'sil/00', 'authoring/04', or call without lesson for the map"}
    steps, counts = [], {"windows": 0, "windows_changed": 0, "linux_only": 0, "unknown": 0}
    for block in _blocks(path):
        for cmd in _commands(block["body"]):
            form = windows_form(cmd)
            counts[form["status"]] += 1
            steps.append({"line": block["line"], "section": block["heading"], "course": cmd[:300],
                          "status": form["status"], "meaning": STATUS_WORDS[form["status"]],
                          **{k: v for k, v in form.items() if k != "status" and v}, "check": block["check"]})
    verdict = ("everything on this page runs on Windows" if not counts["linux_only"] and not counts["unknown"] else
               f"{counts['linux_only']} step(s) run on the Linux side (WSL2 Ubuntu 24.04 or the Isaac ROS container)"
               + (f", {counts['unknown']} with no Windows form known" if counts["unknown"] else ""))
    return {"ok": True, "page": str(path.relative_to(clone)).replace("\\", "/"), "counts": counts,
            "steps": steps[:max_steps], "more_steps": max(0, len(steps) - max_steps), "plain": verdict}


def _course_page_linux(clone: Path, lesson: Any, max_steps: int) -> dict[str, Any]:
    """course_page_windows on a Linux PC: the course's own OS, so most steps run exactly as written."""
    keys = tuple(LINUX_WORDS)
    if not lesson:
        rows = []
        for key, path in _pages(clone):
            counts = dict.fromkeys(keys, 0)
            for block in _blocks(path):
                for cmd in _commands(block["body"]):
                    counts[linux_form(cmd)["status"]] += 1
            if sum(counts.values()):
                rows.append({"module": ic.MODULES.get(key, key), "page": path.stem, "commands": sum(counts.values()),
                             **counts, "verdict": "as written" if counts["as_is"] == sum(counts.values()) else
                             f"{counts['needs_install']} install first, {counts['by_hand']} by hand"})
        needs = sorted({m for r in rows if r["needs_install"] for m in [r["module"]]})
        full = [r for r in rows if r["as_is"] == r["commands"]]
        return {"ok": True, "system": "linux", "pages": rows,
                "plain": f"Linux PC: {len(rows)} pages have terminal steps; {len(full)} run fully as written"
                         + (f"; the rest need a program installed first or a step by hand ({', '.join(needs)})"
                            if needs else "")}
    path = ic._find_page(clone, str(lesson))
    if not path:
        return {"ok": False, "error": f"No course page matches {lesson!r}",
                "hint": "use e.g. 'sil/00', 'authoring/04', or call without lesson for the map"}
    steps, counts, installs = [], dict.fromkeys(keys, 0), {}
    for block in _blocks(path):
        for cmd in _commands(block["body"]):
            form = linux_form(cmd)
            counts[form["status"]] += 1
            if form.get("install"):
                installs[form["why"].split(" ", 1)[0]] = form["install"]
            steps.append({"line": block["line"], "section": block["heading"], "course": cmd[:300],
                          "status": form["status"], "meaning": LINUX_WORDS[form["status"]],
                          **{k: v for k, v in form.items() if k != "status" and v}, "check": block["check"]})
    plain = ("Linux PC: every step runs as written in a terminal" if counts["as_is"] == sum(counts.values()) else
             f"Linux PC: {counts['as_is']} step(s) as written, {counts['needs_install']} need a program first, "
             f"{counts['by_hand']} by hand")
    return {"ok": True, "system": "linux", "page": str(path.relative_to(clone)).replace("\\", "/"), "counts": counts,
            "install_first": installs, "steps": steps[:max_steps], "more_steps": max(0, len(steps) - max_steps),
            "plain": plain}
