"""sdg_coach: the SDG map, where-am-i on built scenes, the Actor SDG YAML check, NVIDIA's dataset checklist."""

from __future__ import annotations

try:
    from pxr import Gf, Usd, UsdGeom, UsdLux, UsdSemantics
except ImportError:  # pragma: no cover
    import unittest

    raise unittest.SkipTest("USD Python bindings (pxr) are not installed")

import json
import struct
import tempfile
import zlib
from pathlib import Path

from omniverse_scene_mcp import features, sdg_coach


# ------------------------------------------------------------------------------------------------ map


def test_map_route_step_and_topics():
    route = sdg_coach.sdg_map()
    assert route["ok"] and len(route["route"]) == 9 and route["route"][2]["title"] == "Labels (semantics)"
    step = sdg_coach.sdg_map(track="actor", step=5)
    assert step["title"] == "Sensors (cameras)" and step["say_back"] and "step=6" in step["next"]
    assert sdg_coach.sdg_map(track="actor", step=99)["ok"] is False
    assert "bounding_box_2d_tight" in sdg_coach.sdg_map(topic="annotators")["explained"]
    assert any("black" in row["trap"] for row in sdg_coach.sdg_map(topic="traps")["traps"])
    assert features.FEATURES["sdg_where_am_i"].location == "stage"
    assert features.FEATURES["sdg_actor_config_check"].mutates


# ------------------------------------------------------------------------------------------------ where am I


def _scene(light=True, camera=True, label=True, old=False):
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    if light:
        UsdLux.DomeLight.Define(stage, "/World/Dome")
    if camera:
        UsdGeom.Camera.Define(stage, "/World/Cam")
    UsdGeom.Camera.Define(stage, "/OmniverseKit_Persp")  # the viewport's camera never counts
    box = UsdGeom.Xform.Define(stage, "/World/Box").GetPrim()
    UsdGeom.Cube.Define(stage, "/World/Box/Mesh")
    UsdGeom.Cube.Define(stage, "/World/Floor")
    if label:
        UsdSemantics.LabelsAPI.Apply(box, "class").CreateLabelsAttr(["box"])
    if old:
        stage.GetPrimAtPath("/World/Floor").AddAppliedSchema("SemanticsAPI:Semantics_a1")
    return stage


def test_where_am_i_points_at_the_first_missing_step():
    dark = sdg_coach.sdg_where_am_i(_scene(light=False, label=False))
    assert "step 2 (lights)" in dark["verdict"]
    no_labels = sdg_coach.sdg_where_am_i(_scene(label=False))
    assert "step 3 (labels)" in no_labels["verdict"]
    ready = sdg_coach.sdg_where_am_i(_scene())
    assert ready["track_guess"] == "replicator" and "ready to capture" in ready["verdict"]
    parts = {row["part"]: row for row in ready["checks"]}
    assert parts["cameras"]["found"].startswith("1 own camera") and "box" in parts["labels"]["found"]
    assert parts["unlabelled geometry"]["found"].startswith("1 of 2")  # Box/Mesh inherits the tag, Floor has none
    old = sdg_coach.sdg_where_am_i(_scene(old=True))
    row = next(row for row in old["checks"] if row["part"] == "old-style labels")
    assert row["status"] == "warning" and "ready to capture" in old["verdict"]  # a warning never blocks


def test_where_am_i_actor_scene_needs_navmesh():
    stage = _scene()
    stage.DefinePrim("/World/Characters/Worker", "SkelRoot")
    result = features.invoke("sdg_where_am_i", {}, stage=stage)
    parts = {row["part"]: row for row in result["checks"]}
    assert result["track_guess"] == "actor" and parts["NavMesh"]["status"] == "missing"
    assert "step 3 (NavMesh)" in result["verdict"] and parts["cameras"]["step"] == 5  # Actor route numbers


# ------------------------------------------------------------------------------------------------ Actor SDG YAML


_WANDER = """isaacsim.replicator.agent:
  version: 1.7.0
  seed: 7
  environment:
    base_stage_asset_path: {stage}
  character:
    groups:
      workers:
        num: 3
        asset_path: {folder}
        routines:
        - wander:
            weight: 1.0
            repeat: 1
            walk:
              speed_range: [0.8, 1.5]
              distance_range: [3.0, 8.0]
              navigation_areas: []
            idle:
            - animation: idle
              weight: 1.0
              time_range: [2.0, 4.0]
"""


