"""NVIDIA's "Getting Started With Isaac Sim" course (Isaac Sim 6.2, repo isaac-sim/Getting-Started-With-Isaac-Sim)
on Windows: setup check, the course's terminal commands translated and run, and each lesson's Check:/Predict: lines.

The course is written for Linux (`./python.sh`, `~/microduck`, `venv/bin/python`, bash). Its scripts find their files
with `os.path.expanduser("~/microduck/...")`, which on Windows is `%USERPROFILE%\\microduck`, so the folder layout works
unchanged; only the commands need translating. Nothing here hard-codes this laptop: the course clone is found in the
workspace (or OMNI_COURSE_ROOT), the course folder in the home folder (or OMNI_MICRODUCK_ROOT), Isaac Sim as the
newest `isaacsim-6.*` folder of the workspace (or OMNIVERSE_ISAAC_ROOT), so it keeps working after the PC move.

Tools: course_setup_check (read-only), course_run (dry run by default; runs one translated command in the background),
course_run_status (read-only), course_checkpoint (read-only; the lesson's checks, numbers hidden until reveal=True).
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

COURSE_DIR_NAME = "Getting-Started-With-Isaac-Sim"
COURSE_FOLDERS = ("robot-import", "authoring", "synthetic-data", "sil", "ros2_ws")
MODULES = {
    "fundamentals": "robot-simulation-fundamentals",
    "building": "building-and-importing-robots-in-isaac-sim",
    "authoring": "authoring-simulation-ready-assets-in-isaac-sim",
    "sdg": "generating-synthetic-data-for-perception-in-isaac-sim",
    "sil": "software-in-the-loop-testing-in-isaac-sim",
}
# Files NVIDIA's README says were left out of the first release (8 Dec 2026), relative to the course folder.
HELD_BACK = {
    "synthetic-data/models/rtdetr_v2_r18_coco.onnx": "COCO detector (lesson 01 baseline). Can be exported locally with "
                                                     "the course's export_coco_detector.py (torch + transformers).",
    "synthetic-data/models/duck_ball_person.onnx": "ball/person detector trained on the course data",
    "synthetic-data/models/duck_ball_person_fixed_lighting.onnx": "detector trained with fixed lighting",
    "synthetic-data/models/duck_ball_person_randomized_lighting.onnx": "detector trained with randomized lighting",
    "synthetic-data/models/duck_ball_person_matched_grain.onnx": "detector trained with matched sensor grain",
    "synthetic-data/models/duck_ball_person_random_grain.onnx": "detector trained with random sensor grain",
    "sil/policies/duck_walk.onnx": "the learned walking policy (61 inputs, 14 outputs)",
    "sil/policies/kick_right.onnx": "the learned kick policy",
    "synthetic-data/datasets/held_out": "pre-rendered held-out evaluation frames",
    "synthetic-data/datasets/dim_warm": "pre-rendered dim/warm evaluation frames",
    "synthetic-data/datasets/dim_new_floors_blur": "pre-rendered dim + new floors + blur evaluation frames",
}
ISAAC_EXTS_62 = {
    "isaacsim.asset.importer.urdf": "File > Import of the URDF (building 04a1)",
    "isaacsim.asset.importer.mjcf": "MJCF import (building 04b2)",
    "isaacsim.asset.validation": "Window > SimReady Asset Validation (building 04b5, authoring 01b)",
    "isaacsim.robot_setup.gain_tuner": "Gain Tuner, Snap to Limits (building 04a2, 04b5)",
    "isaacsim.code_editor.python_server": "remote Python server for the AI-agent route (building 04b1)",
    "omni.kit.thumbnails.usd": "thumbnail for the SimReady package (building 04b6)",
    "omni.rtx.spg": "Gaussian-splat rendering for the NuRec room (authoring 03d, optional)",
    "isaacsim.replicator.agent.core": "walking people (sdg O6, sil O1)",
    "isaacsim.replicator.caption.core": "VLM scene captions (sdg O7, optional)",
    "isaacsim.ros2.core": "ROS 2 bridge (sil, sdg 07)",
}
HOSTS = {"huggingface.co": "SimReady props (authoring, sdg, sil scenes)",
         "omniverse-content-production.s3-us-west-2.amazonaws.com": "Isaac 6.2 assets: person, toy truck, NuRec room"}
COURSE_DRIVER_MIN = 595
COURSE_VRAM_GB = 16
_LFS_HEAD = b"version https://git-lfs"


def _workspace() -> Path:
    configured = os.environ.get("OMNIVERSE_ROOT", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[3]


def course_clone(course_root: Any = None) -> Path:
    if course_root:
        return Path(course_root)
    env = os.environ.get("OMNI_COURSE_ROOT", "").strip()
    return Path(env) if env else _workspace() / COURSE_DIR_NAME


def microduck_root(root: Any = None) -> Path:
    if root:
        return Path(root)
    env = os.environ.get("OMNI_MICRODUCK_ROOT", "").strip()
    return Path(env) if env else Path(os.path.expanduser("~")) / "microduck"


def isaac_root(root: Any = None) -> Path | None:
    """The Isaac Sim the course uses: OMNIVERSE_ISAAC_ROOT, else the newest isaacsim-6.* folder with python.bat."""
    if root:
        return Path(root)
    env = os.environ.get("OMNIVERSE_ISAAC_ROOT", "").strip()
    if env:
        return Path(env)
    found = []
    for path in _workspace().glob("isaacsim-6.*"):
        match = re.fullmatch(r"isaacsim-(\d+)\.(\d+)\.(\d+)", path.name)
        if match and ((path / "python.bat").is_file() or (path / "python.sh").is_file()):
            found.append((tuple(int(x) for x in match.groups()), path))
    return max(found)[1] if found else None


def isaac_python(root: Any) -> Path:
    """Isaac Sim's own Python launcher in `root`: python.bat on Windows, python.sh on Linux/macOS."""
    return Path(root) / ("python.bat" if os.name == "nt" else "python.sh")


