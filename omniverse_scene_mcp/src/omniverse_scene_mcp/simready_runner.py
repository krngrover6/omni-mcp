"""Run NVIDIA's SimReady profile validation on a saved USD file, outside Kit, and print one JSON line.

This is the engine behind Isaac Sim 6.2's Window > SimReady Asset Validation, rebuilt from the installed extensions
(isaacsim.asset.validation = the SimReady tiers, isaacsim.asset.validation.ui = profile resolver, and
omni.asset_validator.core's pure-Python engine usd_validation_nvidia). It needs Isaac's own Python (numpy + pxr), so
the router starts it with <isaac>/python.bat:  python.bat simready_runner.py <isaac root> <file> <profile> [version]
No stage is changed or saved: the file is opened read-only by the engine.
"""

from __future__ import annotations

import glob
import importlib.util
import json
import os
import sys
import time
import types


def _load(isaac: str):
    here = os.path.dirname(os.path.abspath(__file__))  # the MCP package folder must not shadow the validator's modules
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    core = sorted(glob.glob(f"{isaac}/extscache/omni.asset_validator.core-*"))
    if not core:
        raise RuntimeError(f"omni.asset_validator.core is not in {isaac}/extscache")
    sys.path += [f"{core[-1]}/pip_prebundle", f"{isaac}/exts/isaacsim.asset.validation/pip_prebundle"]
    import usd_validation_nvidia as engine  # noqa: PLC0415

    # The window's resolver imports omni.asset_validator.core (Kit); the same names live in the pure engine.
    sys.modules.setdefault("omni", types.ModuleType("omni"))
    sys.modules["omni.asset_validator"] = types.ModuleType("omni.asset_validator")
    sys.modules["omni.asset_validator.core"] = engine
    path = f"{isaac}/exts/isaacsim.asset.validation.ui/isaacsim/asset/validation/ui/profile_resolver.py"
    spec = importlib.util.spec_from_file_location("simready_profile_resolver", path)
    resolver = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = resolver
    spec.loader.exec_module(resolver)
    return engine, resolver


def run(isaac: str, file: str, profile: str, version: str | None) -> dict:
    engine, resolver_module = _load(isaac)
    resolver = resolver_module.ProfileResolver()
    if profile not in resolver.profile_ids:
        return {"ok": False, "error": f"unknown profile {profile!r}", "profiles": list(resolver.profile_ids)}
    versions = resolver.versions(profile)
    version = version or versions[0]
    if version not in versions:
        return {"ok": False, "error": f"profile {profile} has no version {version}", "versions": list(versions)}
    resolved = resolver.resolve(profile, version)
    features = [f for f in resolved.features if not f.optional]  # the window's default: optional features off
    registry = engine.RequirementsRegistry()
    requirements: dict = {}
    for feature in features:
        for requirement in feature.requirements:
            requirements.setdefault((requirement.code, requirement.version), requirement)
    validator = engine.ValidationEngine(init_rules=False)
    for requirement in requirements.values():
        if registry.is_implemented(requirement):
            validator.enable_requirement(requirement)
    started = time.time()
    issues = list(validator.validate(file).issues())
    rows, seen = [], set()
    for feature in features:
        for requirement in feature.requirements:
            if requirement.code in seen:
                continue
            seen.add(requirement.code)
            found = [i for i in issues if i.requirement is not None and i.requirement.code == requirement.code]
            severities = {str(i.severity).split(".")[-1] for i in found}
            if not registry.is_implemented(requirement):
                status = "Not implemented"
            elif "ERROR" in severities:
                status = "Error"
            elif "FAILURE" in severities:
                status = "Fail"
            elif "WARNING" in severities:
                status = "Warning"
            else:
                status = "Pass"
            rows.append({
                "code": requirement.code.removeprefix("com.nvidia.simready."), "name": requirement.display_name,
                "feature": feature.definition.display_name, "status": status,
                "guidance": (requirement.message or "")[:400],
                "doc": requirement.path or "",
                "findings": [{"severity": str(i.severity).split(".")[-1], "message": (i.message or "")[:300],
                              "at": str(getattr(getattr(i, "at", None), "path", "") or "")} for i in found[:5]],
            })
        for code in feature.missing_requirements:
            if code not in seen:
                seen.add(code)
                rows.append({"code": code, "name": code, "feature": feature.definition.display_name,
                             "status": "Not implemented", "guidance": "", "doc": "", "findings": []})
    return {"ok": True, "profile": profile, "version": version, "versions": list(versions),
            "seconds": round(time.time() - started, 1), "rows": rows,
            "features": [f.definition.display_name for f in features],
            "optional_features_off": [f.definition.display_name for f in resolved.features if f.optional]}


if __name__ == "__main__":
    try:
        result = run(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
    except Exception as exc:  # report, never a traceback the router can't read
        import traceback

        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1200:]}
    print("SIMREADY_JSON " + json.dumps(result))
