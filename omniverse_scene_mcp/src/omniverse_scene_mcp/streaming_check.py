"""streaming_ready_check: is a kit-app-template project ready to web-stream? (read-only, never builds or runs).

The user's web-streaming project (Mercedes interviewer advice) uses kit-app-template + web-viewer-sample. Facts used
here come from the template's own files:
- a streaming LAYER is a .kit with template_name "omni.streaming_configuration" (or a dependency on
  omni.kit.livestream.app / omni.services.livestream.session for NVCF) that depends on a base app .kit
  (templates/apps/streaming_configs/README.md: "not standalone");
- `repo.bat build` pre-caches the extensions of every app listed in repo.toml [repo_precache_exts] apps;
- the build's extscache holds Windows junctions to the extension download cache; if that cache was cleaned the
  junction stays but points at nothing, and the app fails to start with a missing dependency;
- containerised streaming apps must be packaged on Linux (kit_app_streaming_config.md).

Found on this laptop 2026-12-09: the 3 livestream extensions' junctions (app/core/webrtc) point into a cleaned
AppData\\Local\\ov\\data\\exts\\v2 -> the streaming app cannot start until a rebuild downloads them again.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import tomllib
from pathlib import Path
from typing import Any

_STREAM_DEPS = ("omni.kit.livestream.app", "omni.kit.livestream.webrtc", "omni.services.livestream.session")
_LOCK = re.compile(r'"([A-Za-z0-9_.]+)-(\d[^"]*)"')
_HOSTS = (("ovextensionsprod.blob.core.windows.net", "extension downloads (repo.bat build)"),
          ("github.com", "git push / cloning web-viewer-sample"))


def _read_kit(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        data = {}
    if "## BEGIN GENERATED" in text or "BEGIN GENERATED PART" in text:
        part = text.split("BEGIN GENERATED PART", 1)[1]
        lock = _LOCK.findall(part)
    else:
        lock = []
    deps = list((data.get("dependencies") or {}).keys())
    if not deps:  # tomllib failed: fall back to a plain scan of the [dependencies] block
        block = re.search(r"\[dependencies\](.*?)(\n\[|\Z)", text, re.S)
        deps = re.findall(r'^\s*"([^"]+)"\s*=', block.group(1), re.M) if block else []
    package = data.get("package") or {}

    def field(key: str) -> str:
        if package.get(key):
            return str(package[key])
        found = re.search(rf'^\s*{key}\s*=\s*"([^"]*)"', text, re.M)  # Kit tolerates repeated tables; tomllib not
        return found.group(1) if found else ""

    return {"deps": deps, "lock": lock, "title": field("title"), "template_name": field("template_name")}


def _link_ok(path: Path) -> tuple[bool, str]:
    """(exists, target) for a folder that may be a junction/symlink whose target was deleted."""
    try:
        target = os.readlink(path) if (path.is_symlink() or os.path.isjunction(path)) else ""
    except OSError:
        target = ""
    return path.exists(), str(target).replace("\\\\?\\", "")


def _reachable(host: str, timeout: float) -> bool:
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except OSError:
        return False


def _webrtc_settings(folder: Path) -> dict[str, Any]:
    toml = folder / "config" / "extension.toml"
    if not toml.is_file():
        return {}
    found: dict[str, Any] = {}

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{prefix}.{key}" if prefix else str(key))
        elif re.search(r"port|signal|endpoint", prefix, re.I) and isinstance(node, (int, str, bool)):
            found[prefix] = node

    try:
        walk(tomllib.loads(toml.read_text(encoding="utf-8")).get("settings", {}), "")
    except (tomllib.TOMLDecodeError, OSError):
        return {}
    return dict(list(found.items())[:15])


def streaming_ready_check(project_dir: str = "", app: str = "", network: bool = True) -> dict[str, Any]:
    """Read-only: can this kit-app-template project web-stream? Streaming layer + base app, build present, every
    locked extension really on disk (broken cache links), network to NVIDIA's registry, web-viewer tools. Plain
    next steps; nothing is built or started."""
    root = Path(project_dir.strip()) if isinstance(project_dir, str) and project_dir.strip() else \
        Path(__file__).resolve().parents[3] / "kit-app-template"
    apps_dir = root / "source" / "apps"
    if not apps_dir.is_dir():
        return {"ok": False, "error": f"No source/apps in {root}: give the kit-app-template folder."}
    kits = {p.name: _read_kit(p) for p in sorted(apps_dir.glob("*.kit"))}
    streaming = {name: info for name, info in kits.items()
                 if info["template_name"] == "omni.streaming_configuration"
                 or any(dep in _STREAM_DEPS for dep in info["deps"])}
    if app:
        streaming = {name: info for name, info in streaming.items() if app in name}
    findings: list[dict[str, str]] = []
    steps: list[str] = []

    def add(severity: str, what: str, fix: str) -> None:
        findings.append({"severity": severity, "what": what, "fix": fix})

    if not streaming:
        add("error", "No streaming app in source/apps.",
            ".\\repo.bat template modify (or template new) and add the 'Omniverse Kit App Streaming (Default)' "
            "layer to your app, then .\\repo.bat build.")
    precache = ""
    repo_toml = root / "repo.toml"
    if repo_toml.is_file():
        precache = repo_toml.read_text(encoding="utf-8", errors="replace")
    build = root / "_build" / "windows-x86_64" / "release"
    extscache = build / "extscache"
    cached = {p.name: p for p in extscache.iterdir()} if extscache.is_dir() else {}
    apps_out = []
    for name, info in streaming.items():
        base = [dep for dep in info["deps"] if f"{dep}.kit" in kits]
        row: dict[str, Any] = {"app": name, "title": info["title"], "base_app": base[0] if base else None,
                               "kind": "NVCF" if "omni.services.livestream.session" in info["deps"] else "WebRTC "
                               "(self-managed / local)", "in_precache_list": name in precache,
                               "built": (build / f"{name}.bat").is_file()}
        if not base:
            add("error", f"{name} depends on no app .kit in source/apps: a streaming layer is not standalone.",
                "Add the base app as a dependency (\"my_company.my_editor\" = {}).")
        if not row["in_precache_list"]:
            add("warning", f"{name} is not in repo.toml [repo_precache_exts] apps: its extensions are not "
                           "downloaded at build time.", "Add it there, then .\\repo.bat build.")
        if not row["built"]:
            add("error", f"{name} has not been built (no {name}.bat in _build).", ".\\repo.bat build")
        # every extension the version lock asks for (the app's own lock + its base app's lock)
        lock = list(info["lock"]) + (kits[base[0] + ".kit"]["lock"] if base else [])
        missing, broken = [], []
        for ext, version in lock:
            hits = [n for n in cached if n.startswith(f"{ext}-{version.split('+')[0]}")]
            if not hits:
                missing.append(f"{ext}-{version}")
                continue
            exists, target = _link_ok(cached[hits[0]])
            if not exists:
                broken.append({"extension": hits[0], "points_at": target})
        row.update({"locked_extensions": len(lock), "missing": missing[:15], "missing_count": len(missing),
                    "broken_links": broken[:15], "broken_count": len(broken)})
        stream_bad = [b["extension"] for b in broken if "livestream" in b["extension"]] + \
                     [m for m in missing if "livestream" in m]
        if stream_bad:
            add("error", f"{name}: the streaming extension(s) {', '.join(s.split('-')[0] for s in stream_bad)} "
                         "are not on disk (cache link points at a deleted folder): the app fails at start.",
                ".\\repo.bat build in the kit-app-template folder downloads them again (needs internet to "
                "ovextensionsprod.blob.core.windows.net).")
        elif broken or missing:
            add("warning", f"{name}: {len(broken) + len(missing)} other locked extension(s) are not on disk.",
                ".\\repo.bat build downloads them again.")
        webrtc = [cached[n] for n in cached if n.startswith("omni.kit.livestream.webrtc-")]
        if webrtc and webrtc[0].exists():
            row["webrtc_settings"] = _webrtc_settings(webrtc[0])
        apps_out.append(row)
    kernel = build / "kit"
    if build.is_dir():
        exists, target = _link_ok(kernel)
        if not exists:
            add("error", f"The Kit SDK link _build/.../kit points at a missing folder ({target})." if target else
                "The build has no Kit SDK folder (_build/.../kit).", ".\\repo.bat build")
    net: dict[str, Any] = {}
    if network:
        for host, why in _HOSTS:
            net[host] = {"reachable": _reachable(host, 3.0), "needed_for": why}
        if apps_out and any(f["severity"] == "error" for f in findings) and \
                not net["ovextensionsprod.blob.core.windows.net"]["reachable"]:
            add("error", "NVIDIA's extension registry is not reachable from this network: a rebuild cannot "
                         "download anything.", "Try another network (phone hotspot) for the build.")
    viewer_dirs = [p for base in (root.parent, Path.home() / "Documents" / "GitHub") if base.is_dir()
                   for p in base.iterdir() if p.is_dir() and "web-viewer" in p.name.lower()]
    tools = {"node": bool(shutil.which("node")), "npm": bool(shutil.which("npm")), "git": bool(shutil.which("git"))}
    if not viewer_dirs:
        add("info", "No web-viewer-sample folder found next to the project or in Documents/GitHub.",
            "Later: git clone NVIDIA-Omniverse/web-viewer-sample, npm install, npm run dev (the browser client).")
    if not tools["node"]:
        add("info", "Node.js is not installed (the web-viewer-sample client needs it).",
            "Install Node.js LTS when you start the web-viewer part (ask before installing).")
    add("info", "Containerised streaming apps must be packaged on Linux (NVIDIA's streaming doc).",
        "Brev / a Linux machine for ./repo.sh package_container; local WebRTC streaming works on this PC.")
    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    errors = [f for f in findings if f["severity"] == "error"]
    return {"ok": True, "read_only": True, "project": str(root), "verdict": "not ready" if errors else "ready",
            "streaming_apps": apps_out, "network": net, "web_viewer": {"folders": [str(p) for p in viewer_dirs],
                                                                       **tools},
            "findings": findings,
            "next_step": (errors[0]["fix"] if errors else
                          "Start the streaming app's .bat from _build/windows-x86_64/release, then open the web "
                          "viewer client."),
            "note": "Nothing was built, started or downloaded."}
