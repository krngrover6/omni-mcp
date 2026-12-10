"""NVIDIA course "Getting Started With Isaac Sim" (6.2), Module 4 (synthetic data): T26 + T27.

T26 course_models_status: which detector / policy files and evaluation sets the course needs are on disk
(SHA-256 against the course's own list) and how to get each one that is missing.
T27 course_dataset_check: reads the course's render output (render_first.py / generate.py: BasicWriter
bounding_box_2d_tight_*.npy + *_labels_*.json + *_prim_paths_*.json + params.jsonl) and COCO folders, and
adds the course's own checks: a ball placed in view that got no box (the unlabelled golf ball of lesson 02),
box sizes in the course's bins with the 16 px line, repeatability of two runs with the same seed
(diff_labels.py), and layout leakage between train and val (split.py).

Everything here is read-only and pure Python (numpy is used when present, else a small .npy reader).
"""
from __future__ import annotations

import ast
import glob
import hashlib
import json
import math
import os
import struct
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
MICRODUCK = WORKSPACE / "microduck"
ISAAC_62 = WORKSPACE / "isaacsim-6.2.0"

# From the course's own pages (synthetic-data 00-before-you-start.md, "Verify the checksums").
DETECTORS = {
    "duck_ball_person.onnx": "7d2c83e475a2019a91f97faf9902d1b3326f85d74612365ec61c75dcf9858681",
    "duck_ball_person_randomized_lighting.onnx": "0518af1680762ebb3d6000780c4f47f97b0c9994b951e96e5b62456f3a85cd3a",
    "duck_ball_person_fixed_lighting.onnx": "e8c6346ba7f9c7940753f68086b7cd1c51e4053cd8246e5d642ad63449c5fc09",
    "duck_ball_person_matched_grain.onnx": "d1fb77b765a663903cce406ec1fc59585e479bc2425adb4e97fdc5cada355565",
    "duck_ball_person_random_grain.onnx": "4978351d3272cd85e1ff9efc65aadd2f0e3f409e24092f37db12ae230213e62a",
}
COCO_DETECTOR = "rtdetr_v2_r18_coco.onnx"          # made by export_coco_detector.py, ~81 MB
POLICIES = ("duck_walk.onnx", "kick_right.onnx")    # sil/policies/, each with a .sha256 file
EVAL_SETS = {
    "held_out": "nothing changed: the conditions are inside the training ranges",
    "dim_warm": "dim warm light only",
    "dim_new_floors_blur": "dim warm light, unseen floors and motion blur (the 'shifted' set)",
}
LFS_POINTER_MAX = 1024        # an un-fetched Git LFS file is a ~130-byte text pointer
SIZE_BINS = ((0, 16, "<16 px"), (16, 32, "16-32 px"), (32, 64, "32-64 px"), (64, 10 ** 9, ">=64 px"))
TINY_PX = 16                  # the course: below 16 px a box is unreliable


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _file_state(path: Path, sha: str | None) -> dict:
    if not path.is_file():
        return {"state": "missing"}
    size = path.stat().st_size
    if size <= LFS_POINTER_MAX and path.read_bytes()[:40].startswith(b"version https://git-lfs"):
        return {"state": "lfs_pointer", "bytes": size}
    out = {"state": "present", "mb": round(size / 1e6, 1)}
    if sha:
        out["state"] = "ok" if _sha256(path) == sha else "checksum_mismatch"
    return out


def _isaac_packages(isaac: Path) -> dict:
    """Which export packages Isaac 6.2's Python has (folders only: nothing is imported or run)."""
    site = isaac / "kit" / "python" / "Lib" / "site-packages"
    return {name: (site / name).is_dir() for name in ("torch", "transformers", "onnx", "onnxruntime")}