def test_actor_config_check_finds_gaps_and_writes_a_valid_completed_copy():
    if isinstance(sdg_coach._isaac_libs(), str):
        return  # no Isaac install next to this workspace (CI): nothing to check against
    folder = Path(tempfile.mkdtemp())
    stage = folder / "warehouse.usda"
    stage.write_text("#usda 1.0\n", encoding="utf-8")
    config = folder / "wander.yaml"
    config.write_text(_WANDER.format(stage=stage.as_posix(), folder=folder.as_posix() + "/"), encoding="utf-8")
    result = sdg_coach.sdg_actor_config_check(str(config))
    assert result["valid"] and result["summary"]["people"] == 3
    assert any("No cameras" in f for f in result["findings"]) and any("No writer" in f for f in result["findings"])
    assert result["you_are_at"].startswith("Actor SDG step 5") and result["completed_config_valid"]
    assert "IRABasicWriter" in result["completed_config"]
    preview = sdg_coach.sdg_actor_config_check(str(config), write_completed=True)
    assert preview["would_write"].endswith("wander.completed.yaml") and not Path(preview["would_write"]).exists()
    done = sdg_coach.sdg_actor_config_check(str(config), write_completed=True, dry_run=False)
    written = Path(done["written"])
    again = sdg_coach.sdg_actor_config_check(str(written))
    assert again["valid"] and not any("No writer" in f for f in again["findings"]) and again["summary"]["cameras"] == 2
    assert config.read_text(encoding="utf-8").count("sensor") == 0  # the original is untouched
    second = sdg_coach.sdg_actor_config_check(str(config), write_completed=True, dry_run=False)
    assert second["written"].endswith("wander.completed2.yaml")  # never overwrites


def test_actor_config_schema_errors_point_at_the_real_cause():
    if isinstance(sdg_coach._isaac_libs(), str):
        return
    folder = Path(tempfile.mkdtemp())
    config = folder / "bad.yaml"
    text = _WANDER.format(stage="C:/missing/warehouse.usd", folder=folder.as_posix() + "/").replace("num: 3", "num: -2")
    config.write_text(text + "  simulation_duration: long\n", encoding="utf-8")
    result = sdg_coach.sdg_actor_config_check(str(config))
    where = {row["where"]: row["problem"] for row in result["schema_errors"]}
    assert not result["valid"]
    assert "minimum" in where["isaacsim.replicator.agent/character/groups/workers/num"]
    assert "number" in where["isaacsim.replicator.agent/simulation_duration"]
    assert any("not found on disk" in f for f in result["findings"])
    broken = folder / "broken.yaml"
    broken.write_text("isaacsim.replicator.agent:\n  version: 1.7.0\n environment: x\n", encoding="utf-8")
    assert "could not be read" in sdg_coach.sdg_actor_config_check(str(broken))["error"]


# ------------------------------------------------------------------------------------------------ dataset quality


def _png(path: Path, shade: int, width: int = 8, height: int = 8) -> None:
    rows = b"".join(b"\x00" + bytes([shade, shade, shade, 255]) * width for _ in range(height))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _npy(path: Path, descr, shape, payload: bytes) -> None:
    header = repr({"descr": descr, "fortran_order": False, "shape": shape}).encode("latin1")
    header += b" " * ((64 - (10 + len(header) + 1) % 64) % 64) + b"\n"
    path.write_bytes(b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header + payload)


_BOX = [("semanticId", "<u4"), ("x_min", "<i4"), ("y_min", "<i4"), ("x_max", "<i4"), ("y_max", "<i4"),
        ("occlusionRatio", "<f4")]


def test_dataset_quality_catches_black_identical_empty_and_nan():
    folder = Path(tempfile.mkdtemp())
    _png(folder / "rgb_0000.png", 5)
    _png(folder / "rgb_0001.png", 5)  # identical to frame 0 and black
    _png(folder / "rgb_0002.png", 160)
    _npy(folder / "bounding_box_2d_tight_0000.npy", _BOX, (1,), struct.pack("<Iiiiif", 0, 10, 10, 10, 20, 0.0))
    _npy(folder / "bounding_box_2d_tight_0001.npy", _BOX, (0,), b"")
    _npy(folder / "bounding_box_2d_tight_0002.npy", _BOX, (1,), struct.pack("<Iiiiif", 0, 1, 1, 9, 9, 0.0))
    (folder / "bounding_box_2d_tight_labels_0000.json").write_text(json.dumps({"0": {"class": "box"}}))
    _npy(folder / "distance_to_image_plane_0000.npy", "<f4", (2, 2), struct.pack("<4f", 1.0, float("nan"), 2.0, 3.0))
    result = features.invoke("sdg_dataset_quality", {"directory": str(folder)})
    text = " ".join(result["findings"])
    assert "black" in text and "byte-identical" in text and "no boxes" in text and "zero area" in text
    assert "NaN" in text and result["bad_depth"][0]["nan"] == 1 and result["classes_seen"] == {"box": 1}
    assert result["files_per_type"]["rgb.png"] == 3


def test_dataset_quality_clean_folder_passes():
    folder = Path(tempfile.mkdtemp())
    for i, shade in enumerate((120, 140, 160)):
        _png(folder / f"rgb_{i:04d}.png", shade)
    result = sdg_coach.sdg_dataset_quality(str(folder))
    assert result["findings"] == [] and result["verdict"].startswith("Passes")
    assert sdg_coach.sdg_dataset_quality("relative/folder")["ok"] is False


# ------------------------------------------------------------------------------------------------ expert layer


