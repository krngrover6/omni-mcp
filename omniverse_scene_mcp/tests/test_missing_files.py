"""missing_file_finder: finds a same-named texture elsewhere in the project, prefers the closest folder match, skips
unused leftovers, changes only the files named, and backs up first."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from omniverse_scene_mcp import features
from omniverse_scene_mcp.missing_files import backup_file, missing_file_finder


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _project(root: Path) -> Path:
    from pxr import Sdf, Usd, UsdShade

    (root / "Assets" / "Material" / "textures").mkdir(parents=True)
    (root / "Assets" / "Material" / "textures" / "Fence_Albedo.png").write_bytes(b"png")
    (root / "Old" / "Fence_Albedo.png").parent.mkdir()
    (root / "Old" / "Fence_Albedo.png").write_bytes(b"png")  # a worse match: no 'textures' folder
    (root / "Factory" / "Props").mkdir(parents=True)
    fence = Usd.Stage.CreateNew(str(root / "Factory" / "Props" / "Fence.usda"))
    fence.SetDefaultPrim(fence.DefinePrim("/Fence", "Xform"))
    tex = UsdShade.Shader.Define(fence, "/Fence/Looks/M/Tex")
    tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("./textures/Fence_Albedo.png"))
    tex.CreateInput("other", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("./textures/Nowhere.png"))
    fence.Save()
    scene = Usd.Stage.CreateNew(str(root / "Factory" / "Factory.usda"))
    scene.DefinePrim("/World/Fence").GetReferences().AddReference("./Props/Fence.usda")
    scene.Save()
    return root / "Factory" / "Factory.usda"


def test_preview_then_fix_only_the_named_file():
    _require_pxr()
    from pxr import Usd, UsdShade

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            scene = _project(Path(tmp))
            fence_file = Path(tmp) / "Factory" / "Props" / "Fence.usda"
            before = fence_file.read_text(encoding="utf-8")
            preview = missing_file_finder(str(scene))
            assert preview["ok"] and preview["dry_run"] and preview["missing"] == 2, preview
            assert preview["fixes"] == [{"file": "Fence.usda", "written": "./textures/Fence_Albedo.png",
                                         "fix": "../../Assets/Material/textures/Fence_Albedo.png",
                                         "other_matches": ["Old/Fence_Albedo.png"]}], preview["fixes"]
            assert preview["not_found_anywhere"] == [{"file": "Fence.usda", "written": "./textures/Nowhere.png"}]
            assert fence_file.read_text(encoding="utf-8") == before  # preview wrote nothing
            assert not missing_file_finder(str(scene), dry_run=False)["ok"]  # must name the files
            assert not missing_file_finder(str(scene), dry_run=False, layers=["Other.usda"])["ok"]
            done = missing_file_finder(str(scene), dry_run=False, layers=["Fence.usda"])
            assert done["ok"] and done["changed"] == [{"file": "Fence.usda", "paths_changed": 1}], done
            assert done["backups"] == ["Fence.usda.bak"]
            assert (Path(tmp) / "Factory" / "Props" / "Fence.usda.bak").read_text(encoding="utf-8") == before
            stage = Usd.Stage.Open(str(scene))
            tex = UsdShade.Shader(stage.GetPrimAtPath("/World/Fence/Looks/M/Tex"))
            resolved = tex.GetInput("file").Get().resolvedPath
            assert resolved and Path(resolved).is_file(), resolved
            again = missing_file_finder(str(scene))
            assert again["missing"] == 1 and again["fixable"] == 0
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)


def test_backup_never_overwrites_an_older_one():
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "a.usda"
        target.write_text("v1", encoding="utf-8")
        assert backup_file(str(target)).endswith("a.usda.bak")
        target.write_text("v2", encoding="utf-8")
        second = backup_file(str(target))
        assert second != str(target) + ".bak" and Path(second).read_text(encoding="utf-8") == "v2"
        assert (Path(tmp) / "a.usda.bak").read_text(encoding="utf-8") == "v1"


def test_bad_input_and_registration():
    _require_pxr()
    assert not missing_file_finder("C:/nowhere/none.usda")["ok"]
    assert features.FEATURES["missing_file_finder"].location == "local"