def course_models_status(microduck: str | None = None) -> dict:
    """T26, read-only: the course's model files, evaluation sets and policies, and how to get the missing ones."""
    root = Path(os.path.expanduser(microduck)) if microduck else MICRODUCK
    sdg, sil = root / "synthetic-data", root / "sil"
    rows = []
    for name, sha in DETECTORS.items():
        rows.append({"file": f"synthetic-data/models/{name}", "kind": "detector",
                     **_file_state(sdg / "models" / name, sha)})
    rows.append({"file": f"synthetic-data/models/{COCO_DETECTOR}", "kind": "detector (you export it)",
                 **_file_state(sdg / "models" / COCO_DETECTOR, None)})
    for name in POLICIES:
        sha_file = sil / "policies" / (name + ".sha256")
        sha = sha_file.read_text().split()[0] if sha_file.is_file() else None
        rows.append({"file": f"sil/policies/{name}", "kind": "walking/kick policy",
                     **_file_state(sil / "policies" / name, sha)})
    for name, what in EVAL_SETS.items():
        folder = sdg / "datasets" / name
        images = len(list((folder / "images").glob("*"))) if (folder / "images").is_dir() else 0
        rows.append({"file": f"synthetic-data/datasets/{name}", "kind": "evaluation set", "what": what,
                     "state": "present" if images else "missing", "images": images})
    pkgs = _isaac_packages(ISAAC_62)
    have = sum(r["state"] in ("ok", "present") for r in rows)
    ways = {
        "detectors + evaluation sets": ("NOT in NVIDIA's repo yet: its README says the pre-trained ONNX checkpoints "
                                        "and pre-rendered evaluation sets come in a follow-up update. Watch "
                                        "isaac-sim/Getting-Started-With-Isaac-Sim, then git lfs pull."),
        "train them yourself": ("synthetic-data/training/ has the configs: train the ball/person detectors on the "
                                "RTX 5070 Ti PC (needs a few thousand rendered frames first, lesson 03-04)."),
        COCO_DETECTOR: ("export_coco_detector.py (needs torch + transformers + onnx; Isaac 6.2's Python has "
                        + ", ".join(k for k, v in pkgs.items() if v) + "; "
                        + (", ".join(k for k, v in pkgs.items() if not v) or "nothing") + " missing). "
                        "Downloads the RT-DETR weights from Hugging Face (ask first), writes ~81 MB."),
        "policies": ("duck_walk.onnx / kick_right.onnx: NOT in the repo; NVIDIA has not published a Microduck "
                     "training task (Isaac Lab 3.0 has none), so only NVIDIA's update can supply them."),
    }
    blocked = [r["file"] for r in rows if r["state"] not in ("ok", "present")]
    return {"ok": True, "present": have, "total": len(rows), "files": rows, "isaac_6_2_packages": pkgs,
            "how_to_get": ways,
            "blocked_lessons": ("SDG 05, 06, 07, O5, O6 (detector scoring) and SIL 03, 06, 07, 08, O1 (policies) "
                                "need the missing files; SDG 00-04 (render, label, randomize, coverage, split) "
                                "work without them.") if blocked else "",
            "plain": f"{have} of {len(rows)} course model files / evaluation sets are on disk."}


# ---------------------------------------------------------------- reading the course's render output
def _read_npy(path: Path) -> list[dict]:
    """Rows of a structured .npy as dicts. numpy when available, else the .npy format read by hand."""
    try:
        import numpy as np
        arr = np.load(path)
        return [{k: (v.item() if hasattr(v, "item") else v) for k, v in zip(arr.dtype.names, row)} for row in arr]
    except ImportError:
        pass
    data = path.read_bytes()
    if data[:6] != b"\x93NUMPY":
        raise ValueError(f"{path.name} is not a .npy file")
    major = data[6]
    hlen = struct.unpack("<H", data[8:10])[0] if major == 1 else struct.unpack("<I", data[8:12])[0]
    start = 10 if major == 1 else 12
    header = ast.literal_eval(data[start:start + hlen].decode("latin1"))
    descr, (count,) = header["descr"], header["shape"] or (0,)
    codes = {"<i4": "i", "<u4": "I", "<f4": "f", "<f8": "d", "<i8": "q", "<u8": "Q", "|u1": "B", "|i1": "b"}
    fmt = "<" + "".join(codes[t] for _, t in descr)
    size, off = struct.calcsize(fmt), start + hlen
    names = [n for n, _ in descr]
    return [dict(zip(names, struct.unpack_from(fmt, data, off + i * size))) for i in range(count)]


def read_course_run(folder: str) -> dict:
    """A BasicWriter folder -> {tag: [{prim, cls, box}]} plus params.jsonl records (by frame number)."""
    root = Path(os.path.expanduser(folder))
    frames: dict[str, list[dict]] = {}
    for npy in sorted(root.glob("bounding_box_2d_tight_[0-9]*.npy")):
        tag = npy.stem.rsplit("_", 1)[1]
        labels = json.loads((root / f"bounding_box_2d_tight_labels_{tag}.json").read_text())
        paths = json.loads((root / f"bounding_box_2d_tight_prim_paths_{tag}.json").read_text())
        boxes = []
        for row, prim in zip(_read_npy(npy), paths):
            cls = labels.get(str(int(row["semanticId"])), {}).get("class", "?")
            boxes.append({"prim": prim, "cls": cls,
                          "box": [int(row["x_min"]), int(row["y_min"]), int(row["x_max"]), int(row["y_max"])],
                          "occlusion": round(float(row.get("occlusionRatio", -1)), 3)})
        frames[tag] = boxes
    params = {}
    pfile = root / "params.jsonl"
    if pfile.is_file():
        for line in pfile.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                params[int(rec.get("frame", len(params)))] = rec
    return {"folder": str(root), "frames": frames, "params": params}


