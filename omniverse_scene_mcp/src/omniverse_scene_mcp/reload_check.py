"""After a bridge hot-reload: did every omniverse_scene_mcp module really come back fresh from the workspace?

Seen live (2026-11-26): Composer still ran an older asset_edit after a reload that reported "reloaded", and the only
safe advice was "restart Composer to be sure". The reload scripts (composer-study/reload_composer_bridge.py and
isaacsim-study/reload_mcp_bridge.py) call module_freshness() after a successful swap, so the report names the exact
modules that are still the old objects or were loaded from another folder, instead of leaving it to a guess.
Pure Python: no Kit, no pxr, nothing is changed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

PACKAGE = "omniverse_scene_mcp"


def package_modules(modules: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The loaded omniverse_scene_mcp modules (the package and its submodules)."""
    table = sys.modules if modules is None else modules
    return {name: mod for name, mod in table.items() if name == PACKAGE or name.startswith(PACKAGE + ".")}


def module_freshness(
    old_modules: Mapping[str, Any],
    source_root: str | Path,
    modules: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare the package modules loaded now with the ones loaded before the reload.

    kept_from_before: module objects that are the very same objects as before the reload (old code still in use).
    outside_source: modules whose file is not under source_root (another copy of the package was imported).
    Returns {ok, modules, kept_from_before, outside_source, plain}. Never raises.
    """
    try:
        root = Path(source_root).resolve()
    except OSError:
        root = Path(source_root)
    now = package_modules(modules)
    kept: list[str] = []
    outside: list[str] = []
    for name, module in sorted(now.items()):
        if old_modules.get(name) is module and module is not None:
            kept.append(name)
        path = getattr(module, "__file__", None)
        if not path:
            continue
        try:
            resolved = Path(path).resolve()
        except OSError:
            continue
        if root != resolved and root not in resolved.parents:
            outside.append(f"{name}: {path}")
    ok = not kept and not outside
    if ok:
        plain = f"All {len(now)} omniverse_scene_mcp modules were loaded fresh from {root}."
    else:
        bits = []
        if kept:
            bits.append(f"{len(kept)} module(s) are still the old copy ({', '.join(kept[:5])})")
        if outside:
            bits.append(f"{len(outside)} module(s) came from another folder ({outside[0]})")
        plain = "; ".join(bits) + ". Restart the app (close and reopen it) so the new code is surely used."
    return {"ok": ok, "modules": len(now), "kept_from_before": kept[:20], "outside_source": outside[:20], "plain": plain}
