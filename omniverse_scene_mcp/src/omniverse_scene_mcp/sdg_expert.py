"""SDG expert layer: judge a dataset, a design and a scene the way an SDG engineer would, with why + fix for each.

Why (2026-12-02, user: "make these more intelligent like an expert"): the coach checked steps (is there a light, a
writer) but not what decides whether a dataset TRAINS well: class balance, object sizes in pixels, occlusion,
where objects sit in the image, how much frames differ, and whether the cameras can see the labelled objects at all.

Data formats are the real Isaac 6.1 ones (omni.replicator.core 1.13.36 annotators_default.py + basicwriter.py):
  bounding_box_2d_{tight,loose}_NNNN.npy  structured [semanticId u4, x_min i4, y_min i4, x_max i4, y_max i4,
                                          occlusionRatio f4]; pixels; occlusionRatio = -1 when Isaac can't
                                          compute it (labelled prims made of several meshes)
  bounding_box_2d_*_labels_NNNN.json      {"<semanticId>": {"class": "a,b"}} per frame
NVIDIA facts are marked as such (Isaac 6.1 skills/data-collection-sim/SKILL.md). Numbers marked "rule of thumb" are
common practice in object-detection work, not NVIDIA rules; they are thresholds for a warning, never hard limits.
"""

from __future__ import annotations

import json
import math
import statistics
import struct
from pathlib import Path
from typing import Any

TINY_PX = 16          # rule of thumb: objects under ~16 px on the short side are hard for most detectors
SMALL_PX = 32
IMBALANCE_RATIO = 10  # rule of thumb: the most common class has > 10x the instances of the rarest
HEAVY_OCCLUSION = 0.8
USD_FOCAL_MM = 50.0      # UsdGeom.Camera fallback focalLength
USD_APERTURE_MM = 20.955  # UsdGeom.Camera fallback horizontalAperture


def _finding(severity: str, what: str, why: str, fix: str) -> dict[str, str]:
    return {"severity": severity, "what": what, "why": why, "fix": fix}


def png_size(path: Path) -> tuple[int, int] | None:
    head = path.read_bytes()[:24] if path.stat().st_size >= 24 else b""
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


THUMB_W, THUMB_H, THUMB_SAMPLES = 32, 24, 3
NEAR_DUPLICATE_MAX_DIFF = 8  # grey levels (0-255): no thumbnail cell changed more than this = nothing moved


def thumbnail(width: int, height: int, channels: int, pixels: bytes) -> tuple[float, ...]:
    """32x24 grey thumbnail, each cell the mean of 3x3 sampled pixels (light, noise-tolerant).

    Seen 2026-12-02 on NVIDIA's own golden 'assets drop' frames: an 8x8 average hash called frames with many more
    boxes 'near-identical' because small objects on a big uniform floor barely move a coarse hash. Comparing the
    largest per-cell change catches any local change while ignoring render noise."""
    cells = []
    for gy in range(THUMB_H):
        for gx in range(THUMB_W):
            total = 0
            for sy in range(THUMB_SAMPLES):
                for sx in range(THUMB_SAMPLES):
                    x = int((gx + (sx + 0.5) / THUMB_SAMPLES) * width / THUMB_W)
                    y = int((gy + (sy + 0.5) / THUMB_SAMPLES) * height / THUMB_H)
                    base = (min(y, height - 1) * width + min(x, width - 1)) * channels
                    total += pixels[base] + pixels[base + 1] + pixels[base + 2]
            cells.append(total / (3 * THUMB_SAMPLES * THUMB_SAMPLES))
    return tuple(cells)