def _owner(prim: str, placed: str) -> bool:
    return prim == placed or prim.startswith(placed.rstrip("/") + "/")


def expected_px(diameter_m: float, dist_m: float, width_px: int, hfov_deg: float) -> float:
    """Pinhole size of a ball: focal length in pixels x diameter / distance."""
    fx = width_px / (2 * math.tan(math.radians(hfov_deg) / 2))
    return fx * diameter_m / max(dist_m, 1e-6)


def unlabelled_in_view(run: dict, min_px: float = TINY_PX) -> list[dict]:
    """Balls params.jsonl says were placed in view, big enough to see, that got no box (lesson 02's golf ball)."""
    misses: dict[str, dict] = {}
    for tag, boxes in run["frames"].items():
        rec = run["params"].get(int(tag))
        if not rec:
            continue
        for ball in rec.get("balls", []):
            px = expected_px(ball["diameter_m"], ball["dist_m"], rec.get("width", 640), rec.get("hfov_deg", 90))
            if px < min_px or any(_owner(b["prim"], ball["prim"]) for b in boxes):
                continue
            m = misses.setdefault(ball["prim"], {"prim": ball["prim"], "frames": [], "expected_px": []})
            m["frames"].append(int(tag))
            m["expected_px"].append(round(px, 1))
    placed: dict[str, int] = {}
    for rec in run["params"].values():
        for ball in rec.get("balls", []):
            placed[ball["prim"]] = placed.get(ball["prim"], 0) + 1
    out = []
    for m in misses.values():
        boxed = sum(any(_owner(b["prim"], m["prim"]) for b in boxes) for boxes in run["frames"].values())
        out.append({**m, "placed_in": placed.get(m["prim"], 0), "missing_in": len(m["frames"]), "boxed_in": boxed,
                    "likely": ("NO LABEL: it never gets a box in any frame (add SemanticsLabelsAPI class = ball; "
                               "render_first.py --label-golf)") if boxed == 0 else
                              "sometimes no box: probably behind something (occluded) in those frames"})
    return sorted(out, key=lambda m: -m["missing_in"])


def size_bins(widths: list[int]) -> dict:
    return {label: sum(lo <= w < hi for w in widths) for lo, hi, label in SIZE_BINS}


def diff_runs(run_a: dict, run_b: dict, tol: int = 1) -> dict:
    """diff_labels.py: same seed -> same objects, same boxes (+- tol px) in every frame."""
    diffs, tags = [], sorted(set(run_a["frames"]) | set(run_b["frames"]))
    for tag in tags:
        a = {b["prim"]: b["box"] for b in run_a["frames"].get(tag, [])}
        b = {x["prim"]: x["box"] for x in run_b["frames"].get(tag, [])}
        for prim in sorted(set(a) | set(b)):
            if prim not in a or prim not in b:
                diffs.append({"frame": int(tag), "prim": prim, "only_in": "A" if prim in a else "B"})
            elif max(abs(p - q) for p, q in zip(a[prim], b[prim])) > tol:
                diffs.append({"frame": int(tag), "prim": prim, "moved_px": max(abs(p - q) for p, q in zip(a[prim], b[prim]))})
    bad = len({d["frame"] for d in diffs})
    moved = [d for d in diffs if "moved_px" in d]
    one_side = {}
    for d in diffs:
        if "only_in" in d:
            one_side.setdefault(d["prim"], set()).add(d["only_in"])
    if not diffs:
        verdict = "REPEATABLE: same seed, same labels"
    elif not moved and all(len(s) == 1 for s in one_side.values()):
        verdict = ("SAME LAYOUTS, different labelling: every other box matches; "
                   + ", ".join(f"{p} has boxes only in run {next(iter(s))}" for p, s in one_side.items())
                   + " (e.g. --label-golf in one run only)")
    else:
        verdict = (f"{bad} of {len(tags)} frames differ: something is not seeded "
                   "(or --hide visibility gave stale labels)")
    return {"frames": len(tags), "frames_different": bad, "differences": diffs[:20], "verdict": verdict}


# ---------------------------------------------------------------- COCO (to_coco.py / split.py output)
def _coco(folder: str) -> dict:
    p = Path(os.path.expanduser(folder))
    return json.loads((p if p.suffix == ".json" else p / "annotations.json").read_text())


