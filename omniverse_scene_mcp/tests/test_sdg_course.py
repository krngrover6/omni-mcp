"""NVIDIA 6.2 course Module 4: course_models_status (T26) and course_dataset_check (T27)."""
from __future__ import annotations

import json
import struct
import tempfile
from pathlib import Path

from omniverse_scene_mcp import sdg_course as sc

FIELDS = [("semanticId", "<u4"), ("x_min", "<i4"), ("y_min", "<i4"), ("x_max", "<i4"), ("y_max", "<i4"),
          ("occlusionRatio", "<f4")]


def _write_npy(path: Path, rows: list[tuple]) -> None:
    """A structured .npy like BasicWriter's, written by hand (no numpy needed)."""
    header = "{'descr': %r, 'fortran_order': False, 'shape': (%d,), }" % (FIELDS, len(rows))
    header += " " * (63 - (10 + len(header)) % 64) + "\n"
    body = b"".join(struct.pack("<IiiiiF".replace("F", "f"), *r) for r in rows)
    path.write_bytes(b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header.encode("latin1") + body)


def _frame(root: Path, tag: str, boxes: list[tuple[str, str, int, int]]) -> None:
    """boxes: (prim, class, x_min, width)"""
    classes = sorted({c for _, c, _, _ in boxes})
    ids = {c: i for i, c in enumerate(classes)}
    _write_npy(root / f"bounding_box_2d_tight_{tag}.npy",
               [(ids[c], x, 100, x + w, 100 + w, 0.0) for _, c, x, w in boxes])
    (root / f"bounding_box_2d_tight_labels_{tag}.json").write_text(json.dumps({str(i): {"class": c} for c, i in ids.items()}))
    (root / f"bounding_box_2d_tight_prim_paths_{tag}.json").write_text(json.dumps([p for p, _, _, _ in boxes]))


def _run(root: Path, golf_labelled: bool, shift: int = 0) -> Path:
    root.mkdir(parents=True)
    params = []
    for i in range(4):
        golf_dist = 0.9 if i % 2 == 0 else 2.4          # 25 px near, 9 px far (hfov 90 at 640 wide: fx 320)
        boxes = [("/World/Ball120", "ball", 50 + i + (shift if i == 2 else 0), 40)]
        if golf_labelled:
            boxes.append(("/World/GolfBall/Geometry/mesh", "ball", 300, 25))
        _frame(root, f"{i:06d}", boxes)
        params.append({"frame": i, "seed": 0, "width": 640, "height": 360, "hfov_deg": 90.0,
                       "balls": [{"prim": "/World/Ball120", "diameter_m": 0.12, "dist_m": 1.0},
                                 {"prim": "/World/GolfBall", "diameter_m": 0.0707, "dist_m": golf_dist}]})
    (root / "params.jsonl").write_text("\n".join(json.dumps(p) for p in params) + "\n")
    return root


def test_models_status_reads_the_course_list():
    with tempfile.TemporaryDirectory() as tmp:
        models = Path(tmp) / "synthetic-data" / "models"
        models.mkdir(parents=True)
        (models / "duck_ball_person.onnx").write_text("version https://git-lfs.github.com/spec/v1\noid sha256:7d2c\n")
        (models / "duck_ball_person_fixed_lighting.onnx").write_bytes(b"not the real model")
        r = sc.course_models_status(tmp)
        state = {f["file"].split("/")[-1]: f["state"] for f in r["files"]}
        assert state["duck_ball_person.onnx"] == "lfs_pointer"
        assert state["duck_ball_person_fixed_lighting.onnx"] == "checksum_mismatch"
        assert state["duck_walk.onnx"] == "missing" and state["held_out"] == "missing"
        assert r["total"] == 11 and r["present"] == 0 and r["blocked_lessons"]


def test_unlabelled_golf_ball_found_and_label_fixes_it():
    with tempfile.TemporaryDirectory() as tmp:
        plain = sc.course_dataset_check(str(_run(Path(tmp) / "first20", golf_labelled=False)))
        golf = [f for f in plain["findings"] if f["code"] == "visible_without_box"]
        assert len(golf) == 1 and golf[0]["severity"] == "error", plain["findings"]
        assert "placed in view in 4 frames, 2 of them big enough" in golf[0]["what"]
        assert plain["per_class"]["ball"]["boxes"] == 4
        fixed = sc.course_dataset_check(str(_run(Path(tmp) / "labelled", golf_labelled=True)))
        assert not [f for f in fixed["findings"] if f["code"] == "visible_without_box"], fixed["findings"]
        assert fixed["per_class"]["ball"]["size_bins"] == {"<16 px": 0, "16-32 px": 4, "32-64 px": 4, ">=64 px": 0}


def test_repeatability_and_leakage():
    with tempfile.TemporaryDirectory() as tmp:
        a = _run(Path(tmp) / "a", True)
        same = sc.course_dataset_check(str(a), run_b=str(_run(Path(tmp) / "b", True)))
        assert same["repeatability"]["frames_different"] == 0
        moved = sc.course_dataset_check(str(a), run_b=str(_run(Path(tmp) / "c", True, shift=5)))
        assert moved["repeatability"]["frames_different"] == 1
        assert moved["repeatability"]["differences"][0]["moved_px"] == 5
        relabel = sc.course_dataset_check(str(a), run_b=str(_run(Path(tmp) / "d", False)))["repeatability"]
        assert relabel["verdict"].startswith("SAME LAYOUTS") and "GolfBall/Geometry/mesh" in relabel["verdict"]

        def coco(name, frames):
            p = Path(tmp) / name
            p.mkdir()
            imgs = [{"id": i, "file_name": f"{i}.jpg", "seed": 1, "frame": f} for i, f in enumerate(frames)]
            (p / "annotations.json").write_text(json.dumps({"info": {}, "images": imgs, "categories": [],
                                                            "annotations": []}))
            return str(p)
        ok = sc.leakage(coco("train", [0, 1, 2]), coco("val", [3]))
        assert ok["shared"] == 0 and ok["verdict"].startswith("OK")
        leak = sc.course_dataset_check(str(a), train=coco("train2", [0, 1, 2]), val=coco("val2", [2, 3]))
        assert leak["leakage"]["shared"] == 1
        assert any(f["code"] == "layout_leakage" for f in leak["findings"])


def test_registered():
    from omniverse_scene_mcp.features import FEATURES
    assert FEATURES["course_models_status"].location == "local"
    assert FEATURES["course_dataset_check"].module == "sdg_course"