def _flawed_dataset(folder: Path, frames: int = 30) -> None:
    """Many tiny 'car' boxes always in the top-left ninth, one 'bike' only: imbalance + tiny + position bias."""
    for i in range(frames):
        _png(folder / f"rgb_{i:04d}.png", 40 + (i * 37) % 180, width=96, height=72)
        rows = [struct.pack("<Iiiiif", 0, 2 + j, 2, 6 + j, 6, 0.0) for j in range(10)]
        if i == 0:
            rows.append(struct.pack("<Iiiiif", 1, 40, 30, 80, 60, 0.1))
        _npy(folder / f"bounding_box_2d_tight_{i:04d}.npy", _BOX, (len(rows),), b"".join(rows))
        (folder / f"bounding_box_2d_tight_labels_{i:04d}.json").write_text(
            json.dumps({"0": {"class": "car"}, "1": {"class": "bike"}}))


def test_expert_dataset_findings_balance_size_position():
    folder = Path(tempfile.mkdtemp())
    _flawed_dataset(folder)
    result = sdg_coach.sdg_dataset_quality(str(folder))
    whats = " | ".join(f["what"] for f in result["expert_findings"])
    assert "Class imbalance" in whats and "under 16 px" in whats and "Position bias" in whats
    assert result["expert_findings"][0]["severity"] == "high"  # sorted: high first
    assert result["verdict"].startswith("Passes NVIDIA's checklist, but fix this first")
    assert result["per_class"]["car"]["instances"] == 300 and result["per_class"]["bike"]["instances"] == 1
    assert result["box_centres_3x3"][0][0] == 300
    assert all({"why", "fix"} <= set(f) for f in result["expert_findings"])


def test_expert_near_duplicates_but_real_change_is_not_one():
    same = Path(tempfile.mkdtemp())
    for i in range(4):
        _png(same / f"rgb_{i:04d}.png", 100, width=64, height=48)
    result = sdg_coach.sdg_dataset_quality(str(same))
    assert any("look almost the same" in f["what"] for f in result["expert_findings"])
    # One small bright square on a uniform floor (like NVIDIA's 'assets drop' golden frames) is a real change.
    from omniverse_scene_mcp import sdg_expert

    floor = bytes([200, 150, 150, 255]) * (64 * 48)
    moved = bytearray(floor)
    for y in range(20, 26):
        for x in range(30, 36):
            moved[(y * 64 + x) * 4:(y * 64 + x) * 4 + 3] = bytes([20, 40, 200])
    a = sdg_expert.thumbnail(64, 48, 4, floor)
    b = sdg_expert.thumbnail(64, 48, 4, bytes(moved))
    assert sdg_expert.frames_differ_by(a, b) > sdg_expert.NEAR_DUPLICATE_MAX_DIFF


def test_design_plan_and_camera_band():
    from omniverse_scene_mcp import sdg_expert

    assert sdg_expert.sdg_design("teleport")["ok"] is False
    plan = features.invoke("sdg_design", {"goal": "detection_2d", "object_size_m": 1.2, "resolution": [1280, 720]})
    band = plan["camera_distance_m"]  # 50 mm / 20.955 mm USD camera fallbacks
    assert abs(band["nearest"] - 4.77) < 0.02 and abs(band["farthest"] - 114.53) < 0.05
    assert plan["rt_subframes"]["value"] == "4-8" and plan["track"] == "replicator"
    people = sdg_expert.sdg_design("people", renderer="PathTracing", resolution=[512, 512])
    assert people["track"] == "actor" and people["rt_subframes"]["value"] == "16-32"
    assert any("DLSS" in line for line in people["render_advice"])


def test_where_am_i_camera_coverage():
    stage = _scene()
    UsdGeom.Xformable(stage.GetPrimAtPath("/World/Cam")).AddTranslateOp().Set(Gf.Vec3d(0, 0, 10))
    hidden = UsdGeom.Cube.Define(stage, "/World/Behind")
    hidden.AddTranslateOp().Set(Gf.Vec3d(0, 0, 40))
    UsdSemantics.LabelsAPI.Apply(hidden.GetPrim(), "class").CreateLabelsAttr(["ghost"])
    result = sdg_coach.sdg_where_am_i(stage)
    classes = result["camera_coverage"]["classes"]
    assert classes["box"]["seen_by_cameras"] == ["/World/Cam"] and classes["box"]["approx_px_wide"] > 100
    assert classes["ghost"]["seen_by_cameras"] == []
    assert result["verdict"].startswith("Almost ready, but: No camera sees any 'ghost'")
    stage.DefinePrim("/World/Characters/Worker", "SkelRoot")
    stage.DefinePrim("/World/NavMesh", "Xform")
    actor = sdg_coach.sdg_where_am_i(stage)
    assert actor["track_guess"] == "actor" and all(f["severity"] == "info" for f in actor["expert_findings"])
    assert not actor["verdict"].startswith("Almost ready")  # Actor SDG cameras come from the YAML
