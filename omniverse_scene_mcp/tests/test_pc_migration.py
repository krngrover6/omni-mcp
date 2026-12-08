"""pc_migration_check on a tiny fake workspace: absolute paths in scripts and USD files, big installs, checklist file."""

from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, pc_migration


def test_pc_migration_finds_absolute_paths_and_writes_a_checklist():
    root = Path(tempfile.mkdtemp())
    (root / "start-router.ps1").write_text('Set-Location "C:\\Users\\someone\\Omniverse"\n', encoding="utf-8")
    (root / "relative.ps1").write_text("Set-Location $PSScriptRoot\n", encoding="utf-8")
    (root / "isaacsim-6.1.0").mkdir()
    (root / "isaacsim-6.1.0" / "kit.exe").write_bytes(b"x" * 1000)
    study = root / "composer-study"
    study.mkdir()
    (study / "scene.usda").write_text(
        '#usda 1.0\ndef "World" (\n    prepend references = @C:/Users/someone/Omniverse/car.usdz@\n)\n{\n}\n'
        'def "Local" (\n    prepend references = @./crate.usda@\n)\n{\n}\n', encoding="utf-8")
    (study / "crate.usda").write_text('#usda 1.0\ndef "Crate"\n{\n}\n', encoding="utf-8")
    result = pc_migration.pc_migration_check(workspace=str(root))
    assert result["ok"] and result["dry_run"] and not result["written"], result
    scripts = [h["file"] for h in result["scripts_with_absolute_paths"]]
    assert scripts == ["start-router.ps1"], scripts
    try:
        import pxr  # noqa: F401
    except ImportError:  # pragma: no cover
        pass
    else:
        usd = result["usd_files_with_absolute_paths"]
        assert len(usd) == 1 and usd[0]["absolute_paths"] == ["C:/Users/someone/Omniverse/car.usdz"], usd
    big = {b["folder"]: b for b in result["reinstall_instead_of_copy"]}
    assert "isaacsim-6.1.0" in big and big["isaacsim-6.1.0"]["size_complete"]
    assert result["steps"] and "never" in result["never_printed"]
    written = pc_migration.pc_migration_check(workspace=str(root), dry_run=False)
    assert written["written"] and Path(written["file"]).is_file()
    again = pc_migration.pc_migration_check(workspace=str(root), dry_run=False)
    assert again["file"] != written["file"]  # never over an existing checklist
    assert "start-router.ps1" in Path(written["file"]).read_text(encoding="utf-8")
    assert features.FEATURES["pc_migration_check"].mutates and features.FEATURES["pc_migration_check"].location == \
        "local"
