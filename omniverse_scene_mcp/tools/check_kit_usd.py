"""Test against installed Kit USD bindings without starting Kit or contacting a bridge.

Run with a Python matching Kit's major/minor (3.12 for Isaac Sim 6.1 / 6.2):
  python -I omniverse_scene_mcp/tools/check_kit_usd.py isaacsim-6.1.0          (Windows)
  router-venv/bin/python -I omniverse_scene_mcp/tools/check_kit_usd.py isaacsim-6.2.0   (Linux)
Only loads USD DLLs and runs tests on temporary stages. No app, service or reload.
"""
from __future__ import annotations

import os
import ctypes
from pathlib import Path
import sys


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: check_kit_usd.py <installed Kit/Isaac directory> [test selectors]")
    root = Path(sys.argv[1]).resolve()
    candidates = [p for base in (root / "extscache", root / "exts", root / "kit" / "exts")
                  for p in base.glob("omni.usd.libs-*") if (p / "pxr").is_dir()]
    if len(candidates) != 1:
        raise SystemExit(f"Expected one installed omni.usd.libs, found {len(candidates)}; no runtime changed")
    usd = candidates[0]
    if os.name != "nt":
        # Linux: the dynamic loader reads LD_LIBRARY_PATH only at process start, so restart once with USD's bin/
        # (and Kit's own libraries) on it. Changes nothing outside this one test process.
        wanted = [str(p) for p in (usd / "bin", root / "kit", root / "kit" / "python" / "lib") if p.is_dir()]
        current = os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep)
        if not all(w in current for w in wanted):
            env = dict(os.environ, LD_LIBRARY_PATH=os.pathsep.join(wanted + [c for c in current if c]))
            env.pop("PYTHONPATH", None)
            os.execve(sys.executable, [sys.executable, "-I", *sys.argv], env)
        handles = []
    else:
        handles = [os.add_dll_directory(str(p)) for p in (usd / "bin", root / "kit", root / "kit" / "python") if p.is_dir()]
    sys.path.insert(0, str(usd))
    if not (usd / "pxr" / "__init__.py").is_file():
        # Kit's pxr folder is a namespace package: a regular 'pxr' (usd-core in the router venv) would always win
        # over it, whatever the sys.path order. Pin the package to Kit's folder before anything imports pxr.
        import importlib.machinery
        import importlib.util

        spec = importlib.machinery.ModuleSpec("pxr", None, is_package=True)
        spec.submodule_search_locations = [str(usd / "pxr")]
        sys.modules["pxr"] = importlib.util.module_from_spec(spec)
    from pxr import Plug, Usd
    # Kit normally supplies this plugin directory during app startup. Register
    # the installed resources explicitly in this app-free compatibility process.
    Plug.Registry().RegisterPlugins(str(usd / "bin" / "usd"))
    version = Usd.GetVersion()
    print(f"Installed Kit USD: {version}; bindings: {usd}", flush=True)
    if version != (0, 25, 11):
        raise SystemExit(f"Expected USD 25.11 for this compatibility check, found {version}")
    # Plug's Windows loader does not use CPython's AddDllDirectory search flags.
    # Preload these installed validator DLLs with the same scoped DLL directories;
    # their transitive dependencies then resolve without changing PATH or Kit.
    if os.name == "nt":
        handles.extend(ctypes.WinDLL(str(p)) for p in sorted((usd / "bin").glob("usd_*Validators.dll")))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_tests
    return run_tests.main(sys.argv[2:] or ['-q'])


if __name__ == "__main__":
    raise SystemExit(main())
