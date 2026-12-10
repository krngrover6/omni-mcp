"""robot_snap_to_limits / robot_pose_errors: the pure parts (groups, headline, pose table). The live parts run in Isaac."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omniverse_scene_mcp import robot_live_tests as rlt  # noqa: E402

DUCK = ["left_hip_yaw", "left_knee", "neck_pitch", "head_yaw", "right_hip_yaw", "right_knee"]


class RobotLiveTests(unittest.TestCase):
    def test_groups_like_the_course(self) -> None:
        groups, rest = rlt.match_groups(DUCK, [["left_*"], ["right_*"], ["neck*", "head*"]])
        self.assertEqual(groups, [["left_hip_yaw", "left_knee"], ["right_hip_yaw", "right_knee"],
                                  ["neck_pitch", "head_yaw"]])
        self.assertEqual(rest, [])
        self.assertEqual(rlt.match_groups(DUCK, None), ([DUCK], []))
        groups, rest = rlt.match_groups(DUCK, ["left_*"])
        self.assertEqual(rest, ["neck_pitch", "head_yaw", "right_hip_yaw", "right_knee"])

    def test_headlines(self) -> None:
        rows = [{"joint": "a", "status": "pass"}, {"joint": "b", "status": "pass"}]
        self.assertEqual(rlt.snap_summary(rows)["headline"], "ALL JOINTS PASSED")
        rows.append({"joint": "c", "status": "blocked"})
        self.assertEqual(rlt.snap_summary(rows)["headline"], "ALL GAINS OK - SOME JOINTS BLOCKED")
        rows.append({"joint": "d", "status": "fail"})
        summary = rlt.snap_summary(rows)
        self.assertEqual(summary["headline"], "SOME JOINTS FAILED")
        self.assertEqual(summary["counts"]["fail"], 1)
        self.assertIn("gains", rows[-1]["meaning"])

    def test_pose_table_worst_first(self) -> None:
        table = rlt.pose_table({"knee": 70.0, "hip": -26.24, "head": 20.0, "gone": 1.0},
                               {"knee": 64.5, "hip": -26.0, "head": 19.0})
        self.assertEqual([r["joint"] for r in table["rows"]], ["gone", "knee", "head", "hip"])
        self.assertEqual(table["outside"], ["gone", "knee"])
        self.assertFalse(table["within_tolerance"])
        ok = rlt.pose_table({"hip": -26.24}, {"hip": -25.0})
        self.assertTrue(ok["within_tolerance"])
        self.assertIn("1.24", ok["plain"])


def test_groups_like_the_course() -> None:
    RobotLiveTests("test_groups_like_the_course").test_groups_like_the_course()


def test_headlines() -> None:
    RobotLiveTests("test_headlines").test_headlines()


def test_pose_table_worst_first() -> None:
    RobotLiveTests("test_pose_table_worst_first").test_pose_table_worst_first()


if __name__ == "__main__":
    unittest.main()
