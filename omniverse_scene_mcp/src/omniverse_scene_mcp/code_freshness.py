"""Is the running code the code on disk? (seen live 2026-12-09: after a bridge reload Composer still ran the OLD
frame_cap, and the router, not yet restarted, checked arguments against its own old copy: both looked like bugs in the
new code.)

For every loaded omniverse_scene_mcp module, the module's source on disk is compiled again and each top-level
function / class method is compared, bytecode against bytecode, with what is loaded in memory. A difference means
the process runs stale code: reload the bridge (Kit) or restart the router. Read-only; nothing is imported or run.
"""
from __future__ import annotations

import os
import sys
import types
from typing import Any

PACKAGE = "omniverse_scene_mcp"


def _fingerprint(code: types.CodeType) -> tuple:
    """Bytecode alone misses changed constants (return 1 vs return 2): add constants, names and arguments."""
    consts = tuple(_fingerprint(c) if isinstance(c, types.CodeType) else
                   repr(sorted(map(repr, c))) if isinstance(c, frozenset) else repr(c) for c in code.co_consts)
    return code.co_code, consts, code.co_names, code.co_varnames


def _code_objects(code: types.CodeType, prefix: str = "") -> dict[str, tuple]:
    """name -> bytecode for the functions defined in a compiled module (top level and one class level)."""
    found: dict[str, tuple] = {}
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            name = f"{prefix}{const.co_name}"
            if const.co_name not in ("<lambda>", "<genexpr>", "<listcomp>", "<dictcomp>", "<setcomp>"):
                found.setdefault(name, _fingerprint(const))
            if not prefix and const.co_name[:1].isupper():  # a class body: its methods
                found.update(_code_objects(const, f"{const.co_name}."))
    return found


def _real_code(value: Any, name: str) -> tuple | None:
    """Bytecode of the function itself, through decorators (functools.wraps); None when a decorator hides it
    (a wrapper whose own code is not the function's: cannot be compared, so not judged)."""
    import inspect

    function = getattr(value, "__func__", value)
    if not isinstance(function, types.FunctionType):
        return None
    try:
        function = inspect.unwrap(function)
    except ValueError:
        return None
    return _fingerprint(function.__code__) if function.__code__.co_name == name else None


def _loaded_objects(module: types.ModuleType) -> dict[str, tuple]:
    found: dict[str, tuple] = {}
    for name, value in vars(module).items():
        if isinstance(value, type):
            if value.__module__ != module.__name__:
                continue
            for attr, member in vars(value).items():
                code = _real_code(member, attr)
                if code is not None:
                    found[f"{name}.{attr}"] = code
        elif getattr(value, "__module__", None) == module.__name__ or isinstance(value, types.FunctionType):
            code = _real_code(value, name)
            if code is not None:
                found[name] = code
    return found


def module_freshness(module: types.ModuleType) -> dict[str, Any] | None:
    path = getattr(module, "__file__", None)
    if not path or not path.endswith(".py") or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            disk = _code_objects(compile(handle.read(), path, "exec"))
    except (OSError, SyntaxError, ValueError) as exc:
        return {"module": module.__name__, "stale": True, "why": f"disk file does not compile: {exc}"[:200]}
    loaded = _loaded_objects(module)
    changed = sorted(name for name, code in loaded.items() if name in disk and disk[name] != code)
    names = vars(module)
    missing = sorted(name for name in disk if "." not in name and name not in names and not name.startswith(("<", "_")))
    if not changed and not missing:
        return {"module": module.__name__, "stale": False}
    return {"module": module.__name__, "stale": True, "changed_functions": changed[:10],
            "new_on_disk_not_loaded": missing[:10], "loaded_from": _origin(module)}


def _origin(module: types.ModuleType) -> dict[str, Any]:
    """Where this process got the module from, to find WHY it is stale (seen 2026-12-09: Composer kept an old
    exam_readiness through two reloads while the router had the new one)."""
    spec = getattr(module, "__spec__", None)
    loader = getattr(spec, "loader", None) if spec else None
    cached = getattr(module, "__cached__", None)
    info: dict[str, Any] = {"file": getattr(module, "__file__", None),
                            "loader": type(loader).__name__ if loader is not None else None,
                            "cached": cached, "python": sys.version.split()[0],
                            "dont_write_bytecode": sys.dont_write_bytecode,
                            "pycache_prefix": getattr(sys, "pycache_prefix", None)}
    try:
        info["source_mtime"] = os.path.getmtime(info["file"])
        if cached and os.path.isfile(cached):
            info["cached_mtime"] = os.path.getmtime(cached)
    except (OSError, TypeError):
        pass
    return info


def code_freshness() -> dict[str, Any]:
    """Read-only: for every loaded omniverse_scene_mcp module in THIS process, whether its functions match the .py
    file on disk (compiled again and compared bytecode for bytecode). Stale modules = this process runs old code:
    bridge_reload (Composer / Isaac) or restart the router. Every module the feature list names is imported first
    (feature modules load lazily: the stale one may be one nobody has called yet)."""
    import importlib

    from .features import FEATURES

    not_importable = []
    for module_name in sorted({spec.module for spec in FEATURES.values()}):
        try:
            importlib.import_module(f"{PACKAGE}.{module_name}")
        except Exception as exc:  # noqa: BLE001 - e.g. a Kit-only import in the router: reported, not fatal
            not_importable.append(f"{module_name}: {type(exc).__name__}")
    rows = []
    for name, module in sorted(sys.modules.items()):
        if (name == PACKAGE or name.startswith(PACKAGE + ".")) and isinstance(module, types.ModuleType):
            row = module_freshness(module)
            if row is not None:
                rows.append(row)
    stale = [row for row in rows if row["stale"]]
    return {"ok": True, "read_only": True, "process": os.path.basename(sys.executable), "modules_checked": len(rows),
            "stale": stale, "not_importable_here": not_importable[:10],
            "plain": ("All loaded modules match the files on disk." if not stale else
                      f"{len(stale)} module(s) run OLD code: {', '.join(r['module'].split('.')[-1] for r in stale[:8])}. "
                      "Kit: bridge_reload (again; if it stays stale, restart the app). Router: restart it.")}