def venv_python(venv: Any) -> Path:
    """The Python of a venv folder: Scripts/python.exe on Windows, bin/python elsewhere."""
    return Path(venv) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def isaac_usd_env(root: Any, env: dict[str, str]) -> dict[str, str]:
    """`env` for running Isaac's python launcher WITHOUT Kit but with USD (pxr). Windows: python.bat finds pxr
    itself, so only PYTHONPATH is dropped. Linux: python.sh does not put USD on its paths, so Isaac's own
    omni.usd.libs goes on PYTHONPATH (python.sh appends to it) and its bin/ on LD_LIBRARY_PATH."""
    env = dict(env)
    env.pop("PYTHONPATH", None)
    if os.name != "nt":
        libs = sorted(Path(root).glob("extscache/omni.usd.libs-*"))
        if libs:
            env["PYTHONPATH"] = str(libs[-1])
            env["LD_LIBRARY_PATH"] = os.pathsep.join(x for x in (str(libs[-1] / "bin"), env.get("LD_LIBRARY_PATH", "")) if x)
    return env


def _row(item: str, status: str, detail: str, fix: str = "") -> dict[str, str]:
    row = {"item": item, "status": status, "detail": detail}
    if fix and status != "ok":
        row["fix"] = fix
    return row

def _is_link(path: Path) -> bool:
    try:
        return path.is_junction() or path.is_symlink()  # is_junction: Python 3.12+
    except (AttributeError, OSError):
        return os.path.islink(path)


def course_folder_layout(home: Any = None, course_files: Any = None, workspace: Any = None) -> dict[str, Any]:
    """Where the course folder should live so it moves with the workspace: the real folder is
    <workspace>/microduck, and %USERPROFILE%/microduck (what the scripts read as ~/microduck) is a junction to it.
    Returns a status row (ok / warn / missing) with the exact PowerShell fix, also after a PC move."""
    home_path = microduck_root(home)
    real = (Path(workspace) if workspace else _workspace()) / "microduck"
    src = Path(course_files) if course_files else course_clone(None) / "course-files"
    if os.name == "nt":
        junction = f"New-Item -ItemType Junction -Path \"{home_path}\" -Target \"{real}\""
        copy = f"robocopy \"{src}\" \"{real}\" /E"
        unlink = f"Remove-Item \"{home_path}\"   (removes only the broken junction)"
        move = f"robocopy \"{home_path}\" \"{real}\" /E /MOVE"
        again = "robocopy again after a git pull of the course: it overwrites changed course files"
    else:  # Linux: a symlink does the junction's job
        junction = f"ln -s \"{real}\" \"{home_path}\""
        copy = f"mkdir -p \"{real}\" && cp -r \"{src}/.\" \"{real}/\""
        unlink = f"rm \"{home_path}\"   (removes only the broken link)"
        move = f"mv \"{home_path}\" \"{real}\""
        again = "copy again after a git pull of the course: it overwrites changed course files"
    item = "Course folder ~/microduck"
    if _is_link(home_path):
        target = Path(os.path.realpath(home_path))
        if target.is_dir() and os.path.normcase(str(target)) == os.path.normcase(str(real.resolve())):
            row = _row(item, "ok", f"{home_path} is a junction to {real} (inside the workspace: it moves with it)")
        elif target.is_dir():
            row = _row(item, "warn", f"{home_path} is a link to {target}, not to {real}",
                       "Fine if you meant it; to move with the workspace point it at <workspace>/microduck.")
        else:
            fix = f"{unlink}; " +                   ("" if real.is_dir() else copy + "; ") + junction
            row = _row(item, "missing", f"{home_path} is a junction to {target}, which does not exist (normal after "
                       "moving the workspace to another PC: junctions hold absolute paths)", fix)
    elif home_path.is_dir():
        row = _row(item, "warn", f"{home_path} is a real folder OUTSIDE the workspace: copying the workspace to the "
                   "new PC leaves it behind",
                   f"Move it: {move}; then {junction}")
    else:
        fix = ("" if real.is_dir() else copy + "; ") + junction
        row = _row(item, "missing", f"{home_path} does not exist (every course script reads ~/microduck/..., which is "
                   f"this folder). The real folder belongs in the workspace ({real}) so it moves with it.",
                   fix + f"   ({again})")
    return {"row": row, "home": str(home_path), "workspace_folder": str(real)}



