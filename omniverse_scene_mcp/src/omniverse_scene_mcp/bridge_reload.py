"""bridge_reload: reload an app's scene bridge without the Script Editor click.

Why (2026-12-02): after every MCP change the user had to open the Script Editor in Composer / Isaac Sim, open the
reload script and press Run. The reload scripts themselves stay the single source of truth (they self-test the new
code on temporary stages, swap the server on the port and put the old bridge back on ANY failure, and never touch the
open stage); this module only STARTS them:

  - Kit side (`bridge_reload_self`, runs inside the app through the running bridge): schedules the app's own reload
    script one second later on Kit's event loop, so the RPC reply is sent before the bridge is swapped.
  - Router side (`wait_for_result`, `summarize`): waits for the script's bridge-reload-result.json written after the
    request and turns it into a short answer.

The first time, a bridge that predates this module does not know bridge_reload_self: that one reload is still the
manual Script Editor click; every later one is automatic.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

SCRIPTS = {
    "composer": ("composer-study", "reload_composer_bridge.py"),
    "isaac": ("isaacsim-study", "reload_mcp_bridge.py"),
}
RESULT_NAME = "bridge-reload-result.json"
STAMP = "%Y-%m-%d %H:%M:%S"
_GOOD = ("reloaded",)


def workspace_root() -> Path:
    """$OMNIVERSE_ROOT, else the workspace this package lives in (…/omniverse_scene_mcp/src/omniverse_scene_mcp)."""
    env = os.environ.get("OMNIVERSE_ROOT", "").strip()
    return Path(env) if env else Path(__file__).resolve().parents[3]


def script_path(app: str, workspace: Path | None = None) -> Path:
    folder, name = SCRIPTS[app]
    return (workspace or workspace_root()) / folder / name


def result_path(app: str, workspace: Path | None = None) -> Path:
    return (workspace or workspace_root()) / SCRIPTS[app][0] / RESULT_NAME


def bridge_reload_self(app: str, delay_seconds: float = 1.0) -> dict[str, Any]:
    """Kit only: run this app's own bridge reload script (composer-study/reload_composer_bridge.py or
    isaacsim-study/reload_mcp_bridge.py) one second from now, exactly like Script Editor > Run. The script self-tests
    the new code first and keeps or restores the old bridge on any failure; the open scene is never changed."""
    import asyncio
    import runpy

    if app not in SCRIPTS:
        return {"ok": False, "error": f"app must be one of {sorted(SCRIPTS)}"}
    script = script_path(app)
    if not script.is_file():
        return {"ok": False, "error": f"Reload script not found: {script}"}
    try:
        delay = min(max(float(delay_seconds), 0.2), 10.0)
    except (TypeError, ValueError):
        return {"ok": False, "error": "delay_seconds must be a number"}

    def run() -> None:
        try:
            runpy.run_path(str(script), run_name="__main__")
        except Exception as exc:  # noqa: BLE001 - the script writes its own result file; this is a last resort
            failed = {"started": time.strftime(STAMP), "status": "failed",
                      "error": f"Starting the reload script failed: {type(exc).__name__}: {exc}"[:600]}
            try:
                result_path(app).write_text(json.dumps(failed, indent=2), encoding="utf-8")
            except OSError:
                pass

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.get_event_loop()  # Kit main-thread RPC handler, outside a coroutine
    loop.call_later(delay, run)
    return {"ok": True, "scheduled": True, "app": app, "script": str(script), "result_file": str(result_path(app)),
            "requested": time.strftime(STAMP), "starts_in_seconds": delay}


def read_result(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


async def wait_for_result(path: Path, since: str, wait_seconds: float,
                          sleep: Callable[[float], Any] | None = None) -> dict[str, Any] | None:
    """The reload report written for a request made at `since` (STAMP text), or None after wait_seconds.

    The script stamps `started` when it begins and writes the file once at the end, so a report whose `started` is
    not older than the request is the answer to it."""
    import asyncio

    pause = sleep or asyncio.sleep
    deadline = time.monotonic() + wait_seconds
    while True:
        report = read_result(path)
        if report and str(report.get("started", "")) >= since:
            return report
        if time.monotonic() >= deadline:
            return None
        await pause(1.0)


def summarize(app: str, report: dict[str, Any] | None, waited: float) -> dict[str, Any]:
    """Short answer for the user from a bridge-reload-result.json report."""
    label = {"composer": "USD Composer", "isaac": "Isaac Sim"}[app]
    if report is None:
        return {"ok": False, "app": app, "status": "no_result_yet",
                "plain": f"{label} did not write a reload result within {waited:.0f} s. The app may be busy (loading a "
                         "big scene) or not redrawing; check again with bridge_reload_status, or reload by hand: "
                         f"Window > Script Editor > File > Open {'/'.join(SCRIPTS[app])} > Run."}
    status = str(report.get("status", "unknown"))
    out: dict[str, Any] = {"ok": status in _GOOD, "app": app, "status": status, "started": report.get("started"),
                           "rpc_version": report.get("rpc_version")}
    modules = report.get("modules")
    if isinstance(modules, dict) and modules.get("plain"):
        out["modules"] = modules["plain"]
    tests = report.get("self_tests")
    if isinstance(tests, dict):
        def count(key: str) -> int:
            value = tests.get(key)
            number = len(value) if isinstance(value, list) else int(value or 0)
            return number + int(tests.get(f"{key}_not_listed") or 0)

        out["self_tests"] = {"passed": count("passed"), "failed": count("failed")}
    if report.get("error"):
        out["error"] = str(report["error"])[-600:]
    plain = {
        "reloaded": f"{label} bridge reloaded with the new code; the open scene was not changed.",
        "reloaded_restart_recommended": f"{label} bridge reloaded, but some modules stayed old: close and reopen "
                                        f"{label} (save first if you want to keep your scene) to be sure.",
        "reloaded_without_extended_rpc": f"{label} bridge reloaded, but without the extended tools: see the error.",
        "kept_old_bridge": f"The new code failed its self-test in {label}, so the old bridge keeps running "
                           "(nothing changed). The error says why.",
        "restored_old_bridge": f"The swap failed in {label}; the old bridge was put back (nothing changed).",
    }
    out["plain"] = plain.get(status, f"{label} reload finished with status '{status}'.")
    return out
