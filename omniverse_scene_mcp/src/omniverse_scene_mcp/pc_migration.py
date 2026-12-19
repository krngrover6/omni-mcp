"""pc_migration_check: what breaks when this Omniverse workspace moves to another computer, and the order to move it.

Planned 2026-12-08: the user moves the MCP + study files from the laptop (RTX 3060 Laptop 6 GB) to their RTX 5070 Ti
PC around 2026-12-18. Copying the folder is not enough. This finds, read-only:

- absolute paths (C:\\Users\\krngr\\..., D:\\...) inside the start/stop scripts, configs and the user's USD files:
  they break if the user name, drive or folder differs on the new PC (USD shows missing references; scripts fail),
- files git does not carry (untracked CLAUDE.md, AGENTS.md, study notes, scenes...), which only a folder copy moves,
- big installs that are better reinstalled than copied (Isaac Sim, assets packs, Python venvs, build folders),
- the services around the MCP: Docker docs containers (+ their .env with the NVIDIA key: never printed), the router
  watchdog at login, the MCP client registrations (.mcp.json / Codex config),
- this computer's GPU vs the new one (the 6 GB tips stop applying on 16 GB).

dry_run=False also writes the checklist as a new Markdown file in the workspace (never over an existing one).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

_ABS = re.compile(r"(?<![A-Za-z])([A-Za-z]:[\\/](?:Users|Program Files|Omniverse|isaac|NVIDIA)[^\s\"'<>|@;,)]*)",
                  re.I)
_TEXT_FILES = (".ps1", ".bat", ".cmd", ".json", ".toml", ".kit", ".yaml", ".yml", ".py", ".lnk")
_USD = (".usd", ".usda", ".usdc")
_SKIP_DIRS = {".git", "__pycache__", "_build", "node_modules", ".python-installer", "bowerbot-venv", "extscache",
              "isaacsim-6.0.1", "isaacsim-6.1.0", "isaacsim-assets-6.1.0", "kit-app-template", "kit-usd-agents",
              "LearnOpenUSD-main", "tmp", "output", "_old", ".venv", "venv",
              # test fixtures and CI files hold made-up paths on purpose: nothing to fix there
              "tests", ".github"}
_REINSTALL = {
    "isaacsim-6.1.0": "Isaac Sim 6.1 install: download/install it on the PC instead of copying (driver-specific caches).",
    "isaacsim-6.0.1": "Old Isaac Sim 6.0.1: only copy if you still use it.",
    "isaacsim-assets-6.1.0": "Isaac asset pack: copy it (or re-download); scenes that point into it need the same "
                             "relative place or a path fix.",
    "kit-app-template": "Your USD Composer build: copy source/ + premake5.lua + repo.toml, then rebuild on the PC "
                        "(build.bat); do not copy _build/.",
    "bowerbot-venv": "Python venv: recreate on the PC (venvs hold absolute paths).",
    ".python-installer": "Installer files: not needed on the PC.",
}
MAX_USD_FILES = 1500
MAX_TEXT_FILES = 3000


def _workspace() -> Path:
    return Path(__file__).resolve().parents[3]


def _folder_size(path: Path, budget: list[int]) -> int:
    total = 0
    stack = [path]
    while stack and budget[0] > 0:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    budget[0] -= 1
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _walk(root: Path, suffixes: tuple[str, ...], limit: int) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            if name.lower().endswith(suffixes):
                found.append(Path(dirpath) / name)
                if len(found) >= limit:
                    return found
    return found


def _usd_absolute_paths(path: Path) -> list[str]:
    from pxr import Sdf, UsdUtils

    try:
        layer = Sdf.Layer.FindOrOpen(str(path))
        if layer is None:
            return []
        sublayers, references, payloads = UsdUtils.ExtractExternalReferences(str(path))
    except Exception:  # noqa: BLE001 - unreadable file: skip
        return []
    return sorted({p for p in list(sublayers) + list(references) + list(payloads)
                   if re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("\\\\")})


def _git(workspace: Path, *args: str) -> list[str]:
    exe = shutil.which("git")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "-C", str(workspace), *args], capture_output=True, text=True, timeout=30,
                             check=False)
        return out.stdout.splitlines()
    except Exception:  # noqa: BLE001
        return []


def _docker() -> list[dict[str, str]] | None:
    exe = shutil.which("docker")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "ps", "-a", "--format", "{{.Names}}|{{.Image}}|{{.Status}}"], capture_output=True,
                             text=True, timeout=15, check=False)
    except Exception:  # noqa: BLE001
        return None
    if out.returncode != 0:
        if "permission denied" in (out.stderr or "").lower():
            return [{"note": "Docker runs, but this process may not use it yet (permission denied): log out and back "
                             "in once after joining the docker group (sudo usermod -aG docker $USER)."}]
        return [{"note": "Docker is installed but not running (" + ("start Docker Desktop" if os.name == "nt" else
                         "sudo systemctl start docker") + " to list the containers)."}]
    rows = []
    for line in out.stdout.splitlines():
        name, _, rest = line.partition("|")
        image, _, status = rest.partition("|")
        rows.append({"container": name, "image": image, "status": status})
    return rows


def pc_migration_check(workspace: Any = None, dry_run: Any = True, scan_usd: Any = True) -> dict[str, Any]:
    """Read-only checklist for moving this workspace to another PC: absolute paths in scripts/configs/USD files that
    break, files only a folder copy carries (untracked by git), big installs to reinstall instead of copy, Docker docs
    containers, the router watchdog and MCP registrations, and this GPU. dry_run=False also writes the checklist to a
    NEW Markdown file in the workspace."""
    root = Path(str(workspace)) if workspace else _workspace()
    if not root.is_dir():
        return {"ok": False, "error": f"No folder {root}"}
    home = str(Path.home())
    findings: dict[str, Any] = {}
    # 1. scripts/configs with absolute paths
    text_hits = []
    for path in _walk(root, _TEXT_FILES, MAX_TEXT_FILES):
        if path.suffix.lower() == ".lnk" or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        hits = sorted({m.group(1).rstrip(".") for m in _ABS.finditer(text)})
        if hits:
            text_hits.append({"file": str(path.relative_to(root)), "absolute_paths": hits[:5], "count": len(hits)})
    text_hits.sort(key=lambda h: (h["file"].count(os.sep), h["file"]))
    findings["scripts_with_absolute_paths"] = text_hits[:60]
    # 2. USD files with absolute asset paths
    usd_hits = []
    usd_files = _walk(root, _USD, MAX_USD_FILES) if scan_usd is not False else []
    try:
        import pxr  # noqa: F401
        has_pxr = True
    except ImportError:
        has_pxr = False
    if has_pxr:
        for path in usd_files:
            hits = _usd_absolute_paths(path)
            if hits:
                usd_hits.append({"file": str(path.relative_to(root)), "absolute_paths": hits[:4], "count": len(hits)})
    findings["usd_files_with_absolute_paths"] = usd_hits[:60]
    # 3. files git does not carry
    untracked = [line[3:] for line in _git(root, "status", "--porcelain", "--untracked-files=normal")
                 if line.startswith("??")]
    modified = [line[3:] for line in _git(root, "status", "--porcelain") if line[:2].strip() in ("M", "MM", "AM")]
    findings["untracked_by_git"] = untracked[:80]
    findings["modified_not_committed"] = modified[:40]
    # 4. big installs
    big = []
    for name, advice in _REINSTALL.items():
        folder = root / name
        if folder.is_dir():
            budget = [300_000]  # directory entries per folder (keeps the whole check under ~1 minute)
            size = _folder_size(folder, budget)
            big.append({"folder": name, "gb": round(size / 1e9, 1), "advice": advice,
                        "size_complete": budget[0] > 0})
    findings["reinstall_instead_of_copy"] = big
    # 5. services
    docker = _docker()
    env_files = [str(p.relative_to(root)) for p in (root / "kit-usd-agents").glob("**/.env")][:5] \
        if (root / "kit-usd-agents").is_dir() else []
    external_env = Path(home) / "Documents" / "GitHub" / "kit-usd-agents" / "source" / "mcp" / ".env"
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    watchdog = sorted(p.name for p in startup.glob("*.lnk")) if startup.is_dir() else []
    codex = Path(home) / ".codex" / "config.toml"
    findings["services"] = {
        "docker_containers": docker,
        "docker_env_files": env_files + ([str(external_env)] if external_env.is_file() else []),
        "startup_shortcuts": watchdog,
        "mcp_json": (root / ".mcp.json").is_file(),
        "codex_config": codex.is_file(),
    }
    try:
        from .gpu_budget import gpu_now

        findings["gpu_here"] = gpu_now()
    except Exception:  # noqa: BLE001
        findings["gpu_here"] = None
    steps = [
        "1. Commit + push the MCP (omniverse_scene_mcp/) and back up the files git does not carry (CLAUDE.md, "
        "AGENTS.md, CLAUDE_PRO_START.md, .mcp.json, exam-prep/, composer-study/, isaacsim-study/, the course "
        f"folder...): {len(untracked)} untracked item(s) listed.",
        "2. On the PC: install the NVIDIA driver, Isaac Sim 6.1 (same version), Python 3.12, Git, Docker Desktop; "
        "rebuild your USD Composer from kit-app-template (copy source/, premake5.lua, repo.toml).",
        "3. Copy the workspace to the SAME path if you can (C:\\Users\\<you>\\Omniverse): then most absolute paths "
        "still work. If the user name differs, fix the paths listed below (asset_paths_fix for USD files).",
        "4. Recreate the venv / pip packages the router needs, start the router (start-isaac-mcp.ps1), install the "
        "watchdog (omniverse_scene_mcp/tools/install_router_watchdog.ps1), register .mcp.json in Claude Code and "
        "~/.codex/config.toml in Codex.",
        "5. Docker docs MCPs: copy the kit-usd-agents source + its .env (your NVIDIA key: copy by hand, never paste "
        "it in chat), rebuild the 4 images (build-docker.bat), run the containers with the same ports.",
        "6. First run on the PC: router_doctor, bridge_reload once by hand in each app, scene_gpu_budget (it will "
        "now read 16 GB), and open one study scene per app to check missing paths (asset_paths_report).",
    ]
    same_user = Path.home().name
    abs_count = len(text_hits) + len(usd_hits)
    plain = (f"{len(untracked)} untracked item(s) only a folder copy moves; {abs_count} file(s) hold absolute paths "
             f"(they keep working only if the PC uses the same folder, user '{same_user}'); "
             f"{len(big)} big install(s) to reinstall instead of copy.")
    result = {"ok": True, "read_only": dry_run is not False, "plain": plain, "steps": steps, **findings,
              "usd_files_scanned": len(usd_files), "never_printed": "The .env files hold your NVIDIA key: listed by "
                                                                     "name only, never read."}
    if dry_run is not False:
        return {**result, "dry_run": True, "written": False,
                "next_step": "pc_migration_check(dry_run=False) writes this as PC_MOVE_CHECKLIST.md."}
    out = root / "PC_MOVE_CHECKLIST.md"
    if out.exists():
        out = root / f"PC_MOVE_CHECKLIST_{datetime.now():%Y%m%d_%H%M%S}.md"
    lines = [f"# Moving the Omniverse workspace to the new PC", "", f"Made {datetime.now():%Y-%m-%d %H:%M} by "
             "pc_migration_check (read-only scan).", "", f"**Summary:** {plain}", "", "## Steps", ""] + steps
    lines += ["", "## Big folders: reinstall instead of copy", ""] + [
        f"- `{b['folder']}` ({b['gb']} GB{'' if b['size_complete'] else '+'}): {b['advice']}" for b in big]
    lines += ["", "## Files git does not carry (copy them yourself)", ""] + [f"- `{u}`" for u in untracked[:80]]
    lines += ["", "## Scripts/configs with absolute paths", ""] + [
        f"- `{h['file']}`: {', '.join(h['absolute_paths'][:3])}" for h in text_hits[:60]]
    lines += ["", "## USD files with absolute asset paths (fix with asset_paths_fix after the move)", ""] + [
        f"- `{h['file']}`: {h['count']} path(s), e.g. {h['absolute_paths'][0]}" for h in usd_hits[:60]]
    services = findings["services"]
    lines += ["", "## Services", "", f"- Docker containers: {services['docker_containers']}",
              f"- Docker .env files (NVIDIA key, copy by hand): {services['docker_env_files']}",
              f"- Startup shortcuts: {services['startup_shortcuts']}", f"- GPU here: {findings['gpu_here']}", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    return {**result, "dry_run": False, "written": True, "file": str(out)}
