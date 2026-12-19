"""NVIDIA's 6.2 course on Windows: setup check, command translation, background runs, lesson checkpoints."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

from omniverse_scene_mcp import features, isaac_course as course
from omniverse_scene_mcp.kit_index import version_label

PAGE = """# Getting Around Isaac Sim

## Add Gravity

1. Click **Create > Physics > Physics Scene**.

**Check:** the stage has a `PhysicsScene` prim with gravity of 9.81 toward -Z.

## Add a Ground

**Predict:** where will the cube stop?

**Check:** the cube falls and rests on the ground,
its center at 0.5 m.

Run `duck_walk.onnx` later.
"""


def _fake(tmp: Path) -> tuple[Path, Path, Path]:
    clone = tmp / "Getting-Started-With-Isaac-Sim"
    page = clone / "docs" / course.MODULES["building"] / "01-getting-around-isaac-sim.md"
    page.parent.mkdir(parents=True)
    page.write_text(PAGE, encoding="utf-8")
    scripts = clone / "course-files" / "robot-import" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "hello.py").write_text("print('RESULT: hello from the course')\n", encoding="utf-8")
    (clone / "course-files" / "robot-import" / "duck.usda").write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
    isaac = tmp / "isaacsim-6.2.0"
    (isaac / "exts" / "isaacsim.asset.validation").mkdir(parents=True)
    (isaac / "python.bat").write_text("@echo off\n", encoding="utf-8")
    return clone, tmp / "microduck", isaac


def test_setup_check_lists_missing_folder_lfs_pointer_and_blocked_lessons():
    tmp = Path(tempfile.mkdtemp())
    clone, duck, isaac = _fake(tmp)
    old = os.environ.get("OMNIVERSE_ROOT")
    os.environ["OMNIVERSE_ROOT"] = str(tmp / "workspace")
    try:
        result = course.course_setup_check(course_root=str(clone), microduck=str(duck), isaac=str(isaac), network=False)
    finally:
        os.environ.pop("OMNIVERSE_ROOT") if old is None else os.environ.__setitem__("OMNIVERSE_ROOT", old)
    rows = {r["item"]: r for r in result["checks"]}
    assert not result["ready_to_start"]
    fix = rows["Course folder ~/microduck"]["fix"]
    assert rows["Course folder ~/microduck"]["status"] == "missing"
    assert ("robocopy" in fix and "-ItemType Junction" in fix) if os.name == "nt" else ("cp -r" in fix and "ln -s" in fix)
    assert str(tmp / "workspace" / "microduck") in fix  # the real folder goes INTO the workspace (moves with it)
    assert rows["Git LFS files"]["status"] == "missing" and "git lfs pull" in rows["Git LFS files"]["fix"]
    assert rows["Isaac Sim 6.2"]["status"] == "ok"
    assert rows["Course extensions"]["status"] == "warn"  # only 1 of the 10 exists in the fake install
    assert result["blocked_lessons"] == {"building/01-getting-around-isaac-sim": ["sil/policies/duck_walk.onnx"]}
    statuses = [r["status"] for r in result["checks"]]
    assert statuses == sorted(statuses, key={"missing": 0, "warn": 1, "ok": 2}.get)
    assert all("fix" in r for r in result["checks"] if r["status"] != "ok")


def test_course_folder_layout_junction_real_folder_and_broken_junction():
    import subprocess

    tmp = Path(tempfile.mkdtemp())
    workspace, home = tmp / "ws", tmp / "home_microduck"
    (workspace / "microduck").mkdir(parents=True)
    missing = course.course_folder_layout(home, workspace=workspace)["row"]
    assert missing["status"] == "missing"
    if os.name == "nt":
        assert missing["fix"].startswith("New-Item") and "-ItemType Junction" in missing["fix"]
    else:
        assert missing["fix"].startswith("ln -s ")
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(home), str(workspace / "microduck")],
                              capture_output=True, check=False)
        if made.returncode == 0:
            assert course.course_folder_layout(home, workspace=workspace)["row"]["status"] == "ok"
            moved = course.course_folder_layout(home, workspace=tmp / "new_pc")["row"]  # junction aims at the old place
            assert moved["status"] == "warn"
            (workspace / "microduck").rmdir()  # target gone: the state right after copying the workspace elsewhere
            broken = course.course_folder_layout(home, workspace=workspace)["row"]
            assert broken["status"] == "missing" and "Remove-Item" in broken["fix"] and "robocopy" in broken["fix"]
            os.rmdir(home)
    real = tmp / "real_home_folder"
    real.mkdir()
    outside = course.course_folder_layout(real, workspace=workspace)["row"]
    assert outside["status"] == "warn" and ("/MOVE" if os.name == "nt" else "mv ") in outside["fix"]


def test_course_commands_are_translated_for_windows():
    tmp = Path(tempfile.mkdtemp())
    clone, duck, isaac = _fake(tmp)
    home = os.path.expanduser("~").replace("\\", "/")
    plan = course.course_command("./python.sh ~/microduck/robot-import/scripts/build_my_microduck.py \\\n  --x 1",
                                 microduck=str(duck), isaac=str(isaac))
    assert plan["ok"] and plan["kind"] == "isaac" and plan["exe"].endswith("python.bat" if os.name == "nt" else "python.sh")
    assert plan["args"] == [home + "/microduck/robot-import/scripts/build_my_microduck.py", "--x", "1"]
    venv = course.course_command("venv/bin/python scripts/stats.py datasets/seeded_500", microduck=str(duck), isaac=str(isaac))
    assert venv["kind"] == "venv" and venv["exe"].endswith(os.path.join("venv", "Scripts", "python.exe") if os.name == "nt" else "venv/bin/python")
    assert Path(venv["cwd"]) == duck / "synthetic-data"
    assert course.course_command("python3 -m venv venv")["kind"] == "setup"
    assert course.course_command("~/microduck/sil/sweep_sim.sh 0.25")["kind"] == "bash"
    cd = course.course_command("cd ~/microduck/sil && python3 sweep_table.py x.json")
    assert cd["ok"] and cd["cwd"].replace("\\", "/") == home + "/microduck/sil"


def test_course_run_previews_refuses_outside_scripts_and_runs_in_background():
    tmp = Path(tempfile.mkdtemp())
    clone, duck, isaac = _fake(tmp)
    (duck / "robot-import" / "scripts").mkdir(parents=True)
    (duck / "robot-import" / "scripts" / "hello.py").write_text("print('RESULT: hello from the course')\n", encoding="utf-8")
    old = {k: os.environ.get(k) for k in ("OMNIVERSE_ROOT", "OMNI_COURSE_ROOT")}
    os.environ["OMNIVERSE_ROOT"], os.environ["OMNI_COURSE_ROOT"] = str(tmp), str(clone)
    try:
        preview = course.course_run("python3 robot-import/scripts/hello.py", cwd=str(duck), microduck=str(duck), isaac=str(isaac))
        assert preview["ok"] and preview["dry_run"] and not preview["written"]
        outside = tmp / "elsewhere.py"
        outside.write_text("print(1)\n", encoding="utf-8")
        refused = course.course_run(f"python3 {outside.as_posix()}", microduck=str(duck), isaac=str(isaac), dry_run=False)
        assert not refused["ok"] and not refused["written"] and any("Only scripts" in p for p in refused["problems"])
        started = course.course_run("python3 robot-import/scripts/hello.py", cwd=str(duck), microduck=str(duck),
                                    isaac=str(isaac), dry_run=False)
        assert started["ok"] and started["written"] and started["job"]
        for _ in range(100):
            status = course.course_run_status(started["job"])
            if status["state"] != "running":
                break
            time.sleep(0.1)
        assert status["state"] == "finished", status
        assert status["result_lines"] == ["RESULT: hello from the course"], status
        assert course.course_run_status()["jobs"][0]["job"] == started["job"]
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_checkpoint_hides_numbers_until_reveal_and_measures_a_scene():
    tmp = Path(tempfile.mkdtemp())
    clone, _, _ = _fake(tmp)
    hidden = course.course_checkpoint("building/01", course_root=str(clone))
    assert hidden["ok"] and hidden["count"] == {"check": 2, "predict": 1}
    first = hidden["checks"][0]
    assert first["step"] == "Add Gravity" and "?" in first["text"] and "9.81" not in first["text"] and "-Z" in first["text"]
    shown = course.course_checkpoint("01", reveal=True, course_root=str(clone))
    assert shown["checks"][2]["text"] == "the cube falls and rests on the ground, its center at 0.5 m."
    assert shown["checks"][1]["kind"] == "predict"
    assert course.course_checkpoint(course_root=str(clone))["lessons"]["building"] == ["01-getting-around-isaac-sim (2 checks, 1 predict)"]
    assert not course.course_checkpoint("nothing-like-this", course_root=str(clone))["ok"]
    try:
        from pxr import Usd, UsdGeom, UsdPhysics
    except ImportError:
        return
    scene = tmp / "scene.usda"
    stage = Usd.Stage.CreateNew(str(scene))
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    cube = UsdGeom.Cube.Define(stage, "/World/Cube").GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(cube)
    UsdPhysics.CollisionAPI.Apply(cube)
    UsdPhysics.MassAPI.Apply(cube).CreateMassAttr(2.5)
    UsdPhysics.RevoluteJoint.Define(stage, "/World/Hinge")
    stage.GetRootLayer().Save()
    facts = course.course_checkpoint("01", scene_file=str(scene), course_root=str(clone))["scene_facts"]
    assert facts["upAxis"] == "Z" and facts["rigid_bodies"] == 1 and facts["colliders"] == 1
    assert facts["revolute_joints"] == 1 and facts["total_mass_kg"] == 2.5 and len(facts["physics_scenes"]) == 1


def test_registered_and_versions():
    assert features.FEATURES["course_run"].mutates and features.FEATURES["course_run"].location == "local"
    for name in ("course_setup_check", "course_run_status", "course_checkpoint"):
        assert not features.FEATURES[name].mutates and features.FEATURES[name].location == "local"
    assert version_label("C:/x/isaacsim-6.2.0") == "6.2.0" and version_label("D:/odd") == "odd"
    assert sys.version_info >= (3, 10)


def test_module_dunders_are_not_unknown_kit_names():
    from omniverse_scene_mcp.code_verify import verify_code
    from omniverse_scene_mcp.kit_index import shared_index

    if not shared_index().available:
        return  # no Isaac install on this machine (CI)
    result = verify_code("import omni.usd\nprint(omni.usd.__file__)\n", run=False)
    if result.get("ok") is False and "pxr" in str(result.get("error")):
        return
    assert not [p for p in result.get("problems", []) if "__file__" in p.get("message", "")], result


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_scene_files_under_home_microduck_are_read_from_the_workspace_copy():
    from omniverse_scene_mcp import file_stage

    tmp = Path(tempfile.mkdtemp())
    (tmp / "microduck" / "robot-import").mkdir(parents=True)
    (tmp / "microduck" / "robot-import" / "duck.usda").write_text("#usda 1.0\n", encoding="utf-8")
    home_path = os.path.join(os.path.expanduser("~"), "microduck", "robot-import", "duck.usda")
    resolved = file_stage.resolve_scene_file(home_path, workspace_root=tmp)
    assert Path(resolved) == (tmp / "microduck" / "robot-import" / "duck.usda").resolve(), resolved
    elsewhere = os.path.join(os.path.expanduser("~"), "Documents", "x.usda")
    try:
        file_stage.resolve_scene_file(elsewhere, workspace_root=tmp)
        raise AssertionError("a file outside the workspace must still be refused")
    except file_stage.SceneFileError:
        pass