def _is_lfs_pointer(path: Path) -> bool:
    try:
        if path.stat().st_size > 400:
            return False
        with path.open("rb") as handle:
            return handle.read(len(_LFS_HEAD)) == _LFS_HEAD
    except OSError:
        return False


def _driver() -> tuple[str, int, str] | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, check=False).stdout.strip().splitlines()
        name, version, total = [part.strip() for part in out[0].split(",")]
        return name, int(total), version
    except Exception:  # noqa: BLE001 - no driver or odd output
        return None


def _reachable(host: str, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except OSError:
        return False


def _ext_present(isaac: Path, name: str) -> bool:
    for folder in ("exts", "extsDeprecated", "extscache", "extsInternal", "kit/exts", "kit/extscore"):
        base = isaac / folder
        if (base / name).is_dir() or any(base.glob(name + "-*")):
            return True
    return False


def _lessons(clone: Path) -> list[tuple[str, Path]]:
    out = []
    for key, folder in MODULES.items():
        for page in sorted((clone / "docs" / folder).glob("*.md")):
            out.append((key, page))
    return out


def _blocked_lessons(clone: Path, missing: list[str]) -> dict[str, list[str]]:
    """lesson -> the held-back files its page names (only files that are really missing)."""
    names = {item: Path(item).name for item in missing}
    blocked: dict[str, list[str]] = {}
    for key, page in _lessons(clone):
        try:
            text = page.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits = sorted({item for item, name in names.items() if re.search(r"\b" + re.escape(name) + r"\b", text)})
        if hits:
            blocked[f"{key}/{page.stem}"] = hits
    return blocked


def course_setup_check(course_root: Any = None, microduck: Any = None, isaac: Any = None,
                       network: bool = True) -> dict[str, Any]:
    """Read-only: is this PC ready for NVIDIA's "Getting Started With Isaac Sim" (6.2) course? Checks the course clone
    (Git LFS files real, not pointers), the course folder (real folder <workspace>/microduck so it moves with the
    workspace; %USERPROFILE%\\microduck, the scripts' ~/microduck, is a junction to it) and its 5 sub-folders, files NVIDIA held back (models, policies, eval datasets) and which lessons they block, Isaac Sim
    6.2 + the 10 extensions the lessons use, the scoring venv, the GPU driver (course: 595+) and VRAM (16 GB), and
    whether Hugging Face / NVIDIA S3 answer. Every row: ok / warn / missing with the exact fix; worst first."""
    rows: list[dict[str, str]] = []
    clone = course_clone(course_root)
    course_files = clone / "course-files"
    if not course_files.is_dir():
        rows.append(_row("Course clone", "missing", str(clone),
                         "git clone https://github.com/isaac-sim/Getting-Started-With-Isaac-Sim.git (Git LFS installed "
                         "first: git lfs install) into the workspace, or set OMNI_COURSE_ROOT."))
    else:
        head = (clone / ".git" / "HEAD")
        commit = ""
        try:
            ref = head.read_text(encoding="utf-8").strip()
            commit = (clone / ".git" / ref[5:]).read_text(encoding="utf-8").strip()[:7] if ref.startswith("ref:") else ref[:7]
        except OSError:
            pass
        pointers = [str(p.relative_to(clone)) for p in course_files.rglob("*")
                    if p.is_file() and p.suffix in (".usda", ".usd", ".usdz", ".onnx", ".png", ".jpg") and _is_lfs_pointer(p)]
        rows.append(_row("Course clone", "ok", f"{clone} (commit {commit or '?'})"))
        rows.append(_row("Git LFS files", "missing" if pointers else "ok",
                         f"{len(pointers)} file(s) are still LFS pointers: {pointers[:4]}" if pointers else
                         "all big files are real (no LFS pointer files)",
                         f"cd \"{clone}\"; git lfs install; git lfs pull"))

    root = microduck_root(microduck)
    missing_held: list[str] = []
    layout = course_folder_layout(root, course_files)
    rows.append(layout["row"])
    if root.is_dir():
        absent = [name for name in COURSE_FOLDERS if not (root / name).is_dir()]
        if absent:
            rows.append(_row("Course sub-folders", "warn", f"missing {absent} in {root}",
                             f"robocopy \"{course_files}\" \"{layout['workspace_folder']}\" /E"))
        if course_files.is_dir():
            stale = []
            for src_file in course_files.rglob("*"):
                if src_file.is_file():
                    dst = root / src_file.relative_to(course_files)
                    if not dst.is_file():
                        stale.append(str(src_file.relative_to(course_files)))
            rows.append(_row("Course files copied", "warn" if stale else "ok",
                             f"{len(stale)} course file(s) not in {root.name} yet: {stale[:4]}" if stale else
                             "every file of the clone's course-files is in the course folder",
                             f"robocopy \"{course_files}\" \"{root}\" /E"))
    for rel, about in HELD_BACK.items():
        if not (root / rel).exists():
            missing_held.append(rel)
    if missing_held:
        rows.append(_row("Models / policies / eval datasets", "warn",
                         f"{len(missing_held)} of {len(HELD_BACK)} missing: NVIDIA left them out of the first release "
                         "(README: 'planned for a follow-up update')",
                         "Wait for NVIDIA's update (git pull + robocopy again), or make them: the COCO detector with "
                         "synthetic-data/training/export_coco_detector.py, the ball detectors by training on the PC. "
                         "Lessons that do not name them work now."))
    else:
        rows.append(_row("Models / policies / eval datasets", "ok", "all present"))

    isaac_path = isaac_root(isaac)
    if not isaac_path or not isaac_path.is_dir():
        rows.append(_row("Isaac Sim 6.2", "missing", "no isaacsim-6.* folder with python.bat in the workspace",
                         "Install Isaac Sim 6.2 (zip) into <workspace>/isaacsim-6.2.0, or set OMNIVERSE_ISAAC_ROOT."))
    else:
        version = isaac_path.name.replace("isaacsim-", "")
        status = "ok" if version.startswith("6.2") else "warn"
        rows.append(_row("Isaac Sim 6.2", status, f"{isaac_path} (version {version})",
                         "The course is written for 6.2: install it next to the older one."))
        absent = [name for name in ISAAC_EXTS_62 if not _ext_present(isaac_path, name)]
        rows.append(_row("Course extensions", "warn" if absent else "ok",
                         f"missing: {[(n, ISAAC_EXTS_62[n]) for n in absent]}" if absent else
                         f"all {len(ISAAC_EXTS_62)} extensions the lessons use are installed",
                         "Enable/install them in Window > Extensions; a missing one only blocks the lesson named."))
        if (isaac_path / "extsDeprecated" / "isaacsim.core.utils").is_dir():
            rows.append(_row("Deprecated import", "warn", "building 04b6_package_duck.py imports isaacsim.core.utils."
                             "viewports, which 6.2 keeps only in extsDeprecated",
                             "If that script fails with ModuleNotFoundError, enable isaacsim.core.utils in Window > "
                             "Extensions (or package with the Asset Transformer window instead, as the lesson shows)."))
    venv = venv_python(root / "synthetic-data" / "venv")
    rows.append(_row("Scoring venv (sdg)", "ok" if venv.is_file() else "warn", str(venv),
                     f"cd \"{root / 'synthetic-data'}\"; py -3.12 -m venv venv; venv\\Scripts\\pip install numpy pillow "
                     "onnxruntime opencv-python-headless matplotlib   (needed from sdg lesson 02; ask before installing)"))
    gpu = _driver()
    if gpu:
        name, total_mb, version = gpu
        major = int(version.split(".")[0]) if version.split(".")[0].isdigit() else 0
        rows.append(_row("GPU driver", "ok" if major >= COURSE_DRIVER_MIN else "warn",
                         f"{name}, driver {version} (course asks {COURSE_DRIVER_MIN}+; Kit itself only needs 537.58+)",
                         "Update the NVIDIA driver to 595 or newer (Studio or Game Ready: same for Omniverse)."))
        rows.append(_row("GPU memory", "ok" if total_mb >= COURSE_VRAM_GB * 1000 else "warn",
                         f"{total_mb} MB (course: {COURSE_VRAM_GB} GB class, RTX 4080 or better)",
                         "Modules 1-3 run on less; SDG rendering and SIL belong on the 16 GB PC."))
    else:
        rows.append(_row("GPU driver", "missing", "nvidia-smi not found", "Install the NVIDIA driver (595 or newer)."))
    if network:
        for host, about in HOSTS.items():
            up = _reachable(host)
            rows.append(_row(f"Internet: {host}", "ok" if up else "warn", f"{'reachable' if up else 'NOT reachable'} "
                             f"({about})", "Course scenes load these online; without internet they open with holes."))
    rows.append(_row("ROS 2 (sil module, sdg 07)", "warn", "the course runs ROS 2 Jazzy in NVIDIA's Isaac ROS container "
                     "on Ubuntu; Isaac Sim 6.2 on Windows already carries ROS 2 Jazzy libraries for its bridge",
                     "Needed only from the SIL module: plan WSL2 Ubuntu 24.04 + ROS 2 Jazzy (UDP, not the course's "
                     "shared-memory profile) on the PC."))
    order = {"missing": 0, "warn": 1, "ok": 2}
    rows.sort(key=lambda r: order[r["status"]])
    blocked = _blocked_lessons(clone, missing_held) if course_files.is_dir() else {}
    ready = not any(r["status"] == "missing" for r in rows)
    return {"ok": True, "ready_to_start": ready, "course_clone": str(clone), "course_folder": str(root),
            "isaac": str(isaac_path) if isaac_path else None, "checks": rows,
            "blocked_lessons": blocked,
            "summary": (f"{sum(r['status'] == 'missing' for r in rows)} missing, "
                        f"{sum(r['status'] == 'warn' for r in rows)} warnings; "
                        f"{len(blocked)} lesson page(s) name a held-back file"),
            "next_step": next((r.get("fix", "") for r in rows if r["status"] == "missing"),
                              "Start with building/01-getting-around-isaac-sim (course_checkpoint shows its checks).")}


# ---------------------------------------------------------------------------------------------- command translation
_SCRIPT_DIR_HINT = {"venv/bin/python": "synthetic-data", "sweep_table.py": "sil", "walk_verdict.py": "sil",
                    "inspect_policy.py": "sil", "scatter_toys.py": "authoring",
                    "skills/": "<isaac>"}
_GLOB = re.compile(r"[*?\[]")


def _expand(token: str, home: str) -> str:
    if token == "~" or token.startswith("~/"):
        return home + token[1:]
    return token


def course_command(command: str, cwd: Any = None, microduck: Any = None, isaac: Any = None) -> dict[str, Any]:
    """Translate one course terminal command into what course_run starts on THIS computer: program, arguments,
    working folder ("powershell" = the Windows line, "terminal" = the bash line). Pure text; nothing runs."""
    root = microduck_root(microduck)
    isaac_path = isaac_root(isaac)
    home = os.path.expanduser("~").replace("\\", "/")
    text = re.sub(r"\\\s*\n\s*", " ", command.strip())  # join "\" line continuations
    text = re.sub(r"^\$\s*", "", text)
    notes: list[str] = []
    cd_target = None
    match = re.match(r"cd\s+(\S+)\s*(?:&&|;)\s*(.*)$", text)
    if match:
        cd_target, text = match.group(1), match.group(2)
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        return {"ok": False, "error": f"Could not read the command: {exc}"}
    if not tokens:
        return {"ok": False, "error": "Empty command."}
    program = tokens[0]
    args = [_expand(token, home) for token in tokens[1:]]
    work = Path(_expand(cd_target, home)) if cd_target else (Path(cwd) if cwd else None)
    kind = ""
    if program in ("./python.sh", "python.sh") or program.endswith("/python.sh"):
        kind = "isaac"
        if not isaac_path:
            return {"ok": False, "error": "No Isaac Sim 6.x install found for ./python.sh.", "fix": "Install Isaac Sim 6.2."}
        exe = str(isaac_python(isaac_path))
        work = work or isaac_path
        notes.append(f"./python.sh -> {Path(exe).name} (Isaac's own Python with Kit; standalone scripts open a hidden app "
                     "and can take minutes, the first run longer while shaders build)")
    elif program in ("venv/bin/python", "./venv/bin/python") or program.endswith("venv/bin/python"):
        kind = "venv"
        work = work or root / "synthetic-data"
        exe = str(venv_python(Path(work) / "venv"))
        if os.name == "nt":
            notes.append("venv/bin/python -> venv\\Scripts\\python.exe (the course's scoring venv)")
    elif program in ("python3", "python"):
        if len(args) >= 2 and args[0] == "-m" and args[1] == "venv":
            return {"ok": False, "error": "Creating a venv / installing packages is a setup step: run it yourself "
                    "(course_setup_check shows the Windows command).", "kind": "setup"}
        kind = "python3"
        exe = sys.executable
        notes.append("python3 -> the router's Python 3.12 (has pxr from usd-core); scripts needing onnx/torch need "
                     "the venv or Isaac's Python instead")
        script = args[0] if args else ""
        if script.startswith("skills/") and isaac_path:
            work = work or isaac_path
        elif not work:
            for hint, folder in _SCRIPT_DIR_HINT.items():
                if hint in script and folder != "<isaac>":
                    work = root / folder
                    break
    elif (program.endswith(".sh") or program == "bash" or program in ("scp", "ssh", "sha256sum", "ffmpeg")) \
            and os.name != "nt":
        return {"ok": False, "kind": "bash", "error": f"{program!r} is a shell step: course_run only runs the "
                "course's Python steps.", "fix": "Run it yourself in a terminal, exactly as the page writes it "
                "(this PC is Linux, the course's own OS)."}
    elif program.endswith(".sh") or program == "bash" or program in ("scp", "ssh", "sha256sum", "ffmpeg"):
        return {"ok": False, "kind": "bash", "error": f"{program!r} is a Linux shell step with no direct Windows "
                "form here.", "fix": "sweep_sim.sh / sweep_runner.sh: run them in WSL2 Ubuntu (no PowerShell port yet); "
                "cosmos_run.sh / scp need the Linux GPU machine (optional lesson); sha256sum -> "
                "Get-FileHash -Algorithm SHA256 <file>."}
    else:
        return {"ok": False, "error": f"Unknown program {program!r}.",
                "fix": "course_run runs ./python.sh, venv/bin/python and python3 commands."}
    work = Path(work) if work else root
    resolved: list[str] = []
    for arg in args:
        if _GLOB.search(arg) and not arg.startswith("-"):
            hits = sorted(glob.glob(arg if os.path.isabs(arg) else str(work / arg)))
            if hits:
                resolved.extend(hits)
                notes.append(f"expanded {arg!r} to {len(hits)} file(s) (bash does this on Linux)")
                continue
        resolved.append(arg)
    script = Path(resolved[0]) if resolved and resolved[0].endswith(".py") else None
    if script and not script.is_absolute():
        script = work / script
    ps_args = " ".join('"' + a + '"' if (" " in a or not a) else a for a in resolved)
    sh_args = " ".join(shlex.quote(a) for a in resolved)
    return {"ok": True, "kind": kind, "exe": exe, "args": resolved, "cwd": str(work),
            "script": str(script) if script else None,
            "powershell": f"cd \"{work}\"; & \"{exe}\" {ps_args}".rstrip(),
            "terminal": f"cd {shlex.quote(str(work))} && {shlex.quote(exe)} {sh_args}".rstrip(), "notes": notes}


# ---------------------------------------------------------------------------------------------- running
def _runs_dir() -> Path:
    return _workspace() / "isaacsim-study" / "course_runs"


def _allowed(script: str | None, root: Path, clone: Path, isaac_path: Path | None) -> bool:
    if not script:
        return False
    target = Path(script).resolve()
    for base in [root, clone] + ([isaac_path / "skills", isaac_path / "standalone_examples"] if isaac_path else []):
        try:
            target.relative_to(base.resolve())
            return True
        except ValueError:
            continue
    return False


_RESULT = re.compile(r"^(RESULT|PASS\b|FAIL\b|PLAYROOM CHECK|Health|ALL |SOME |OK\b|ERROR|Traceback|.*Error:)", re.I)


def course_run(command: str, cwd: Any = None, dry_run: bool = True, timeout_min: float = 30.0,
               microduck: Any = None, isaac: Any = None) -> dict[str, Any]:
    """Run one course terminal command the Windows way. Paste it as the course prints it, e.g.
    './python.sh ~/microduck/robot-import/scripts/build_my_microduck.py' or 'venv/bin/python scripts/stats.py
    datasets/seeded_500'. dry_run=True (default) only shows the translated command. dry_run=False starts it in the
    background (only scripts inside the course folder, the course clone or Isaac's skills/standalone_examples) and
    returns a job id; course_run_status(job) shows progress, the RESULT/PASS lines and the last lines of the log."""
    plan = course_command(command, cwd=cwd, microduck=microduck, isaac=isaac)
    if not plan.get("ok"):
        return plan | {"written": False}
    root, clone, isaac_path = microduck_root(microduck), course_clone(None), isaac_root(isaac)
    problems = []
    if not Path(plan["exe"]).is_file():
        problems.append(f"Program not found: {plan['exe']}" + (" (make the scoring venv first: see course_setup_check)"
                                                               if plan["kind"] == "venv" else ""))
    if plan["script"] and not Path(plan["script"]).is_file():
        problems.append(f"Script not found: {plan['script']} (copy the course files: course_setup_check)")
    if not _allowed(plan["script"], root, clone, isaac_path):
        problems.append("Only scripts inside the course folder, the course clone or Isaac's skills/standalone_examples "
                        "are run by this tool.")
    if not Path(plan["cwd"]).is_dir():
        problems.append(f"Working folder not found: {plan['cwd']}")
    result = {"ok": not problems, "dry_run": dry_run, "plan": plan, "problems": problems, "written": False}
    if dry_run or problems:
        result["next_step"] = ("Fix the problems above first." if problems else
                               "Call again with dry_run=False to start it, or paste plan.powershell into PowerShell.")
        return result
    runs = _runs_dir()
    runs.mkdir(parents=True, exist_ok=True)
    job = time.strftime("%Y%m%d_%H%M%S") + "_" + re.sub(r"[^A-Za-z0-9_]+", "_", Path(plan["script"]).stem)[:40]
    log = runs / f"{job}.log"
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    if plan["kind"] == "python3":  # the router finds pxr through extra site folders; give the child the same ones
        import importlib.util  # noqa: PLC0415

        spec = importlib.util.find_spec("pxr")
        if spec and spec.origin:
            site = str(Path(spec.origin).parents[1])
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [site, env.get("PYTHONPATH", "")]))
    elif plan["kind"] == "isaac":
        env.pop("PYTHONPATH", None)  # Isaac's python.bat sets its own; the router's folders would clash
    with log.open("wb") as handle:
        proc = subprocess.Popen([plan["exe"], *plan["args"]], cwd=plan["cwd"], stdout=handle, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    meta = {"job": job, "pid": proc.pid, "command": command, "plan": plan, "log": str(log),
            "started": time.strftime("%Y-%m-%d %H:%M:%S"), "timeout_min": timeout_min, "started_s": time.time()}
    (runs / f"{job}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return result | {"ok": True, "job": job, "pid": proc.pid, "log": str(log), "written": True,
                     "next_step": f"course_run_status(job='{job}') shows progress and the result lines."}


def _alive(pid: int) -> bool:
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                                 timeout=5, check=False).stdout
            return str(pid) in out
        except Exception:  # noqa: BLE001
            return False
    # POSIX: a finished child of this router stays a zombie (kill(pid, 0) still succeeds) until it is reaped.
    try:
        done_pid, _status = os.waitpid(pid, os.WNOHANG)
        if done_pid == pid:
            return False  # it had ended: now reaped
    except ChildProcessError:
        pass  # not our child (e.g. started by an earlier router): fall back to the checks below
    except OSError:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # an un-reapable zombie of another parent counts as finished too
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as handle:
            return handle.read().rsplit(")", 1)[-1].split()[0] != "Z"
    except OSError:
        return True


