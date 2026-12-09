"""exam_lab: every lab file builds, its check fails before the task, and the lab's own Python solution passes it."""

from __future__ import annotations

import os
import tempfile

from omniverse_scene_mcp import exam_lab, features

def _require_pxr() -> None:
    """Skip (not fail) when the USD Python bindings are missing."""
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _with_lab_dir():
    folder = tempfile.mkdtemp()
    os.environ[exam_lab.LAB_DIR_ENV] = folder
    return folder


def test_every_lab_fails_first_then_passes_with_its_python():
    _require_pxr()
    _with_lab_dir()
    try:
        for name, data in exam_lab.LABS.items():
            preview = exam_lab.exam_lab(name)
            assert preview["dry_run"] and not preview["written"] and "#usda 1.0" in preview["usda"], name
            written = exam_lab.exam_lab(name, dry_run=False)
            assert written["written"], written
            before = exam_lab.exam_lab_check(name)
            assert before["ok"] and not before["passed"], (name, before)
            stage = exam_lab._open(exam_lab.lab_dir() / exam_lab._main_file(name))
            code = "\n".join(line for line in data["python"].splitlines() if "omni" not in line)
            exec(code, {"stage": stage})  # noqa: S102 - the lab's own reviewed solution
            stage.GetRootLayer().Save()
            after = exam_lab.exam_lab_check(name)
            assert after["passed"], (name, after["rows"])
    finally:
        os.environ.pop(exam_lab.LAB_DIR_ENV, None)


def test_existing_lab_file_is_kept_unless_overwrite_and_backed_up():
    _require_pxr()
    folder = _with_lab_dir()
    try:
        exam_lab.exam_lab("make_instances", dry_run=False)
        again = exam_lab.exam_lab("make_instances", dry_run=False)
        assert not again["written"] and again["already_there"]
        fresh = exam_lab.exam_lab("make_instances", overwrite=True, dry_run=False)
        assert fresh["written"] and fresh["backups"] and os.path.isfile(fresh["backups"][0])
        listing = exam_lab.exam_lab()
        assert len(listing["labs"]) == 10 and {l["objective"] for l in listing["labs"]} >= {"2.1", "2.5", "6.2", "6.4"}
        assert folder in listing["folder"]
    finally:
        os.environ.pop(exam_lab.LAB_DIR_ENV, None)


def test_recolor_that_breaks_instancing_is_not_a_pass():
    _require_pxr()
    _with_lab_dir()
    try:
        exam_lab.exam_lab("instance_recolor", dry_run=False)
        stage = exam_lab._open(exam_lab.lab_dir() / "instance_recolor.usda")
        shelf = stage.GetPrimAtPath("/World/Shelf_B")
        shelf.SetInstanceable(False)
        stage.GetPrimAtPath("/World/Shelf_B/Board").GetAttribute("primvars:displayColor")
        from pxr import Sdf, UsdGeom

        UsdGeom.PrimvarsAPI(stage.GetPrimAtPath("/World/Shelf_B/Board")).CreatePrimvar(
            "displayColor", Sdf.ValueTypeNames.Color3fArray).Set([(1.0, 0.0, 0.0)])
        stage.GetRootLayer().Save()
        result = exam_lab.exam_lab_check("instance_recolor")
        assert not result["passed"] and "instanceable was turned off" in result["plain"] + str(result["rows"])
    finally:
        os.environ.pop(exam_lab.LAB_DIR_ENV, None)


def test_registered():
    assert features.FEATURES["exam_lab"].mutates and features.FEATURES["exam_lab"].location == "local"
    assert not features.FEATURES["exam_lab_check"].mutates
