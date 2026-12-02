"""kit_ui: the app's own clicks, opening a scene, extensions (with fakes for Kit), and the pure-pxr visibility check."""

from __future__ import annotations

try:
    from pxr import Gf, Sdf, Usd, UsdGeom
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import os
import tempfile
import types

from omniverse_scene_mcp import features, kit_ui


# ------------------------------------------------------------------------------------------------ visibility


def _view_stage():
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    camera = UsdGeom.Camera.Define(stage, "/World/Cam")
    camera.AddTranslateOp().Set(Gf.Vec3d(0, 0, 500))  # looks down -Z by default
    UsdGeom.Cube.Define(stage, "/World/InFront").CreateSizeAttr(50)
    behind = UsdGeom.Cube.Define(stage, "/World/Behind")
    behind.AddTranslateOp().Set(Gf.Vec3d(0, 0, 900))
    aside = UsdGeom.Cube.Define(stage, "/World/FarAside")
    aside.AddTranslateOp().Set(Gf.Vec3d(5000, 0, 0))
    hidden = UsdGeom.Cube.Define(stage, "/World/Hidden")
    hidden.CreateVisibilityAttr("invisible")
    group = UsdGeom.Xform.Define(stage, "/World/Group")
    UsdGeom.Sphere.Define(stage, "/World/Group/Ball").CreateRadiusAttr(10)
    group.AddTranslateOp().Set(Gf.Vec3d(30, 0, 0))
    return stage


def test_visible_prims_sees_only_what_is_in_front():
    result = kit_ui.viewport_visible_prims(_view_stage(), "/World/Cam")
    paths = {row["path"] for row in result["visible"]}
    assert result["ok"] and paths == {"/World/InFront", "/World/Group/Ball"}
    in_front = next(row for row in result["visible"] if row["path"] == "/World/InFront")
    assert in_front["distance_m"] == 5.0  # 500 cm at 0.01 m per unit
    assert result["visible"][0]["path"] == "/World/InFront"  # bigger on screen first
    assert result["camera_position_m"] == [0.0, 0.0, 5.0]


def test_lights_and_helpers_are_listed_apart():
    from pxr import UsdLux

    stage = _view_stage()
    big = UsdLux.RectLight.Define(stage, "/World/BigLight")
    big.CreateWidthAttr(3000)
    big.CreateHeightAttr(3000)
    UsdLux.DomeLight.Define(stage, "/World/Sky")
    UsdGeom.Cube.Define(stage, "/NavMesh/Area").CreateSizeAttr(4000)  # like Isaac's NavMesh volumes
    result = kit_ui.viewport_visible_prims(stage, "/World/Cam")
    assert {row["path"] for row in result["visible"]} == {"/World/InFront", "/World/Group/Ball"}
    assert {row["path"] for row in result["lights_in_view"]} == {"/World/BigLight", "/World/Sky"}
    assert result["helpers_in_view"] == 1 and result["helper_examples"] == ["/NavMesh/Area"]


def test_visible_prims_wrong_camera_and_feature_registration():
    assert not kit_ui.viewport_visible_prims(_view_stage(), "/World/InFront")["ok"]
    result = features.invoke("viewport_visible_prims", {"camera_path": "/World/Cam"}, stage=_view_stage())
    assert result["ok"] and result["visible_count"] == 2
    assert features.FEATURES["ui_click"].mutates and features.FEATURES["ui_click"].location == "kit"
    assert not features.FEATURES["ui_targets"].mutates


# ------------------------------------------------------------------------------------------------ clicks


class _FakeWorkspace:
    shown: list = []

    @staticmethod
    def show_window(title, visible):
        _FakeWorkspace.shown.append((title, visible))

    @staticmethod
    def get_window(title):
        return None


def _fake_ui(monkeypatch_rows):
    ui = types.SimpleNamespace(Workspace=_FakeWorkspace)
    kit_ui._kit = lambda name: ui if name == "omni.ui" else None  # type: ignore[assignment]
    kit_ui._collect = lambda _ui, _kind: monkeypatch_rows  # type: ignore[assignment]
    kit_ui._later = lambda fn, label: fn()  # type: ignore[assignment]


def _restore(saved):
    kit_ui._kit, kit_ui._collect, kit_ui._later = saved


def _rows():
    return [
        {"kind": "menu", "label": "Window > Browsers > Materials", "enabled": True,
         "action": ["omni.kit.window.material", "toggle"], "_item": None},
        {"kind": "action", "label": "Toggle Materials", "action": ["omni.kit.window.material", "toggle"]},
        {"kind": "window", "label": "Stage", "visible": True},
        {"kind": "window", "label": "Stage Lights", "visible": False},
        {"kind": "menu", "label": "File > Save", "enabled": True, "action": ["omni.kit.window.file", "save"],
         "_item": None},
        {"kind": "menu", "label": "File > Exit", "enabled": True, "action": ["omni.kit.app", "quit"], "_item": None},
        {"kind": "menu", "label": "Edit > Paste", "enabled": False, "action": ["omni.kit.edit", "paste"], "_item": None},
    ]