def course_run_status(job: Any = None, tail: int = 30) -> dict[str, Any]:
    """Read-only: one course_run job (running / finished, the RESULT/PASS/error lines, the last `tail` log lines),
    or the recent jobs when job is empty. A job past its timeout_min is stopped."""
    runs = _runs_dir()
    metas = sorted(runs.glob("*.json")) if runs.is_dir() else []
    if not job:
        return {"ok": True, "jobs": [{"job": m.stem, "command": json.loads(m.read_text(encoding="utf-8")).get("command")}
                                     for m in metas[-10:]][::-1]}
    path = runs / f"{job}.json"
    if not path.is_file():
        return {"ok": False, "error": f"No job {job!r}.", "known": [m.stem for m in metas[-10:]]}
    meta = json.loads(path.read_text(encoding="utf-8"))
    running = _alive(int(meta["pid"]))
    elapsed = time.time() - float(meta.get("started_s", time.time()))
    stopped = False
    if running and elapsed > float(meta.get("timeout_min", 30)) * 60:
        subprocess.run(["taskkill", "/PID", str(meta["pid"]), "/T", "/F"] if os.name == "nt" else
                       ["kill", str(meta["pid"])], capture_output=True, check=False)
        running, stopped = False, True
    try:
        lines = Path(meta["log"]).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    key = [line for line in lines if _RESULT.match(line.strip())][-15:]
    return {"ok": True, "job": job, "state": "running" if running else ("stopped (timeout)" if stopped else "finished"),
            "elapsed_s": round(elapsed), "command": meta.get("command"), "result_lines": key,
            "tail": lines[-max(1, min(int(tail), 200)):], "log": meta["log"]}


