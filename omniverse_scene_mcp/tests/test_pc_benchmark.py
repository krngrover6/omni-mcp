"""pc_benchmark: FPS summary, runs kept per computer, and comparison of the same scene across two computers."""

from __future__ import annotations

import os
import tempfile

from omniverse_scene_mcp import features, pc_benchmark


def test_fps_summary_ignores_paused_samples():
    summary = pc_benchmark.summarize_fps([None, 0, 30, 32, 31, 29, 60])
    assert summary["samples"] == 5 and summary["median_fps"] == 31.0 and summary["low_fps"] == 29.0
    assert pc_benchmark.summarize_fps([None, 0])["median_fps"] is None


def test_runs_compare_laptop_with_new_pc():
    old = os.environ.get(pc_benchmark.HISTORY_ENV)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ[pc_benchmark.HISTORY_ENV] = os.path.join(tmp, "bench.json")
        try:
            assert pc_benchmark.pc_benchmark_history()["runs"] == []
            first = pc_benchmark.record_run({"scene": "C:/a/nova_opt.usda", "computer": "laptop / RTX 3060",
                                             "open_seconds": 12.0, "median_fps": 20.0, "gpu_rise_mb": 600,
                                             "date": "2026-12-09 17:00"})
            assert first["compared"] == []
            second = pc_benchmark.record_run({"scene": "D:/b/NOVA_OPT.usda", "computer": "pc / RTX 5070 Ti",
                                              "open_seconds": 4.0, "median_fps": 80.0, "gpu_rise_mb": 650,
                                              "date": "2026-12-19 10:00"})
            row = second["compared"][0]
            assert row["opens_faster_x"] == 3.0 and row["fps_higher_x"] == 4.0
            assert "3.0x faster" in row["plain"]
            history = pc_benchmark.pc_benchmark_history()
            assert len(history["runs"]) == 2 and history["comparisons"][0]["fps_higher_x"] == 4.0
            assert pc_benchmark.pc_benchmark_history(scene="other.usda")["runs"] == []
        finally:
            if old is None:
                os.environ.pop(pc_benchmark.HISTORY_ENV, None)
            else:
                os.environ[pc_benchmark.HISTORY_ENV] = old
    assert features.FEATURES["pc_benchmark_history"].location == "local"


def test_online_assets_and_cap():
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "layers"))
        with open(os.path.join(tmp, "layers", "mat.usda"), "w", encoding="utf-8") as handle:
            handle.write('#usda 1.0\nover "World" { asset info:mdl:sourceAsset = '
                         '@https://example.invalid/Carpaint_02.mdl@ }\n')
        with open(os.path.join(tmp, "scene.usda"), "w", encoding="utf-8") as handle:
            handle.write('#usda 1.0\n(\n    subLayers = [@./layers/mat.usda@]\n)\nasset a = @OmniPBR.mdl@\n')
        assert pc_benchmark.online_assets(os.path.join(tmp, "scene.usda")) == [
            "https://example.invalid/Carpaint_02.mdl"]
        assert pc_benchmark.online_assets(os.path.join(tmp, "scene.usda"), depth=0) == []
    assert pc_benchmark.capped(29.7, 30.0) and not pc_benchmark.capped(20.0, 30.0) and not pc_benchmark.capped(60, None)
    assert features.FEATURES["frame_cap"].location == "kit" and features.FEATURES["frame_cap"].mutates
