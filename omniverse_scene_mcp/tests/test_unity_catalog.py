"""unity_configurator_read: Unity ScriptableObject catalog -> menus + configurator_build arguments."""
from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import features, unity_catalog

HEAD = "%YAML 1.1\n--- !u!114 &11400000\nMonoBehaviour:\n  m_Name: {name}\n"


def _project() -> Path:
    root = Path(tempfile.mkdtemp())
    config = root / "Assets" / "_Game" / "Config"
    (config / "Paints").mkdir(parents=True)
    (config / "Rims").mkdir()
    assets = {
        "a" * 32: ("Paints/Paint_Red.asset", HEAD.format(name="Paint_Red") +
                   "  displayName: Toronto Red\n  price: 1100\n  kind: 1\n  pigment: {r: 0.33, g: 0.013, b: 0, a: 1}\n"
                   "  flakeAmount: 0.35\n  clearCoatSmoothness: 0.95\n"),
        "b" * 32: ("Paints/Paint_Yellow.asset", HEAD.format(name="Paint_Yellow") +
                   "  displayName: S\u00e3o Paulo Yellow\n  price: 0\n  kind: 0\n  pigment: {r: 0.95, g: 0.72, b: 0, a: 1}\n"
                   "  flakeAmount: 0\n"),
        "c" * 32: ("Rims/Rim_Silver.asset", HEAD.format(name="Rim_Silver") +
                   "  displayName: Silver\n  price: 0\n  swatch: {r: 0.7, g: 0.7, b: 0.7, a: 1}\n  tweaks:\n"
                   "  - material: M_Rim\n    property: _BaseColor\n    isColour: 1\n"
                   "    colour: {r: 0.6, g: 0.61, b: 0.63, a: 1}\n    value: 0\n"
                   "  - material: M_Rim\n    property: _Metallic\n    isColour: 0\n"
                   "    colour: {r: 0, g: 0, b: 0, a: 0}\n    value: 0.7\n"),
    }
    for guid, (rel, text) in assets.items():
        (config / rel).write_text(text, encoding="utf-8")
        (config / (rel + ".meta")).write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
    (config / "Catalog_M4.asset").write_text(
        HEAD.format(name="Catalog_M4") + '  modelName: "BMW M4 Coup\xE9"\n  basePrice: 93500\n  paints:\n'
        f"  - {{fileID: 11400000, guid: {'a' * 32}, type: 2}}\n  - {{fileID: 11400000, guid: {'b' * 32}, type: 2}}\n"
        f"  rims:\n  - {{fileID: 11400000, guid: {'c' * 32}, type: 2}}\n  defaultPaint: 1\n  defaultRim: 0\n",
        encoding="utf-8")
    return root


def test_reads_menus_colours_and_defaults():
    assert "options" not in unity_catalog.unity_configurator_read(project=str(_project()))
    result = unity_catalog.unity_configurator_read(project=str(_project()), brief=False)
    assert result["ok"] and result["model"] == "BMW M4 Coup\u00e9" and result["base_price"] == 93500, result
    assert result["menus"] == {"paints": ["Toronto Red", "S\u00e3o Paulo Yellow"], "rims": ["Silver"]}
    assert result["defaults"] == {"paints": "S\u00e3o Paulo Yellow", "rims": "Silver"}
    red = result["options"]["paints"][0]
    assert red["finish"] == "metallic" and red["metallic"] > 0 and red["color"][0] < red["color_srgb"][0]  # linear
    rim = result["options"]["rims"][0]
    assert rim["color_srgb"] == [0.6, 0.61, 0.63] and rim["metallic"] == 0.7 and rim["material"] == "M_Rim"
    args = result["configurator_args"]
    assert [p["name"] for p in args["paints"]] == ["Toronto_Red", "Sao_Paulo_Yellow"]
    assert args["select"] == {"paint": "Sao_Paulo_Yellow"}
    assert features.FEATURES["unity_configurator_read"].location == "local"


def test_arguments_feed_configurator_build():
    try:
        from pxr import Usd, UsdGeom
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")
    from omniverse_scene_mcp import configurator

    args = unity_catalog.unity_configurator_read(project=str(_project()))["configurator_args"]
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/World/M4")
    UsdGeom.Cube.Define(stage, "/World/M4/Body")
    preview = configurator.configurator_build(stage, "/World/M4", paint_targets=["/World/M4/Body"], **args)
    assert preview["ok"], preview


def test_no_project():
    assert not unity_catalog.unity_configurator_read(project=tempfile.mkdtemp())["ok"]


def test_rim_menu_beside_the_paint_menu():
    try:
        from pxr import Usd, UsdGeom, UsdShade
    except ImportError:
        import unittest

        raise unittest.SkipTest("pxr not available")
    from omniverse_scene_mcp import configurator

    result = unity_catalog.unity_configurator_read(project=str(_project()), brief=False)
    rims = result["more_menus"]["rims"]
    assert rims["menu"] == "rim_color" and rims["unity_material"] == "M_Rim" and rims["select"] == {"rim_color": "Silver"}
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/World/M4")
    UsdGeom.Cube.Define(stage, "/World/M4/Body")
    UsdGeom.Cylinder.Define(stage, "/World/M4/Rims")
    paint = configurator.configurator_build(stage, "/World/M4", paint_targets=["/World/M4/Body"],
                                            dry_run=False, **result["configurator_args"])
    rim = configurator.configurator_build(stage, "/World/M4", paint_targets=["/World/M4/Rims"], dry_run=False,
                                          **{k: v for k, v in rims.items() if k != "unity_material"})
    assert paint["ok"] and rim["ok"], (paint, rim)
    car = stage.GetPrimAtPath("/World/M4")
    assert sorted(car.GetVariantSets().GetNames()) == ["paint", "rim_color"]
    assert car.GetVariantSet("rim_color").GetVariantSelection() == "Silver"
    bound = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath("/World/M4/Rims")).ComputeBoundMaterial()[0]
    assert bound.GetPath().name == "Rim_color_Silver", bound.GetPath()
    again = configurator.configurator_build(stage, "/World/M4", paint_targets=["/World/M4/Rims"],
                                            **{k: v for k, v in rims.items() if k != "unity_material"})
    assert not again["ok"] and "already has" in again["error"]
