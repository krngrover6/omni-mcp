"""joint_step_response maths (analyse_step on textbook 2nd-order responses) and physics_to_video helpers."""

from __future__ import annotations

import math
import os
import tempfile

from omniverse_scene_mcp import features, joint_response, physics_video


def _second_order(zeta: float, wn: float = 12.0, step: float = 30.0, seconds: float = 3.0, gain: float = 1.0):
    """Exact step response of a damped spring (a position drive on a joint)."""
    out = []
    for i in range(int(seconds * 60) + 1):
        t = i / 60
        if zeta < 1:
            wd = wn * math.sqrt(1 - zeta * zeta)
            y = 1 - math.exp(-zeta * wn * t) * (math.cos(wd * t) + zeta / math.sqrt(1 - zeta * zeta) * math.sin(wd * t))
        else:  # critically damped / over-damped (zeta = 1 used here)
            y = 1 - math.exp(-wn * t) * (1 + wn * t)
        out.append((t, y * step * gain))
    return out


def test_wobbly_good_slow_and_blocked_joints():
    wobbly = joint_response.analyse_step(_second_order(0.1), 30.0)
    assert wobbly["verdict"].startswith("Wobbly") and wobbly["overshoot_pct"] > 60 and "damping" in wobbly["advice"][0]
    good = joint_response.analyse_step(_second_order(0.8), 30.0)
    assert good["verdict"] == "Good" and good["overshoot_pct"] < 2 and good["settling_time_s"] < 1.0
    slow = joint_response.analyse_step(_second_order(1.0, wn=2.0), 30.0)
    assert slow["verdict"].startswith("Slow") and "stiffness" in slow["advice"][0]
    blocked = joint_response.analyse_step(_second_order(0.8, gain=0.3), 30.0)
    assert blocked["verdict"] == "Barely moves" and "limit" in blocked["advice"][0]
    short = joint_response.analyse_step(_second_order(0.8, gain=0.8), 30.0)
    assert short["verdict"] == "Never arrives" and short["steady_error_pct"] == 20.0
    negative = joint_response.analyse_step([(t, -v) for t, v in _second_order(0.8)], -30.0)
    assert negative["verdict"] == "Good" and negative["final_position"] < -29


def test_rotation_about_axis_sign():
    try:
        from pxr import Gf
    except ImportError:  # pragma: no cover
        return
    start = Gf.Matrix4d(1).SetTranslate(Gf.Vec3d(0, 0, 1))
    turned = Gf.Matrix4d(1).SetRotate(Gf.Rotation(Gf.Vec3d(0, 0, 1), 25)) * start
    delta = start.GetInverse() * turned
    assert abs(joint_response._rotation_about(delta, Gf.Vec3d(0, 0, 1)) - 25) < 1e-6
    back = Gf.Matrix4d(1).SetRotate(Gf.Rotation(Gf.Vec3d(0, 0, 1), -25)) * start
    assert abs(joint_response._rotation_about(start.GetInverse() * back, Gf.Vec3d(0, 0, 1)) + 25) < 1e-6


def test_video_helpers_and_registration():
    folder = tempfile.mkdtemp()
    image = physics_video.pillow()
    frames = []
    if image is not None:
        for i in range(3):
            path = os.path.join(folder, f"frame_{i:04d}.png")
            image.new("RGB", (64, 48), (i * 80, 40, 40)).save(path)
            frames.append(path)
        gif = physics_video.make_gif(frames, os.path.join(folder, "run.gif"), fps=10)
        assert gif["ok"] and gif["frames"] == 3 and os.path.getsize(gif["path"]) > 0
    else:  # pragma: no cover - no Pillow anywhere
        frames = [os.path.join(folder, "frame_0000.png")]
    page = physics_video.flipbook_html(frames, os.path.join(folder, "flipbook.html"), fps=10)
    text = open(page, encoding="utf-8").read()
    assert "frame_0000.png" in text and "setInterval" in text
    assert features.FEATURES["joint_step_measure"].location == "kit"
    assert features.FEATURES["configurator_build"].mutates and features.FEATURES["variant_fill_proxy"].mutates
    assert "Kit not available" in joint_response.joint_step_measure("/World/j")["message"]