# ---------------------------------------------------------------------------------------------- checkpoints
_CHECK = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?\*\*(Check|Predict)(?: [^*]*)?:\*\*\s*(.*)$")
_NUMBER = re.compile(r"(?<![A-Za-z_/])-?\d+(?:\.\d+)?(?:e-?\d+)?")


def _find_page(clone: Path, lesson: str) -> Path | None:
    wanted = lesson.strip().lower().replace("\\", "/")
    module, _, page = wanted.rpartition("/")
    candidates = [(key, p) for key, p in _lessons(clone) if not module or key == module or MODULES[key] == module]
    for key, path in candidates:  # exact stem, then stem prefix, then substring
        if path.stem.lower() == page:
            return path
    for key, path in candidates:
        if path.stem.lower().startswith(page):
            return path
    for key, path in candidates:
        if page in path.stem.lower():
            return path
    return None


def _clean(text: str) -> str:
    text = re.sub(r"\{(?:kbd|guilabel|menuselection)\}`([^`]*)`", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _hide(text: str) -> str:
    return _NUMBER.sub("?", text)


def _scene_facts(scene_file: str) -> dict[str, Any]:
    from pxr import Usd, UsdGeom, UsdPhysics  # noqa: PLC0415 - router has usd-core

    stage = Usd.Stage.Open(scene_file)
    if not stage:
        return {"ok": False, "error": f"Could not open {scene_file}"}
    facts: dict[str, Any] = {"upAxis": UsdGeom.GetStageUpAxis(stage), "metersPerUnit": UsdGeom.GetStageMetersPerUnit(stage),
                             "defaultPrim": str(stage.GetDefaultPrim().GetPath()) if stage.GetDefaultPrim() else None}
    counts = {"rigid_bodies": 0, "colliders": 0, "revolute_joints": 0, "prismatic_joints": 0, "fixed_joints": 0,
              "articulation_roots": [], "physics_scenes": [], "cameras": [], "total_mass_kg": 0.0}
    mpu = facts["metersPerUnit"] or 1.0
    for prim in stage.Traverse():
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            counts["rigid_bodies"] += 1
            mass = UsdPhysics.MassAPI(prim).GetMassAttr().Get() if prim.HasAPI(UsdPhysics.MassAPI) else None
            counts["total_mass_kg"] += float(mass or 0.0)
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            counts["colliders"] += 1
        if prim.HasAPI(UsdPhysics.ArticulationRootAPI):
            counts["articulation_roots"].append(str(prim.GetPath()))
        if prim.IsA(UsdPhysics.RevoluteJoint):
            counts["revolute_joints"] += 1
        elif prim.IsA(UsdPhysics.PrismaticJoint):
            counts["prismatic_joints"] += 1
        elif prim.IsA(UsdPhysics.FixedJoint):
            counts["fixed_joints"] += 1
        if prim.IsA(UsdPhysics.Scene):
            scene = UsdPhysics.Scene(prim)
            counts["physics_scenes"].append({"path": str(prim.GetPath()),
                                             "gravity_direction": list(scene.GetGravityDirectionAttr().Get() or []),
                                             "gravity_magnitude": scene.GetGravityMagnitudeAttr().Get()})
        if prim.IsA(UsdGeom.Camera):
            counts["cameras"].append(str(prim.GetPath()))
    counts["total_mass_kg"] = round(counts["total_mass_kg"], 4)
    facts.update(counts)
    facts["note"] = (f"Stage units: 1 unit = {mpu} m. Masses are summed from authored MassAPI mass only (bodies "
                     "without an authored mass get one from density at runtime).")
    return facts


def course_checkpoint(lesson: Any = None, reveal: bool = False, scene_file: Any = None,
                      course_root: Any = None) -> dict[str, Any]:
    """Read-only: the course's own **Check:** and **Predict:** lines for one lesson page, under their step headings,
    so you can tick them off. lesson = page id like '01', '04a2', 'building/04b5', 'sdg/02' (module keys: fundamentals,
    building, authoring, sdg, sil). Numbers in Check lines are hidden ('?') until reveal=True: predict first.
    scene_file (a saved .usd/.usda) adds measured facts to compare: up axis, metersPerUnit, rigid bodies, colliders,
    joints by type, articulation roots, authored mass sum, physics scene gravity, cameras. No lesson = the list."""
    clone = course_clone(course_root)
    if not (clone / "docs").is_dir():
        return {"ok": False, "error": f"Course clone not found at {clone}.", "fix": "course_setup_check shows how."}
    if not lesson:
        listing: dict[str, list[str]] = {}
        for key, page in _lessons(clone):
            text = page.read_text(encoding="utf-8", errors="replace")
            kinds = [m.group(1) for m in map(_CHECK.match, text.splitlines()) if m]
            if page.stem != "index":
                listing.setdefault(key, []).append(f"{page.stem} ({kinds.count('Check')} checks, "
                                                   f"{kinds.count('Predict')} predict)")
        return {"ok": True, "lessons": listing, "next_step": "course_checkpoint(lesson='building/01')"}
    page = _find_page(clone, str(lesson))
    if not page:
        return {"ok": False, "error": f"No lesson page matches {lesson!r}.", "fix": "course_checkpoint() lists them."}
    lines = page.read_text(encoding="utf-8", errors="replace").splitlines()
    title, heading, items = page.stem, "", []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("# ") and title == page.stem:
            title = line[2:].strip()
        elif re.match(r"#{2,4} ", line):
            heading = line.lstrip("#").strip()
        match = _CHECK.match(line)
        if match:
            body = [match.group(2)]
            j = i + 1
            while j < len(lines) and lines[j].strip() and not lines[j].lstrip().startswith(("#", "```", "**", "- ", "* ")) \
                    and not re.match(r"\s*\d+\. ", lines[j]):
                body.append(lines[j].strip())
                j += 1
            text = _clean(" ".join(body))
            kind = match.group(1).lower()
            items.append({"n": len(items) + 1, "kind": kind, "step": heading,
                          "text": text if (reveal or kind == "predict") else _hide(text)})
            i = j
            continue
        i += 1
    result: dict[str, Any] = {"ok": True, "lesson": f"{page.parent.name}/{page.stem}", "title": title,
                              "checks": items, "revealed": bool(reveal),
                              "count": {"check": sum(x["kind"] == "check" for x in items),
                                        "predict": sum(x["kind"] == "predict" for x in items)}}
    if not reveal and any(x["kind"] == "check" for x in items):
        result["how_to_use"] = ("Numbers are hidden: say what you expect, do the step, then call again with reveal=True "
                                "to compare.")
    if scene_file:
        try:
            result["scene_facts"] = _scene_facts(str(scene_file))
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            result["scene_facts"] = {"ok": False, "error": str(exc)}
    return result
