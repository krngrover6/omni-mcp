"""NVIDIA 6.2 course Module 5: sil_results (T33) and policy_inspect (T32)."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from omniverse_scene_mcp import sil_course as sl


def _walk(folder: Path, seed: int, fell=None, speed=0.24, friction=0.4, trace=None) -> None:
    folder.mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps({"seed": seed, "friction": friction, "fell_at": fell,
                                                    "mean_body_vx_after_5s": speed}))
    if trace is not None:
        (folder / "trace.json").write_text(json.dumps(trace))


def test_walk_verdict_rule_and_trace():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _walk(root / "vx0.25_f0.4_s1", 1, speed=0.21)                 # 84% of 0.25: PASS
        _walk(root / "vx0.25_f0.4_s2", 2, speed=0.19)                 # 76%: too slow
        _walk(root / "vx0.25_f0.06_s1", 1, fell=12.3, speed=0.3, friction=0.06)
        # the trace overrides result.json: steady 0.3 m/s, trunk upright, then a fall at t = 20
        trace = [{"t": t / 2, "x": 0.3 * t / 2, "y": 0.0, "vbx": 0.3, "gz": -1.0 if t < 40 else 0.0, "z": 0.2}
                 for t in range(61)]
        _walk(root / "vx0.25_f1.0_s1", 1, speed=0.3, friction=1.0, trace=trace)
        r = sl.sil_results(str(root))
        part = r["parts"][0]
        assert part["runs"] == 4 and "1 of 4 walks pass" in part["plain"], part["plain"]
        why = {f["run"]: f["why"] for f in part["failed"]}
        assert why == {"vx0.25_f0.4_s2": "too slow", "vx0.25_f0.06_s1": "fell", "vx0.25_f1.0_s1": "fell"}
        assert "have no trace.json" in part["note"]
        traced = sl.walk_verdict(root / "vx0.25_f1.0_s1" / "result.json")
        assert traced["fell_at"] == 20.0 and traced["true_m"] == 4.35


def test_csv_and_ball_games():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "envelope.csv").write_text("command_mps,friction,seed,fell,fall_time_s,mean_speed_mps,pass\n"
                                           "0.15,1.0,1,false,,0.15,true\n0.15,1.0,2,false,,0.14,true\n"
                                           "0.40,1.3,1,true,8.1,0.2,false\n")
        (root / "friction.csv").write_text("engine,friction,seed,fell,fall_time_s,distance_m,mean_speed_mps\n"
                                           "physx,0.02,1,false,,2.0,0.1\n")
        game = {"reason": "delivered", "sim_s": 26.18, "fell_at": None, "game": {"state": "DONE", "kicks": 3},
                "ball_to_person_m": 0.4}
        for seed, sim_s in ((1, 26.18), (2, 30.0)):
            (root / f"gt_{seed}.json").write_text(json.dumps({**game, "sim_s": sim_s}))
        (root / "gt_3.json").write_text(json.dumps({**game, "reason": "timeout", "sim_s": 90.0}))
        r = sl.sil_results(str(root))
        plain = r["plain"]
        assert "envelope.csv: 2 of 3 runs pass, 1 fell" in plain
        assert "friction.csv: 1 runs, 0 fell (no pass column" in plain
        assert "delivered 2/3, falls 0, median sim_s of deliveries 28.09" in plain


def test_joint_mapping_and_missing_policy():
    m = sl.joint_mapping(["a", "b", "c", "x"], ["a", "c", "b", "d"])
    assert m["same_index"] == 1 and m["missing_on_robot"] == ["x"] and m["robot_only"] == ["d"]
    assert "map by NAME" in m["plain"]
    r = sl.policy_inspect("C:/nowhere/duck_walk.onnx")
    assert not r["ok"] and "not published" in r["hint"]


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    assert FEATURES["sil_results"].module == "sil_course" and FEATURES["policy_inspect"].location == "local"
