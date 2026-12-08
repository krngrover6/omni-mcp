"""body_axes_explain on a Sketchfab-style import (rotateX 90 + scale 0.01), like the user's Toyota."""

from __future__ import annotations

from omniverse_scene_mcp import body_axes, features


def test_rotated_scaled_body_gives_local_numbers():
    try:
        from pxr import Usd, UsdGeom
    except ImportError:  # pragma: no cover
        return
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    car = UsdGeom.Xform.Define(stage, "/World/Car")
    car.AddRotateXOp().Set(90.0)
    car.AddScaleOp().Set((0.01, 0.01, 0.01))
    result = body_axes.body_axes_explain(stage, "/World/Car", world_point_m=[0.012, 0, 0.44], height_m=0.5,
                                         local_point=[1.2, 40, 0])
    assert result["ok"] and result["rotated"] and result["scaled"] and not result["mirrored"], result
    assert [a["points_to_world"] for a in result["axes"]] == ["+X", "+Z = UP", "-Y"], result["axes"]
    assert result["local_up_axis"] == "Y" and result["axes"][0]["one_step_m"] == 0.01
    assert result["height_local"]["local_value"] == [0.0, 50.0, 0.0], result["height_local"]
    assert result["world_to_local"]["local_value"] == [1.2, 44.0, 0.0]
    assert result["local_to_world"]["world_m"] == [0.012, 0.0, 0.4]
    assert "WRONG" in result["plain"]
    plain = UsdGeom.Xform.Define(stage, "/World/Plain")
    simple = body_axes.body_axes_explain(stage, "/World/Plain")
    assert not simple["rotated"] and not simple["scaled"] and "no trap" in simple["plain"], simple
    assert not body_axes.body_axes_explain(stage, "/Nope")["ok"]
    assert plain and features.FEATURES["body_axes_explain"].mutates is False
