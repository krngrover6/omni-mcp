"""offline_pack: the preview never touches the network; apply downloads (faked here) keep the URL's folders, follow an
MDL's textures, rewrite only text layers by default (.bak first), and ignore leftover 'delete' arcs."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, offline_pack

S3 = "https://omniverse-content-production.s3.us-west-2.amazonaws.com/Materials/Carpaint"
MDL_URL = f"{S3}/Carpaint_02.mdl"
OLD_PALLET = "https://example-content.s3.amazonaws.com/Assets/Pallet_C1.usd"


def _require_pxr() -> None:
    try:
        import pxr  # noqa: F401
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")


def _project(folder: Path) -> Path:
    from pxr import Sdf, Usd, UsdShade

    (folder / "Props").mkdir()
    pallet = Usd.Stage.CreateNew(str(folder / "Props" / "Pallet_C1.usda"))
    pallet.SetDefaultPrim(pallet.DefinePrim("/Pallet", "Xform"))
    pallet.Save()
    mat = Usd.Stage.CreateNew(str(folder / "mat.usda"))
    shader = UsdShade.Shader.Define(mat, "/World/Looks/Carpaint/Shader")
    shader.SetSourceAsset(Sdf.AssetPath(MDL_URL), "mdl")
    prim = mat.DefinePrim("/World/Pallet", "Xform")
    prim.GetPayloads().AddPayload("./Props/Pallet_C1.usda")
    spec = mat.GetRootLayer().GetPrimAtPath("/World/Pallet")
    spec.payloadList.deletedItems.append(Sdf.Payload(OLD_PALLET))  # what Composer leaves after a repoint
    mat.Save()
    binary = Usd.Stage.CreateNew(str(folder / "lib.usd"))  # .usd = binary crate by default
    UsdShade.Shader.Define(binary, "/World/Looks/Glass/Shader").SetSourceAsset(
        Sdf.AssetPath(f"{S3}/Glass.mdl"), "mdl")
    binary.Save()
    scene = Usd.Stage.CreateNew(str(folder / "scene.usda"))
    scene.GetRootLayer().subLayerPaths.append("./mat.usda")
    scene.GetRootLayer().subLayerPaths.append("./lib.usd")
    scene.Save()
    return folder / "scene.usda"


def _fake_fetch(calls: list[str]):
    def fetch(url: str, dest: Path, max_bytes: int) -> int:
        calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if url.endswith(".mdl"):
            dest.write_text('mdl 1.6;\nexport material M() = material(surface: material_surface(\n'
                            '  texture_2d("./Carpaint_02_Normal.png") ));\n// "/nvidia/core.png" is the app\'s\n'
                            'anno::thumbnail("./.thumbs/Carpaint_02.png")\n',
                            encoding="utf-8")
        else:
            dest.write_bytes(b"png")
        return dest.stat().st_size

    return fetch


def test_preview_is_offline_and_skips_leftovers():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            scene = _project(Path(tmp))
            calls: list[str] = []
            original = offline_pack._fetch
            offline_pack._fetch = _fake_fetch(calls)
            try:
                result = offline_pack.offline_pack(str(scene))
            finally:
                offline_pack._fetch = original
            assert result["ok"] and result["dry_run"] and not result["offline_ready"], result
            assert calls == []  # preview never downloads
            urls = {row["url"] for row in result["remote"]}
            assert urls == {MDL_URL, f"{S3}/Glass.mdl"}, urls
            assert OLD_PALLET in result["leftover_deleted_arcs"]
            assert result["layers_to_rewrite"] == ["mat.usda"]
            assert result["binary_layers_left_alone"] == ["lib.usd"]
            row = next(r for r in result["remote"] if r["url"] == MDL_URL)
            assert row["to"] == "offline_assets/nv/Materials/Carpaint/Carpaint_02.mdl", row["to"]
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)


def test_apply_downloads_dependencies_and_rewrites_text_layer_only():
    _require_pxr()
    from pxr import Sdf, Usd, UsdShade

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            scene = _project(Path(tmp))
            lib_before = (Path(tmp) / "lib.usd").read_bytes()
            calls: list[str] = []
            original = offline_pack._fetch
            offline_pack._fetch = _fake_fetch(calls)
            try:
                result = offline_pack.offline_pack(str(scene), dry_run=False)
                again = offline_pack.offline_pack(str(scene), dry_run=False)
            finally:
                offline_pack._fetch = original
            assert result["ok"] and not result["failed"], result
            assert f"{S3}/Carpaint_02_Normal.png" in calls  # the MDL's own texture followed
            assert not any("nvidia/core" in c for c in calls)  # app search-path files are not fetched
            assert not any(".thumbs" in c for c in calls)  # browser thumbnails are not needed
            assert OLD_PALLET not in calls
            assert result["rewritten"] == [{"layer": "mat.usda", "paths_changed": 1}], result["rewritten"]
            assert (Path(tmp) / "mat.usda.bak").is_file()
            assert (Path(tmp) / "lib.usd").read_bytes() == lib_before  # binary left alone
            assert not result["offline_ready"]  # lib.usd still loads Glass.mdl online
            # the rewritten layer points at the local copy, relative, and the leftover delete item is untouched
            stage = Usd.Stage.Open(str(Path(tmp) / "mat.usda"))
            shader = UsdShade.Shader(stage.GetPrimAtPath("/World/Looks/Carpaint/Shader"))
            source = shader.GetSourceAsset("mdl").path
            assert source.startswith("./offline_assets/") and source.endswith("Carpaint_02.mdl"), source
            spec = Sdf.Layer.FindOrOpen(str(Path(tmp) / "mat.usda")).GetPrimAtPath("/World/Pallet")
            assert [p.assetPath for p in spec.payloadList.deletedItems] == [OLD_PALLET]
            # second run: nothing new to download for mat.usda (already local), still no failures
            assert again["ok"] and not again["failed"]
            assert result["backups"] == ["mat.usda.bak"], result["backups"]
            assert again["backups"] == [] or again["backups"][0].endswith(".bak") and again["backups"][0] != "mat.usda.bak"
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)


def test_unsafe_urls_bad_input_and_registration():
    _require_pxr()
    assert offline_pack.local_copy_path("https://h.com/a/../b.mdl", Path("x")) is None
    assert offline_pack.local_copy_path("https://h.com/", Path("x")) is None
    assert offline_pack.local_copy_path("https://h.com/a/b.mdl", Path("x")) == Path("x", "h.com", "a", "b.mdl")
    assert not offline_pack.offline_pack("C:/nowhere/none.usda")["ok"]
    assert features.FEATURES["offline_pack"].location == "local"


def test_repair_fetches_what_an_earlier_run_missed_and_reuses_old_folder_names():
    _require_pxr()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OMNIVERSE_ROOT"] = tmp
        try:
            scene = _project(Path(tmp))
            original = offline_pack._fetch
            calls: list[str] = []
            offline_pack._fetch = _fake_fetch(calls)
            try:
                offline_pack.offline_pack(str(scene), dry_run=False)
                texture = Path(tmp, "offline_assets", "nv", "Materials", "Carpaint", "Carpaint_02_Normal.png")
                assert texture.is_file()
                texture.unlink()  # as if the download of the texture had failed
                preview = offline_pack.offline_pack(str(scene))
                assert preview["pack_incomplete"] == [f"{S3}/Carpaint_02_Normal.png"], preview
                calls.clear()
                fixed = offline_pack.offline_pack(str(scene), dry_run=False)
                assert calls == [f"{S3}/Carpaint_02_Normal.png"] and texture.is_file(), (calls, fixed)
                assert "pack_incomplete" not in offline_pack.offline_pack(str(scene))
            finally:
                offline_pack._fetch = original
        finally:
            os.environ.pop("OMNIVERSE_ROOT", None)
    with tempfile.TemporaryDirectory() as tmp:
        pack = Path(tmp)
        old = pack / "omniverse-content-production.s3.us-west-2.amazonaws.com" / "M" / "a.mdl"
        old.parent.mkdir(parents=True)
        old.write_text("mdl 1.6;", encoding="utf-8")
        url = "https://omniverse-content-production.s3.us-west-2.amazonaws.com/M/a.mdl"
        assert offline_pack.local_copy_path(url, pack) == old  # a copy made before the short name is reused
        assert offline_pack.local_copy_path(url.replace("a.mdl", "b.mdl"), pack) == pack / "nv" / "M" / "b.mdl"
        dep = offline_pack._dep_dest(url, old, url.replace("a.mdl", "tex/t.png"), pack)
        assert dep == old.parent / "tex" / "t.png"  # dependencies stay in the parent's own folder tree