def test_ui_click_preview_press_and_guards():
    saved = (kit_ui._kit, kit_ui._collect, kit_ui._later)
    try:
        _fake_ui(_rows())
        preview = kit_ui.ui_click("window > browsers > materials")
        assert preview["dry_run"] and preview["target"]["label"] == "Window > Browsers > Materials"
        # Exact window title beats a longer one that only contains it.
        _FakeWorkspace.shown.clear()
        pressed = kit_ui.ui_click("Stage", dry_run=False)
        assert pressed["written"] and _FakeWorkspace.shown == [("Stage", True)]
        assert kit_ui.ui_click("File > Save", dry_run=False)["refused"]
        assert kit_ui.ui_click("File > Save", allow_risky=True)["dry_run"]
        assert kit_ui.ui_click("File > Exit", allow_risky=True, dry_run=False)["refused"]
        assert "greyed out" in kit_ui.ui_click("Edit > Paste")["error"]
        assert kit_ui.ui_click("nothing like this")["ok"] is False
    finally:
        _restore(saved)


def test_ui_click_ambiguous_lists_candidates():
    saved = (kit_ui._kit, kit_ui._collect, kit_ui._later)
    try:
        rows = _rows() + [{"kind": "button", "label": "Property > Materials", "enabled": True, "_widget": None}]
        _fake_ui(rows)
        result = kit_ui.ui_click("aterial")
        assert result["ambiguous"] and len(result["candidates"]) >= 2
    finally:
        _restore(saved)


def test_risk_and_score():
    assert kit_ui._risk("File > Save As...") == "save"
    assert kit_ui._risk("Window > Browsers > Materials") is None
    assert kit_ui._risk("File > Exit") == "never"
    assert kit_ui._risk("omni.kit.window.file", "new_stage") == "new"
    assert kit_ui._score("bodyboxcover", "Body Box Cover") == 3
    assert kit_ui._score("Materials", "Window > Browsers > Materials") == 2


def test_kit_functions_without_kit_say_so():
    for call in (kit_ui.ui_targets, kit_ui.viewport_view_info, kit_ui.scene_open_status, kit_ui.extension_find):
        assert "Kit not available" in call()["message"]
    assert "Kit not available" in kit_ui.ui_click("Stage")["message"]


# ------------------------------------------------------------------------------------------------ extensions


class _Manager:
    def __init__(self):
        self.enabled = {"omni.kit.waypoint.core": False, "omni.kit.browser.asset": True, "my.viewer": True}

    def get_extensions(self):
        return [{"name": name, "id": f"{name}-1.0.0", "version": "1.0.0", "enabled": on, "title": name}
                for name, on in self.enabled.items()]

    def get_extension_dict(self, ext_id):
        deps = {"omni.kit.browser.asset": {}} if ext_id.startswith("my.viewer") else {}
        return {"dependencies": deps}

    def set_extension_enabled_immediate(self, ext_id, enabled):
        self.enabled[ext_id.rsplit("-", 1)[0]] = enabled

    def is_extension_enabled(self, name):
        return self.enabled[name]


def test_extension_toggle():
    saved = kit_ui._manager
    manager = _Manager()
    kit_ui._manager = lambda: manager  # type: ignore[assignment]
    try:
        assert kit_ui.extension_toggle("omni.kit.waypoint.core")["dry_run"]
        done = kit_ui.extension_toggle("omni.kit.waypoint.core", dry_run=False)
        assert done["ok"] and manager.enabled["omni.kit.waypoint.core"]
        refused = kit_ui.extension_toggle("omni.kit.browser.asset", enabled=False, dry_run=False)
        assert refused["refused"] and refused["needed_by"] == ["my.viewer"]
        missing = kit_ui.extension_toggle("waypoint", dry_run=False)
        assert not missing["ok"] and "omni.kit.waypoint.core" in missing["did_you_mean"]
        assert kit_ui.extension_find("browser")["extensions"][0]["name"] == "omni.kit.browser.asset"
    finally:
        kit_ui._manager = saved  # type: ignore[assignment]


# ------------------------------------------------------------------------------------------------ open a scene


def test_scene_open_refuses_unsaved_then_opens():
    folder = tempfile.mkdtemp()
    current, other = os.path.join(folder, "a.usda"), os.path.join(folder, "b.usda")
    Sdf.Layer.CreateNew(current).Save()
    Sdf.Layer.CreateNew(other).Save()
    stage = Usd.Stage.Open(current)
    UsdGeom.Cube.Define(stage, "/Edited")  # a real unsaved change
    opened = []

    class _Context:
        def get_stage(self):
            return stage

        def get_stage_url(self):
            return current

        def open_stage(self, path, finished):
            opened.append(path)
            finished(True, "")

    fake_usd = types.SimpleNamespace(get_context=lambda: _Context())
    saved = kit_ui._kit
    kit_ui._kit = lambda name: fake_usd if name == "omni.usd" else None  # type: ignore[assignment]
    try:
        refused = kit_ui.scene_open(other, dry_run=False)
        assert refused["refused"] and refused["plan"]["unsaved_files"] == ["a.usda"] and not opened
        assert kit_ui.scene_open(other, discard_unsaved=True)["dry_run"] and not opened

        class _Stack:
            cleared = False

            def clear(self):
                _Stack.cleared = True

        done = kit_ui.scene_open(other, discard_unsaved=True, dry_run=False, undo_stack=_Stack())
        assert done["written"] and opened == [os.path.normpath(other)] and _Stack.cleared
        assert kit_ui.scene_open_status()["last_open"]["status"] == "opened"
        assert not kit_ui.scene_open(os.path.join(folder, "missing.usda"))["ok"]
        assert not kit_ui.scene_open("relative.usda")["ok"]
    finally:
        kit_ui._kit = saved  # type: ignore[assignment]
