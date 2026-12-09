"""cad_name_decode / name_transcode, scene_gpu_budget and exam_readiness."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from omniverse_scene_mcp import cad_names, exam_readiness, features

# Pairs produced by NVIDIA's own encoder (usdex.core.getValidPrimName, Isaac Sim 6.1 omni.usdex.libs 2.3.0); the
# first seven are also in usdex's own tests. The decoder was checked on 2,977 random names the same way.
NVIDIA_PAIRS = {
    "/": "tn__l0", "#": "tn__Z0", " ": "tn__W0", "1": "tn__1_", "1_mesh": "tn__1_mesh_", "1 mesh": "tn__1mesh_c5",
    "カーテンウォール": "tn__sxB76l2Y5o0X16",
    "Release 2021.1 Carter v2.0 ASM": "tn__Release20211Carterv20ASM_WPDKOkCO",
    "Body Box Cover": "tn__BodyBoxCover_mC8", "Wheel Left-01": "tn__WheelLeft01_mBt4", "a  b": "tn__ab_Z22",
    "ä": "tn__g6", "ß": "tn__b6", "0640276000_1_69": "tn__0640276000_1_69_", "": "tn__",
}


def test_names_decode_and_encode_exactly_like_nvidia():
    for text, name in NVIDIA_PAIRS.items():
        assert cad_names.encode_name(text) == name, text
        assert cad_names.decode_name(name) == text, name
    assert cad_names.encode_name("Body_Box") == "Body_Box"  # valid names stay as they are
    assert cad_names.decode_name("Body_Box") is None and cad_names.decode_name("tn__ab_!!") is None
    result = cad_names.name_transcode(names=["tn__BodyBoxCover_mC8", "Wheel Left-01"])
    assert result["results"][0]["readable"] == "Body Box Cover"
    assert result["results"][1]["prim_name"] == "tn__WheelLeft01_mBt4"
    assert not cad_names.name_transcode()["ok"]


def test_cad_name_decode_and_display_names_on_a_converted_robot():
    try:
        from pxr import Usd, UsdGeom
    except ImportError:  # pragma: no cover
        return
    from omniverse_scene_mcp.undo import UndoStack

    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/World")
    asm = UsdGeom.Xform.Define(stage, "/World/tn__Release20211Carterv20ASM_WPDKOkCO").GetPrim()
    asm.SetMetadata("displayName", "Release 2021.1 Carter v2.0 ASM")
    for i in range(3):
        UsdGeom.Xform.Define(stage, f"/World/tn__Release20211Carterv20ASM_WPDKOkCO/"
                                    f"{cad_names.encode_name(f'PEM FHS-M4-12 {i}')}")
    scan = cad_names.cad_name_decode(stage)
    assert scan["encoded_names"] == 4 and scan["without_displayName"] == 3, scan
    assert {"part": "PEM FHS-M4-12", "times": 3} in scan["most_repeated_parts"], scan
    stack = UndoStack()
    preview = cad_names.cad_display_names(stage, undo_stack=stack)
    assert preview["dry_run"] and preview["would_write"] == 3, preview
    done = cad_names.cad_display_names(stage, undo_stack=stack, dry_run=False)
    assert done["wrote"] == 3, done
    bolt = stage.GetPrimAtPath(f"/World/tn__Release20211Carterv20ASM_WPDKOkCO/{cad_names.encode_name('PEM FHS-M4-12 0')}")
    assert bolt.GetMetadata("displayName") == "PEM FHS-M4-12 0"
    stack.undo_last(stage=stage, dry_run=False)
    assert not bolt.HasAuthoredMetadata("displayName")
    assert features.FEATURES["cad_display_names"].mutates and not features.FEATURES["cad_name_decode"].mutates


def test_gpu_budget_counts_prototypes_once_and_names_the_costly_payload():
    try:
        from pxr import Gf, Usd, UsdGeom
    except ImportError:  # pragma: no cover
        return
    import os

    from omniverse_scene_mcp import gpu_budget

    folder = Path(tempfile.mkdtemp())
    os.environ[gpu_budget.CALIBRATION_ENV] = str(folder / "calibration.json")  # never the real one
    part = Usd.Stage.CreateNew(str(folder / "part.usda"))
    UsdGeom.Xform.Define(part, "/P")
    mesh = UsdGeom.Mesh.Define(part, "/P/M")
    mesh.CreatePointsAttr([Gf.Vec3f(i, 0, 0) for i in range(4000)])
    mesh.CreateFaceVertexCountsAttr([3] * 2000)
    mesh.CreateFaceVertexIndicesAttr([i % 4000 for i in range(6000)])
    part.SetDefaultPrim(part.GetPrimAtPath("/P"))
    part.Save()
    stage = Usd.Stage.CreateInMemory()
    for i in range(10):
        prim = stage.DefinePrim(f"/World/Copy_{i}")
        prim.GetReferences().AddReference(str(folder / "part.usda"))
        prim.SetInstanceable(True)
    stage.DefinePrim("/World/Machine").GetPayloads().AddPayload(str(folder / "part.usda"))
    result = gpu_budget.scene_gpu_budget(stage, budget_gb=6)
    one = 4000 * 32 + 2000 * (12 + gpu_budget.BVH_BYTES_PER_TRIANGLE)
    # 10 instances share ONE prototype + the payloaded copy = 2 meshes, not 11.
    assert result["meshes"] == 2 and result["triangles"] == 4000, result
    assert result["parts_mb"]["geometry"] == round(2 * one / 1e6), result["parts_mb"]
    assert result["payloads_by_cost"][0]["payload"] == "/World/Machine"
    assert result["verdict"] == "fits" and result["budget_mb"] == 6144
    tiny = gpu_budget.scene_gpu_budget(stage, budget_gb=1.6)
    assert tiny["verdict"] in ("tight", "too big") and tiny["fixes"], tiny


def test_exam_readiness_maps_note_headings_to_objectives():
    folder = Path(tempfile.mkdtemp())
    (folder / "composition-arcs").mkdir()
    (folder / "composition-arcs" / "index.html").write_text(
        "<h2>Your lessons</h2><h2 class='big'>LIVERPS strength order</h2><h2>Variant sets: menus and selections</h2>",
        encoding="utf-8")
    (folder / "isaac-car").mkdir()
    (folder / "isaac-car" / "index.html").write_text("<h2>Variant sets everywhere</h2>", encoding="utf-8")
    result = exam_readiness.exam_readiness(notes_root=str(folder))
    assert result["ok"] and result["ideas_read"] == 2 and result["notes_pages"] == ["composition-arcs"], result
    assert 0 < result["objectives_covered"] < result["objectives_total"]
    assert 0 < result["exam_share_covered_pct"] < 100
    assert result["blank_objectives"] and result["next_steps"]
    assert features.FEATURES["exam_readiness"].location == "local"


def test_gpu_calibrate_learns_a_factor_per_gpu():
    try:
        from pxr import Gf, Usd, UsdGeom
    except ImportError:  # pragma: no cover
        return
    import os

    from omniverse_scene_mcp import gpu_budget

    folder = Path(tempfile.mkdtemp())
    os.environ[gpu_budget.CALIBRATION_ENV] = str(folder / "calibration.json")
    stage = Usd.Stage.CreateInMemory()
    mesh = UsdGeom.Mesh.Define(stage, "/Big")
    mesh.CreatePointsAttr([Gf.Vec3f(i, 0, 0) for i in range(400_000)])
    mesh.CreateFaceVertexCountsAttr([3] * 200_000)
    mesh.CreateFaceVertexIndicesAttr([i % 400_000 for i in range(600_000)])
    readings = iter([{"gpu": "Test GPU", "total_mb": 6144, "used_mb": 2000, "free_mb": 4144},
                     {"gpu": "Test GPU", "total_mb": 6144, "used_mb": 2000 + 150, "free_mb": 3994}])
    real = gpu_budget.gpu_now
    try:
        gpu_budget.gpu_now = lambda: next(readings, {"gpu": "Test GPU", "total_mb": 6144, "used_mb": 2150,
                                                     "free_mb": 3994})
        assert not gpu_budget.gpu_calibrate(stage, step="scene")["ok"]  # no empty baseline yet
        readings = iter([{"gpu": "Test GPU", "total_mb": 6144, "used_mb": 2000, "free_mb": 4144},
                         {"gpu": "Test GPU", "total_mb": 6144, "used_mb": 2150, "free_mb": 3994}])
        assert gpu_budget.gpu_calibrate(stage, step="empty")["ok"]
        done = gpu_budget.gpu_calibrate(stage, step="scene", note="test")
        estimate = done["sample"]["estimate_mb"]
        assert done["ok"] and abs(done["sample"]["factor"] - round(150 / estimate, 2)) < 0.02, done
        budget = gpu_budget.scene_gpu_budget(stage, budget_gb=6)
        # one sample: slope 1 + a fixed overhead (rise - estimate), so the same scene comes out at base + rise
        assert budget["calibration"]["slope"] == 1.0, budget["calibration"]
        assert abs(budget["estimate_mb"] - (gpu_budget.BASE_APP_MB + 150)) < 15, budget
        assert "real" in budget["plain"] and gpu_budget.gpu_calibrate(stage)["samples"]
    finally:
        gpu_budget.gpu_now = real
    # The Nova lesson: one small scene must NOT become a x5 multiplier for a 20x bigger factory.
    calib = Path(os.environ[gpu_budget.CALIBRATION_ENV])
    calib.write_text(json.dumps({"samples": [{"gpu": "G", "estimate_mb": 124, "rise_mb": 624}]}), encoding="utf-8")
    model = gpu_budget.calibration_factor("G")
    assert model["slope"] == 1.0 and model["overhead_mb"] == 500, model
    calib.write_text(json.dumps({"samples": [{"gpu": "G", "estimate_mb": 100, "rise_mb": 600},
                                             {"gpu": "G", "estimate_mb": 1000, "rise_mb": 1950}]}), encoding="utf-8")
    model = gpu_budget.calibration_factor("G")
    assert model["slope"] == 1.5 and model["overhead_mb"] == 450, model
    from omniverse_scene_mcp import features
    assert features.FEATURES["gpu_calibrate"].location == "stage"


def test_exam_readiness_twin_objectives_share_study():
    """The blueprint lists some objectives twice word for word (1.8 / 6.2): studying one covers both."""
    from omniverse_scene_mcp.exam import blueprint

    texts: dict = {}
    for dom in blueprint.blueprint()["domains"]:
        for obj in dom["objectives"]:
            texts.setdefault(" ".join(obj["text"].lower().split()), []).append(obj["id"])
    pairs = [ids for ids in texts.values() if len(ids) > 1]
    if not pairs:
        return
    folder = Path(tempfile.mkdtemp())
    (folder / "beyond-basics").mkdir()
    (folder / "beyond-basics" / "index.html").write_text(
        "<h2>Why is my value ignored once the stage is composed?</h2>", encoding="utf-8")
    result = exam_readiness.exam_readiness(notes_root=str(folder), brief=False)
    assert "detail" not in exam_readiness.exam_readiness(notes_root=str(folder))
    status = {row["id"]: row["status"] for dom in result["detail"] for row in dom["objectives_detail"]}
    for ids in pairs:
        assert len({status[i] for i in ids}) == 1, (ids, [status[i] for i in ids])