def frames_differ_by(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return max(abs(x - y) for x, y in zip(a, b))


def _labels(path: Path) -> dict[int, str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, value in (raw.items() if isinstance(raw, dict) else []):
        name = value.get("class") if isinstance(value, dict) else value
        if isinstance(name, str) and str(key).lstrip("-").isdigit():
            out[int(key)] = name.split(",")[0]
    return out


def box_insights(box_files: list[Path], label_files: dict[str, Path], size: tuple[int, int] | None,
                 read_boxes: Any) -> dict[str, Any]:
    """Per-class statistics and expert findings from the 2D box files (read_boxes(path) -> list of row dicts)."""
    per_class: dict[str, dict[str, Any]] = {}
    grid = [0] * 9
    per_frame, truncated, frames_seen = [], 0, 0
    width, height = size or (0, 0)
    rows_all = []
    for path in box_files:
        rows = read_boxes(path)
        if rows is None:
            continue
        frames_seen += 1
        names = _labels(label_files.get(str(path.parent / path.stem), Path("-")))
        per_frame.append(len(rows))
        for row in rows:
            rows_all.append(row)
            cls = names.get(int(row.get("semanticId", -1)), f"id {row.get('semanticId')}")
            w = row["x_max"] - row["x_min"]
            h = row["y_max"] - row["y_min"]
            stats = per_class.setdefault(cls, {"instances": 0, "frames": set(), "short_sides": [], "areas": [],
                                               "occlusion": [], "unknown_occlusion": 0})
            stats["instances"] += 1
            stats["frames"].add(path.name)
            stats["short_sides"].append(max(0, min(w, h)))
            stats["areas"].append(max(0, w) * max(0, h))
            occ = row.get("occlusionRatio")
            if occ is None or occ < 0:
                stats["unknown_occlusion"] += 1
            else:
                stats["occlusion"].append(float(occ))
            if not width:
                width, height = max(width, row["x_max"] + 1), max(height, row["y_max"] + 1)
    for row in rows_all:
        if width and height:
            cx = (row["x_min"] + row["x_max"]) / 2 / width
            cy = (row["y_min"] + row["y_max"]) / 2 / height
            grid[min(2, max(0, int(cy * 3))) * 3 + min(2, max(0, int(cx * 3)))] += 1
            if row["x_min"] <= 0 or row["y_min"] <= 0 or row["x_max"] >= width - 1 or row["y_max"] >= height - 1:
                truncated += 1
    classes, findings = {}, []
    for cls, stats in sorted(per_class.items(), key=lambda item: -item[1]["instances"]):
        sides = sorted(stats["short_sides"])
        areas = sorted(a for a in stats["areas"] if a > 0)
        occ = stats["occlusion"]
        tiny = sum(1 for s in sides if s < TINY_PX)
        spread = (areas[int(len(areas) * 0.9)] / max(areas[int(len(areas) * 0.1)], 1)) if len(areas) >= 10 else None
        classes[cls] = {
            "instances": stats["instances"], "frames_with_it": len(stats["frames"]),
            "median_short_side_px": statistics.median(sides) if sides else None,
            "tiny_under_16px": tiny,
            "size_spread_p90_over_p10": round(spread, 1) if spread else None,
            "mean_occlusion": round(statistics.fmean(occ), 2) if occ else None,
            "heavily_occluded": sum(1 for o in occ if o > HEAVY_OCCLUSION),
            "occlusion_unknown": stats["unknown_occlusion"],
        }
        if sides and tiny / len(sides) > 0.3:
            findings.append(_finding(
                "high", f"{cls}: {tiny} of {len(sides)} boxes are under {TINY_PX} px on the short side.",
                "Detectors learn little from a few pixels (rule of thumb); these boxes mostly add label noise.",
                "Move the cameras closer / narrow the distance range, raise the resolution, or drop boxes under "
                "the threshold when training."))
        if spread is not None and spread < 2:
            findings.append(_finding(
                "medium", f"{cls}: object sizes barely change (p90/p10 area {spread:.1f}).",
                "The model only sees this object at one distance and will miss it nearer or farther away.",
                "Randomize camera distance (rep.modify.pose / camera position ranges) or object scale."))
        if occ and statistics.fmean(occ) < 0.05 and len(occ) >= 20:
            findings.append(_finding(
                "medium", f"{cls}: almost never occluded (mean occlusion {statistics.fmean(occ):.2f}).",
                "Real scenes hide objects behind others; a model that never saw that fails on partly hidden ones.",
                "Scatter distractor objects (rep.randomizer.scatter_2d / instantiate) between camera and objects."))
        if occ and sum(1 for o in occ if o > HEAVY_OCCLUSION) / len(occ) > 0.4:
            findings.append(_finding(
                "medium", f"{cls}: {sum(1 for o in occ if o > HEAVY_OCCLUSION)} boxes are over 80% hidden.",
                "Mostly-hidden objects are ambiguous even for people; too many of them teach guessing.",
                "Reduce clutter in front of the camera or filter boxes by occlusionRatio when training."))
        if stats["unknown_occlusion"] == stats["instances"] and stats["instances"]:
            findings.append(_finding(
                "info", f"{cls}: occlusion unknown (-1) for every box.",
                "NVIDIA: occlusionRatio is only computed for labelled prims made of ONE mesh; multi-mesh assets give -1.",
                "Label the single mesh instead of a multi-mesh parent if you need occlusion values."))
    counts = {cls: info["instances"] for cls, info in classes.items()}
    if len(counts) >= 2 and min(counts.values()) and max(counts.values()) / min(counts.values()) > IMBALANCE_RATIO:
        rare = min(counts, key=counts.get)
        findings.append(_finding(
            "high", f"Class imbalance: {max(counts.values())} vs {counts[rare]} instances ({rare} is rare).",
            "A model trained on this mostly predicts the common class; the rare one gets poor recall (rule of thumb "
            f"warning above {IMBALANCE_RATIO}x).",
            f"Spawn more {rare} per frame (rep.randomizer.instantiate / scatter), or weight it when training."))
    total = sum(grid)
    if total >= 30:
        top = max(grid)
        empty = sum(1 for cell in grid if cell == 0)
        if top / total > 0.5 or empty >= 4:
            findings.append(_finding(
                "medium", f"Position bias: {round(100 * top / total)}% of objects sit in one ninth of the image, "
                          f"{empty} of 9 image areas never have one.",
                "The model may learn 'objects are in the middle' and miss them near the edges.",
                "Randomize object positions (rep.randomizer.scatter_2d) and camera aim, not only rotations."))
    if per_frame:
        empty_frames = sum(1 for n in per_frame if n == 0)
        if empty_frames / len(per_frame) > 0.3:
            findings.append(_finding(
                "medium", f"{empty_frames} of {len(per_frame)} frames have no labelled object.",
                "Some empty frames teach 'nothing here' (useful); a third or more mostly waste rendering time.",
                "Aim cameras at the objects (Actor SDG: aim_at_targets) or tighten the scatter area."))
    if rows_all and truncated / len(rows_all) > 0.3:
        findings.append(_finding(
            "info", f"{truncated} of {len(rows_all)} boxes touch the image border (cut off).",
            "Cut-off objects are realistic in moderation; very many make box edges unreliable.",
            "Keep objects a bit further inside the camera view or accept it as realism."))
    for cls, info in classes.items():
        if info["instances"] < 200:
            findings.append(_finding(
                "info", f"{cls}: {info['instances']} instances so far.",
                "Fine for a pilot; detectors usually need on the order of 1,000+ varied instances per class "
                "(rule of thumb, depends on the task) before results mean much.",
                "Scale the frame count only after this pilot passes every other check."))
            break
    return {"frames_with_box_files": frames_seen, "classes": classes,
            "objects_per_frame": {"mean": round(statistics.fmean(per_frame), 2) if per_frame else 0,
                                  "max": max(per_frame) if per_frame else 0},
            "image_grid_3x3": [grid[0:3], grid[3:6], grid[6:9]], "boxes_cut_by_border": truncated,
            "findings": findings}


def frame_variety(thumbs: dict[str, tuple[float, ...]], means: list[float]) -> list[dict[str, str]]:
    """Near-duplicate frames and lighting variety from the sampled RGB frames."""
    findings = []
    names = list(thumbs)
    near = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if frames_differ_by(thumbs[a], thumbs[b]) <= NEAR_DUPLICATE_MAX_DIFF:
                near.append((a, b))
    if near and len(near) >= max(1, len(names) // 3):
        findings.append(_finding(
            "high", f"{len(near)} pair(s) of sampled frames look almost the same (e.g. {near[0][0]} / {near[0][1]}).",
            "Near-identical frames add rendering time but no new information; the dataset is smaller than it looks.",
            "Check the randomizers actually run every frame (trigger) and change enough: pose, camera, lights."))
    if len(means) >= 4 and statistics.pstdev(means) < 3:
        findings.append(_finding(
            "info", f"Brightness hardly changes between frames (spread {statistics.pstdev(means):.1f} of 255).",
            "If the real cameras see different light (day/night, lamps), a model trained under one light can fail.",
            "Randomize light intensity/colour (light prims' intensity, a dome light texture) if that matches reality."))
    return findings


# ------------------------------------------------------------------------------------------------ design


_GOALS = {
    "detection_2d": {"writer": "BasicWriter (or CocoWriter / KittiWriter for training code that wants that format)",
                     "annotators": ["rgb", "bounding_box_2d_tight", "(optional) occlusion"],
                     "vary": ["object position + rotation (rep.randomizer.scatter_2d, rotation)",
                              "camera distance and angle (rep.modify.pose on the camera)",
                              "lighting intensity/colour", "distractor objects (rep.randomizer.instantiate)",
                              "materials/colours if real objects vary (rep.randomizer.materials / color)"]},
    "segmentation": {"writer": "BasicWriter",
                     "annotators": ["rgb", "semantic_segmentation", "instance_segmentation if each object needs "
                                    "its own colour"],
                     "vary": ["object pose", "camera pose", "lighting", "backgrounds / floor materials"]},
    "depth": {"writer": "BasicWriter",
              "annotators": ["rgb", "distance_to_image_plane", "camera_params"],
              "vary": ["camera pose (wide distance range)", "scene layout", "surface materials (shiny/dark)"]},
    "pose_6dof": {"writer": "PoseWriter (isaacsim.replicator.writers)",
                  "annotators": ["rgb", "bounding_box_3d", "camera_params"],
                  "vary": ["full 3D object rotation", "camera pose around the object", "lighting", "distractors"]},
    "people": {"writer": "IRABasicWriter (Actor SDG, YAML config)",
               "annotators": ["rgb", "camera_params", "object_info_bounding_box_2d_tight",
                              "(optional) agent_info_skeleton_data"],
               "vary": ["number of characters + routines", "camera height / look-down angle / focal length",
                        "seed per run", "lighting"]},
}


def sdg_design(goal: str, object_size_m: float | None = None, resolution: list[int] | None = None,
               focal_length_mm: float | None = None, horizontal_aperture_mm: float | None = None,
               renderer: str = "RealTimePathTracing", gpu_gb: float = 6.0) -> dict[str, Any]:
    """Read-only expert plan for an SDG dataset from your GOAL: detection_2d, segmentation, depth, pose_6dof or
    people. Says which writer + annotators, what to randomize (most important first), the camera distance band
    that keeps your object a useful size in pixels (from object_size_m, resolution and the lens), rt_subframes for
    the renderer (NVIDIA), resolution/GPU advice, and a staged plan: pilot -> check -> scale -> test on real data."""
    if goal not in _GOALS:
        return {"ok": False, "error": f"goal must be one of {', '.join(_GOALS)}"}
    spec = _GOALS[goal]
    width, height = (resolution or [1280, 720])[:2]
    if not (16 <= width <= 8192 and 16 <= height <= 8192):
        return {"ok": False, "error": "resolution must be [width, height] in pixels"}
    focal = float(focal_length_mm or USD_FOCAL_MM)
    aperture = float(horizontal_aperture_mm or USD_APERTURE_MM)
    plan: dict[str, Any] = {"ok": True, "read_only": True, "goal": goal,
                            "track": "actor" if goal == "people" else "replicator",
                            "writer": spec["writer"], "annotators": spec["annotators"],
                            "randomize_in_this_order": spec["vary"]}
    if object_size_m:
        # pinhole camera: pixels = focal / aperture * width * size / distance
        k = focal / aperture * width * float(object_size_m)
        near, far = k / (0.6 * width), k / SMALL_PX
        plan["camera_distance_m"] = {
            "nearest": round(near, 2), "farthest": round(far, 2),
            "why": f"Keeps a {object_size_m} m object between {SMALL_PX} px and 60% of the {width} px image width "
                   f"with a {focal:g} mm lens on a {aperture:g} mm sensor (pinhole maths).",
            "tip": "Randomize the camera distance inside this band so the model sees the object at many sizes."}
    path_traced = "path" in renderer.lower() and "realtime" not in renderer.lower()
    plan["rt_subframes"] = {"value": "16-32" if path_traced else "4-8",
                            "source": "NVIDIA (Isaac 6.1 data-collection skill): 4-8 for RTX real-time + DLSS "
                                      "Quality, 16-32 for path tracing or heavy texture streaming."}
    advice = []
    if min(width, height) < 600:
        advice.append("Below ~600x600 set DLSS to Quality (rtx/post/dlss/execMode = 2) to avoid edge artifacts "
                      "(NVIDIA).")
    if gpu_gb <= 8 and width * height > 1920 * 1080:
        advice.append(f"{gpu_gb:g} GB GPU: stay at or below 1280x720 and 1-2 cameras for a pilot.")
    plan["render_advice"] = advice
    plan["stages"] = [
        "1 Pilot: 20-50 frames, one randomizer at a time; open some images yourself.",
        "2 sdg_dataset_quality on the pilot: fix every 'high' finding before going on.",
        "3 Scale to the size the task needs (rule of thumb: 1,000+ varied instances per class for detection).",
        "4 Keep 10-20% for validation; if you have ANY real photos, test on them: that measures the sim-to-real gap.",
        "5 Same seed = same dataset (rep.set_global_seed); record the seed with the data.",
    ]
    plan["typical_mistakes"] = [
        "Randomizing everything at once: when something breaks you can't tell which randomizer did it.",
        "Only synthetic validation: looks great, fails on real photos (domain gap).",
        "Objects far too small or always the same size in the image (see camera_distance_m).",
    ]
    plan["next"] = (f"sdg_map(track='{plan['track']}', step=1) to learn it step by step, or "
                    "sdg_where_am_i on your scene to see where you stand.")
    return plan


# ------------------------------------------------------------------------------------------------ cameras vs labels


def camera_coverage(stage: Any, cameras: list[str], tagged: dict[str, list[str]], resolution_width: int = 1280,
                    max_objects: int = 300) -> dict[str, Any]:
    """For each labelled class: which of the scene's cameras see it (bounding box inside the view) and roughly how
    many pixels wide it appears there (pinhole estimate at the given resolution width)."""
    from pxr import Gf, Usd, UsdGeom

    time_code = Usd.TimeCode.Default()
    cache = UsdGeom.BBoxCache(time_code, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render], useExtentsHint=True)
    views = []
    for path in cameras[:8]:
        prim = stage.GetPrimAtPath(path)
        if not prim or not prim.IsA(UsdGeom.Camera):
            continue
        cam = UsdGeom.Camera(prim)
        gf_cam = cam.GetCamera(time_code)
        focal = float(cam.GetFocalLengthAttr().Get() or USD_FOCAL_MM)
        aperture = float(cam.GetHorizontalApertureAttr().Get() or USD_APERTURE_MM)
        views.append((path, gf_cam.frustum, focal / aperture * resolution_width))
    per_class: dict[str, Any] = {}
    findings = []
    checked = 0
    for cls, paths in tagged.items():
        seen_by, sizes = set(), []
        for path in paths:
            if checked >= max_objects:
                break
            checked += 1
            prim = stage.GetPrimAtPath(path)
            box = cache.ComputeWorldBound(prim)
            aligned = box.ComputeAlignedRange()
            if aligned.IsEmpty():
                continue
            centre = Gf.Vec3d(aligned.GetMidpoint())
            extent = aligned.GetSize()
            for cam_path, frustum, k in views:
                if frustum.Intersects(box):
                    distance = (centre - frustum.GetPosition()).GetLength()
                    seen_by.add(cam_path)
                    sizes.append(k * max(extent[0], extent[1], extent[2]) / max(distance, 1e-6))
        per_class[cls] = {"objects": len(paths), "seen_by_cameras": sorted(seen_by),
                          "approx_px_wide": round(statistics.median(sizes)) if sizes else None}
        if views and not seen_by:
            findings.append(_finding(
                "high", f"No camera sees any '{cls}' object.",
                "Those labels never reach the dataset: zero boxes for this class.",
                "Aim a camera at them (or, for Actor SDG, let aim_at_targets place cameras)."))
        elif sizes and statistics.median(sizes) < TINY_PX:
            findings.append(_finding(
                "medium", f"'{cls}' appears only about {round(statistics.median(sizes))} px wide at "
                          f"{resolution_width} px resolution.",
                "Too small to learn from (rule of thumb: aim for 32 px or more).",
                "Move/zoom the camera (longer focal length) or raise the resolution; sdg_design gives a distance band."))
    return {"cameras_checked": [v[0] for v in views], "resolution_width_assumed": resolution_width,
            "classes": per_class, "findings": findings,
            "note": "Bounding-box test from the saved camera poses (not pixel-exact; walls are not considered). "
                    "Actor SDG cameras created from the YAML at run time are not in the file yet."}
