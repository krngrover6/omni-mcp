"""pc_path_fix on a fake moved workspace: scripts keep their slash style, USD asset paths move, .bak first."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, pc_path_fix


def test_pc_path_fix_previews_then_rewrites_with_backups():
    root = Path(tempfile.mkdtemp())
    (root / "start.ps1").write_text('Set-Location "C:\\Users\\old\\Omniverse\\study"\n', encoding="utf-8")
    (root / "cfg.json").write_text(json.dumps({"path": "C:\\Users\\old\\Omniverse\\x.usd",
                                               "other": "C:/Users/old/OmniverseExtra/y"}), encoding="utf-8")
    (root / "run.yaml").write_text("scene: c:/users/OLD/omniverse/a.usda\n", encoding="utf-8")
    (root / "keep.py").write_text("print('nothing here')\n", encoding="utf-8")
    (root / ".env").write_text("KEY=C:/Users/old/Omniverse\n", encoding="utf-8")
    try:
        from pxr import Sdf, Usd
    except ImportError:  # pragma: no cover
        Usd = None
    if Usd is not None:
        stage = Usd.Stage.CreateNew(str(root / "scene.usda"))
        prim = stage.DefinePrim("/World/Car")
        prim.GetReferences().AddReference("C:/Users/old/Omniverse/assets/car.usd")
        stage.DefinePrim("/World/Local").GetReferences().AddReference("./crate.usda")
        stage.GetRootLayer().Save()
    preview = pc_path_fix.pc_path_fix("C:/Users/old/Omniverse", "D:/Work/Omniverse", workspace=str(root))
    assert preview["ok"] and preview["dry_run"] and not preview["written"], preview
    texts = {c["file"]: c["replacements"] for c in preview["text_files"]}
    assert texts == {"start.ps1": 1, "cfg.json": 1, "run.yaml": 1}, texts  # OmniverseExtra is another folder
    assert "old" in (root / "start.ps1").read_text(encoding="utf-8")  # preview wrote nothing
    if Usd is not None:
        assert preview["usd_files"][0]["file"] == "scene.usda" and preview["usd_files"][0]["asset_paths"] == 1
    done = pc_path_fix.pc_path_fix("C:/Users/old/Omniverse", "D:/Work/Omniverse", workspace=str(root),
                                   dry_run=False)
    assert done["written"] and (root / "start.ps1.bak").is_file()
    assert (root / "start.ps1").read_text(encoding="utf-8") == 'Set-Location "D:\\Work\\Omniverse\\study"\n'
    data = json.loads((root / "cfg.json").read_text(encoding="utf-8"))
    assert data["path"] == "D:\\Work\\Omniverse\\x.usd" and data["other"] == "C:/Users/old/OmniverseExtra/y"
    assert (root / "run.yaml").read_text(encoding="utf-8") == "scene: D:/Work/Omniverse/a.usda\n"
    assert "old" in (root / ".env").read_text(encoding="utf-8")  # never touched
    if Usd is not None:
        layer = Sdf.Layer.FindOrOpen(str(root / "scene.usda"))
        layer.Reload()
        refs = [str(r.assetPath) for r in layer.GetPrimAtPath("/World/Car").referenceList.prependedItems]
        assert refs == ["D:/Work/Omniverse/assets/car.usd"], refs
        local = [str(r.assetPath) for r in layer.GetPrimAtPath("/World/Local").referenceList.prependedItems]
        assert local == ["./crate.usda"]
    again = pc_path_fix.pc_path_fix("C:/Users/old/Omniverse", "D:/Work/Omniverse", workspace=str(root))
    assert again["files_to_change"] == 0 and "nothing to fix" in again["plain"]
    assert not pc_path_fix.pc_path_fix("relative/path")["ok"]
    assert features.FEATURES["pc_path_fix"].mutates and features.FEATURES["pc_path_fix"].location == "local"
