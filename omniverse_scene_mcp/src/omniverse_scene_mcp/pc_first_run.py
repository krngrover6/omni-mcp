"""pc_first_run: one read-only check on the NEW computer after the workspace moved (planned for the RTX 5070 Ti PC,
~2026-12-18). Each line = ok / missing / warn with the exact next step, in the order to fix them:

GPU + driver (nvidia-smi), Python 3.12 + pxr for the router, the Isaac Sim 6.1 install, the user's USD Composer
build (kit-app-template), git branch + remote, Docker + the 4 NVIDIA docs containers, the ports (router 9905,
bridges 9910/9911, docs 9901-9904), .mcp.json registration, the router watchdog at login, free disk space, old
absolute paths still pointing at another folder (pc_path_fix fixes them), and whether scene_gpu_budget has a
calibration for THIS GPU yet. Nothing is started, installed or changed.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
from pathlib import Path
from typing import Any

from .pc_migration import _docker, _git, _workspace

PORTS = {9905: "router", 9910: "USD Composer bridge", 9911: "Isaac Sim bridge", 9901: "omni_ui_docs",
         9902: "kit_docs", 9903: "usd_code_docs", 9904: "isaac_sim_docs"}
DOC_CONTAINERS = ("isaacsim-mcp", "usd-code-mcp", "kit-mcp", "omni-ui-mcp")
CONTAINER_FOR_PORT = {9901: "omni-ui-mcp", 9902: "kit-mcp", 9903: "usd-code-mcp", 9904: "isaacsim-mcp"}
MIN_FREE_GB = 50


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


WINDOWS = os.name == "nt"


def _row(item: str, status: str, detail: str, fix: str = "") -> dict[str, str]:
    row = {"item": item, "status": status, "detail": detail}
    if fix and status != "ok":
        row["fix"] = fix
    return row


def pc_first_run(workspace: Any = None, old_root: Any = None) -> dict[str, Any]:
    """Read-only first-day check on a new computer: GPU/driver, Python + pxr, Isaac Sim 6.1 and 6.2, USD Composer build, git,
    Docker docs containers, ports, .mcp.json, watchdog, disk space, old absolute paths (old_root, e.g.
    'C:/Users/krngr/Omniverse'), GPU calibration. Returns ok/warn/missing rows, each with its fix, worst first."""
    from . import gpu_budget

    root = Path(workspace) if workspace else _workspace()
    rows: list[dict[str, str]] = []
    gpu = gpu_budget.gpu_now()
    if gpu:
        size = "16 GB class: Composer + Isaac can run together" if gpu["total_mb"] >= 15000 else \
            "under 16 GB: keep one app at a time"
        rows.append(_row("GPU", "ok", f"{gpu['gpu']}, {gpu['total_mb']} MB ({size})"))
    else:
        rows.append(_row("GPU", "missing", "nvidia-smi not found", "Install the NVIDIA Studio/Game Ready driver."))
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    rows.append(_row("Python", "ok" if version == "3.12" else "warn", f"router runs on Python {version}",
                     "Install Python 3.12 (the router and tests use it)."))
    try:
        from pxr import Usd  # noqa: F401

        rows.append(_row("USD (pxr) for the router", "ok", "importable"))
    except ImportError:
        rows.append(_row("USD (pxr) for the router", "missing", "pxr not importable",
                     "Recreate the venv (bowerbot-venv) or pip install usd-core in the router's Python." if WINDOWS else
                     "python3 -m venv router-venv && router-venv/bin/pip install -e './omniverse_scene_mcp[usd]'"))
    launcher = "isaac-sim.bat" if WINDOWS else "isaac-sim.sh"
    if WINDOWS:  # the Linux PC uses Isaac 6.2 only (the 6.1 Windows build does not run there)
        isaac = root / "isaacsim-6.1.0"
        rows.append(_row("Isaac Sim 6.1", "ok" if (isaac / launcher).is_file() else "missing", str(isaac),
                         "Install Isaac Sim 6.1 into that folder (same version as the laptop)."))
    isaac62 = root / "isaacsim-6.2.0"
    rows.append(_row("Isaac Sim 6.2 (NVIDIA course, Isaac Lab 3.0)", "ok" if (isaac62 / launcher).is_file()
                     else "missing", str(isaac62),
                     "Unzip Isaac Sim 6.2.0 into that folder, then recreate the junctions IsaacLab/_isaac_sim and "
                     "isaacsim-6.2.0/extension_examples (absolute paths) and run course_setup_check." if WINDOWS else
                     "Unzip the linux-x86_64 Isaac Sim 6.2.0 zip into that folder, run ./post_install.sh there, then "
                     "ln -s ../isaacsim-6.2.0 IsaacLab/_isaac_sim and run course_setup_check."))
    if (root / "microduck").is_dir():  # NVIDIA course folder: real folder in the workspace, junction in the home folder
        from .isaac_course import course_folder_layout

        rows.append(course_folder_layout(workspace=root)["row"])
    kit = root / "kit-app-template"
    pattern = "windows-x86_64/release/*.bat" if WINDOWS else "linux-x86_64/release/*.kit.sh"
    built = any((kit / "_build").glob(pattern)) if (kit / "_build").is_dir() else False
    rows.append(_row("USD Composer build", "ok" if built else ("warn" if kit.is_dir() else "missing"),
                     str(kit) + (" (built)" if built else " (not built)" if kit.is_dir() else ""),
                     "Copy source/ + premake5.lua + repo.toml, then run build.bat in kit-app-template." if WINDOWS else
                     "In kit-app-template: ./repo.sh build (downloads the Kit SDK + extensions)."))
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    remote = _git(root, "remote", "get-url", "origin")
    rows.append(_row("git", "ok" if branch and remote else "missing",
                     f"branch {branch[0] if branch else '?'}, remote {'set' if remote else 'missing'}",
                     "git clone the repo (branch wip/round7-9-handoff) or set the origin remote."))
    docker = _docker()
    if docker is None:
        rows.append(_row("Docker", "missing", "docker not installed",
                         "Install Docker Desktop, then rebuild the 4 docs images (build-docker.bat)." if WINDOWS else
                         "Install Docker Engine (sudo apt install the docker .debs), add yourself to the docker group, "
                         "then docker load -i the docs images tar."))
    elif docker and "note" in docker[0]:
        rows.append(_row("Docker", "warn", docker[0]["note"],
                         "Start Docker Desktop." if WINDOWS else
                         "Log out and back in (docker group)" if "permission" in docker[0]["note"] else
                         "sudo systemctl start docker"))
    else:
        names = {d.get("container") for d in docker}
        missing = [c for c in DOC_CONTAINERS if c not in names]
        rows.append(_row("Docs containers", "ok" if not missing else "missing",
                         f"{len(DOC_CONTAINERS) - len(missing)} of {len(DOC_CONTAINERS)} exist",
                         f"Create {', '.join(missing)} (docker run ... see CLAUDE_PRO_START.md section 3)."))
    for port, name in PORTS.items():
        is_open = _port_open(port)
        status = "ok" if is_open else ("missing" if port == 9905 else "warn")
        fix = (("Start the router: start-isaac-mcp.ps1" if WINDOWS else
                "Start the router: systemctl --user start omniverse-router (or ./start-isaac-mcp.sh)") if port == 9905 else
               "Open the app (the bridge starts with it)" if port in (9910, 9911) else
               f"docker start {CONTAINER_FOR_PORT.get(port, name)}" + (" (Docker Desktop must run)" if WINDOWS else ""))
        rows.append(_row(f"port {port} ({name})", status, "answering" if is_open else "closed", fix))
    mcp_json = root / ".mcp.json"
    registered = False
    if mcp_json.is_file():
        try:
            servers = json.loads(mcp_json.read_text(encoding="utf-8")).get("mcpServers", {})
            registered = "omniverse_router" in servers
        except ValueError:
            pass
    rows.append(_row(".mcp.json", "ok" if registered else "missing",
                     "omniverse_router registered" if registered else "no omniverse_router entry",
                     "Copy .mcp.json from the laptop (it is not in git) and reconnect with /mcp."))
    if WINDOWS:
        startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        watchdog = any("watchdog" in p.name.lower() for p in startup.glob("*.lnk")) if startup.is_dir() else False
        rows.append(_row("router watchdog at login", "ok" if watchdog else "warn",
                         "shortcut present" if watchdog else "no shortcut",
                         "In PowerShell: omniverse_scene_mcp/tools/install_router_watchdog.ps1."))
    else:
        from .doctor import _systemd_router_state

        service = _systemd_router_state()
        good = service["installed"] and service.get("enabled")
        rows.append(_row("router service at login (systemd)", "ok" if good else "warn",
                         service.get("last_log_line") or "no ~/.config/systemd/user/omniverse-router.service",
                         "Create ~/.config/systemd/user/omniverse-router.service, then "
                         "systemctl --user enable --now omniverse-router."))
    free_gb = shutil.disk_usage(root).free / 1e9
    rows.append(_row("free disk space", "ok" if free_gb >= MIN_FREE_GB else "warn", f"{free_gb:.0f} GB free",
                     f"Keep at least {MIN_FREE_GB} GB free (Isaac caches + shader caches grow)."))
    if isinstance(old_root, str) and old_root.strip():
        from .pc_path_fix import pc_path_fix

        paths = pc_path_fix(old_root, workspace=str(root))
        count = paths.get("files_to_change", 0) if paths.get("ok") else 0
        rows.append(_row("old absolute paths", "ok" if not count else "warn",
                         f"{count} file(s) still point at {old_root}",
                         f"pc_path_fix(old_root='{old_root}') previews the fix; dry_run=False applies it (.bak first)."))
    calibration = gpu_budget.calibration_factor(gpu["gpu"]) if gpu else None
    rows.append(_row("GPU calibration", "ok" if calibration else "warn",
                     f"+{calibration['overhead_mb']} MB per scene, x{calibration['slope']} ({calibration['samples']} sample(s))" if calibration
                     else "none for this GPU yet",
                     "gpu_calibrate(step='empty') on an empty stage, open a real scene, gpu_calibrate(step='scene')."))
    order = {"missing": 0, "warn": 1, "ok": 2}
    rows.sort(key=lambda r: order[r["status"]])
    bad = [r for r in rows if r["status"] != "ok"]
    plain = ("Everything is ready on this computer." if not bad else
             f"{len(bad)} thing(s) to do, most important first: " + "; ".join(f"{r['item']} ({r['status']})"
                                                                              for r in bad[:6]) + ".")
    return {"ok": True, "read_only": True, "workspace": str(root), "rows": rows, "to_do": len(bad), "plain": plain}