def _layout(info: dict, img: dict) -> str:
    """split.py's layout key: (seed, frame); older sets use info.args.seed and the image id."""
    if img.get("layout"):
        return str(img["layout"])
    seed = img.get("seed", (info.get("args") or {}).get("seed", "?"))
    return f"{seed}:{img.get('frame', img['id'])}"


def leakage(train: str, val: str) -> dict:
    a, b = _coco(train), _coco(val)
    la = {_layout(a.get("info", {}), i) for i in a["images"]}
    lb = {_layout(b.get("info", {}), i) for i in b["images"]}
    shared = sorted(la & lb)
    return {"train_layouts": len(la), "val_layouts": len(lb), "shared": len(shared), "examples": shared[:5],
            "verdict": "OK: no layout in both train and val" if not shared else
                       f"LEAK: {len(shared)} layouts in both (split by frame?): val scores will be too good. "
                       "Split by layout: split.py --by layout"}


def coco_summary(folder: str) -> dict:
    d = _coco(folder)
    cats = {c["id"]: c["name"] for c in d.get("categories", [])}
    per: dict[str, list[int]] = {}
    for ann in d.get("annotations", []):
        per.setdefault(cats.get(ann["category_id"], "?"), []).append(int(round(ann["bbox"][2])))
    return {"images": len(d.get("images", [])), "boxes": sum(len(v) for v in per.values()),
            "per_class": {k: {"boxes": len(v), "size_bins": size_bins(v)} for k, v in sorted(per.items())}}


# ---------------------------------------------------------------- the tool
def course_dataset_check(run: str, run_b: str | None = None, train: str | None = None, val: str | None = None,
                         tol_px: int = 1) -> dict:
    """T27, read-only. run = a render folder (BasicWriter + params.jsonl) or a COCO folder."""
    path = Path(os.path.expanduser(run))
    if not path.exists():
        return {"ok": False, "error": f"Not found: {path}"}
    out: dict = {"ok": True, "run": str(path), "findings": []}
    if (path / "annotations.json").is_file() or path.suffix == ".json":
        out["format"] = "coco"
        out.update(coco_summary(run))
    else:
        data = read_course_run(run)
        if not data["frames"]:
            return {"ok": False, "error": f"No bounding_box_2d_tight_*.npy in {path}: is the render finished?"}
        out["format"] = "basicwriter"
        out["frames"] = len(data["frames"])
        per: dict[str, list[int]] = {}
        for boxes in data["frames"].values():
            for b in boxes:
                per.setdefault(b["cls"], []).append(b["box"][2] - b["box"][0])
        out["per_class"] = {k: {"boxes": len(v), "size_bins": size_bins(v),
                                "median_width_px": sorted(v)[len(v) // 2]} for k, v in sorted(per.items())}
        out["empty_frames"] = sum(not b for b in data["frames"].values())
        missing = unlabelled_in_view(data)
        out["unlabelled_in_view"] = missing
        for m in missing:
            out["findings"].append({"code": "visible_without_box", "severity": "error" if "NO LABEL" in m["likely"]
                                    else "info", "what": f"{m['prim']} was placed in view in {m['placed_in']} frames, "
                                    f"{m['missing_in']} of them big enough to see (>= {TINY_PX} px), and has a box in "
                                    f"{m['boxed_in']}", "fix": m["likely"]})
        if not data["params"]:
            out["findings"].append({"code": "no_params", "severity": "info",
                                    "what": "no params.jsonl: cannot tell which objects were placed in view"})
        if run_b:
            out["repeatability"] = diff_runs(data, read_course_run(run_b), tol_px)
    for cls, info in (out.get("per_class") or {}).items():
        tiny = info["size_bins"]["<16 px"]
        if tiny and tiny / info["boxes"] > 0.2:
            out["findings"].append({"code": "many_tiny_boxes", "severity": "warning",
                                    "what": f"{tiny} of {info['boxes']} '{cls}' boxes are under 16 px",
                                    "fix": "the course's line: below 16 px a box is unreliable; render closer "
                                           "(--ball-distance) or at a higher resolution"})
    if train and val:
        out["leakage"] = leakage(train, val)
        if out["leakage"]["shared"]:
            out["findings"].append({"code": "layout_leakage", "severity": "error", "what": out["leakage"]["verdict"]})
    errors = sum(f["severity"] == "error" for f in out["findings"])
    out["plain"] = (f"{out.get('frames', out.get('images'))} frames, "
                    + ", ".join(f"{k}: {v['boxes']} boxes" for k, v in (out.get("per_class") or {}).items())
                    + (f"; {errors} problem(s)" if errors else "; no problems found"))
    return out
