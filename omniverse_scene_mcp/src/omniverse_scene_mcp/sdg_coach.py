"""SDG coach: learn and apply Synthetic Data Generation (SDG) step by step without getting lost.

Why (2026-12-02): the user started Actor SDG in Isaac 6.1 (isaacsim-study/my_wander.yaml: 5 wandering workers in a
warehouse) but the config had no cameras and no writer, so it could never save a single picture, and nothing said so.
SDG has many moving parts (labels, cameras, render products, randomizers, annotators, writers, orchestrator); this
module gives a map with "you are here", checks the user's real scene / config / output against it and says the next
step.

Facts come from the installed Isaac Sim 6.1 itself (checked 2026-12-02), not from memory:
  - omni.replicator.core 1.13.36: scripts/create.py (camera, render_product), randomizer.py (scatter_2d, rotation,
    color, materials), trigger.py (on_frame, on_time), orchestrator.py (run, step, wait_until_complete),
    writers_default/basicwriter.py (BasicWriter flags), annotators_default.py.
  - Isaac 6.1 skills/data-collection-sim/SKILL.md (NVIDIA's own rules: LabelsAPI, rt_subframes, DLSS, the 6-point
    validation checklist: non-black RGB mean > 30, boxes with area, no NaN depth, ...).
  - isaacsim.replicator.agent.core 1.7.9: data/config_schema/*.json (the official Actor SDG config schema, validated
    here exactly like its configuration/config_loader.py does) and data/sample_configs/full_pipeline.yaml.
  - isaacsim.core.experimental.utils semantics.add_labels (UsdSemantics.LabelsAPI) vs the old SemanticsAPI.

Everything here is read-only except sdg_actor_config_check(write_completed=True, dry_run=False), which writes a NEW
file next to the user's YAML and never overwrites one.
"""

from __future__ import annotations

import array
import ast
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[3]
ISAAC_DIRS = ("isaacsim-6.1.0", "isaacsim-6.0.1") if os.name == "nt" else ("isaacsim-6.2.0", "isaacsim-6.1.0")  # Linux PC: 6.2 only
MAX_SCAN = 200000
DARK_MEAN = 30  # NVIDIA's checklist: RGB images are non-black (mean RGB > 30)
MAX_NPY_BYTES = 64 * 1024 * 1024


# ------------------------------------------------------------------------------------------------ the map

_REPLICATOR = [
    {"title": "What SDG is", "picture": (
        "A robot photo studio: it takes thousands of photos of a 3D scene and, for every photo, also writes the "
        "answer sheet (where each object is, its outline, how far away it is). A camera in the real world can't "
        "write the answers; the simulator knows them for free."),
     "words": {"dataset": "the folder of photos + answer sheets a neural network learns from",
               "ground truth": "the answer sheet for one photo (boxes, masks, depth)",
               "annotator": "a helper that draws one kind of answer (e.g. 2D boxes) for every photo",
               "writer": "the secretary who saves photos and answers to files on disk",
               "randomization": "changing the set between photos (positions, colours, lights) so the network "
                                "learns what matters, not one fixed look"},
     "do": ["Read the 9 steps of this map once (sdg_map with no step).",
            "Decide: Replicator SDG (objects, e.g. boxes on a shelf) or Actor SDG (people walking, CCTV cameras).",
            "Plan like an expert from your goal: sdg_design(goal='detection_2d', object_size_m=...) gives the "
            "writer, what to randomize first, the camera distance band and a pilot-first plan."],
     "check": "none: this step is ideas only",
     "traps": ["SDG is not 'taking screenshots': without labels the answer sheets are empty."],
     "say_back": "In one sentence: what does an annotator do, and what does a writer do?"},
    {"title": "The scene", "picture": "The studio set. Isaac works in metres with Z up; lights are the studio lamps.",
     "words": {"stage": "the open 3D scene", "dome light": "a sky that lights everything from all sides"},
     "do": ["Open or build the scene (sdg_where_am_i checks it).",
            "Make sure there is at least one light (no light = black photos).",
            "Look at it with viewport_look."],
     "check": "sdg_where_am_i (lights, units, up axis)",
     "traps": ["No light: every RGB frame is black (NVIDIA's troubleshooting table, first row).",
               "Scene in cm or Y up: positions and randomization ranges come out 100x off or sideways."],
     "say_back": "Why does SDG need lights even though the answer sheets don't?"},
    {"title": "Labels (semantics)", "picture": (
        "Name tags at a party. Only guests wearing a tag get a box or an outline on the answer sheet; everyone "
        "without a tag is background."),
     "words": {"semantic label": "the name tag, e.g. class = 'pallet'",
               "LabelsAPI": "the Isaac 6 way to store a tag (attribute semantics:labels:class)",
               "old SemanticsAPI": "the older tag format some NVIDIA assets still carry; upgrade it",
               "taxonomy": "the kind of tag, usually 'class'"},
     "do": ["semantic_audit: which objects have tags, which geometry has none.",
            "semantic_labels: add class tags (preview first).",
            "Tag the object's top Xform: children inherit the tag."],
     "check": "sdg_where_am_i (labels part) or semantic_audit",
     "traps": ["Unlabelled object = no box, no mask (it is simply background).",
               "Old SemanticsAPI tags on downloaded assets: upgrade them to LabelsAPI "
               "(isaacsim.core.experimental.utils.semantics.upgrade_prim_semantics_to_labels).",
               "Two different classes on one object (parent and child) confuse the dataset."],
     "say_back": "What happens on the answer sheet to an object that has no label?"},
    {"title": "Camera and render product", "picture": (
        "The camera is the eye; the render product is the photo paper in it, with a fixed size (resolution). "
        "Replicator captures from render products, not from the viewport."),
     "words": {"render product": "camera + resolution = one stream of photos (rep.create.render_product)",
               "resolution": "photo size in pixels, e.g. 1280 x 720"},
     "do": ["Create your own camera (not the viewport's /OmniverseKit_Persp).",
            "Python: rp = rep.create.render_product(camera_path, (1280, 720))."],
     "check": "sdg_where_am_i (cameras part)",
     "traps": ["Using the viewport camera: you move the view and the dataset changes with it.",
               "Below ~600x600 NVIDIA recommends DLSS Quality (rtx/post/dlss/execMode = 2) to avoid edge artifacts."],
     "say_back": "What two things make up a render product?"},
    {"title": "Randomizers", "picture": "The stagehand who moves, turns and repaints things between two photos.",
     "words": {"randomizer": "a rule like 'put the boxes anywhere on this table' (rep.randomizer.scatter_2d)",
               "trigger": "when the stagehand acts: every frame (rep.trigger.on_frame) or each step you call",
               "seed": "the starting number of the dice: same seed = same dataset again"},
     "do": ["Start with ONE randomizer (e.g. rotation), check the photos, then add the next.",
            "sdg_plan(randomize=...) builds a safe randomized job (changes go to the session layer and are put "
            "back afterwards)."],
     "check": "sdg_dataset_quality reports frames that are identical (randomization not working)",
     "traps": ["Identical frames: the randomizer never ran (no trigger, or wrong prim paths).",
               "Too wild randomization (floating objects, impossible colours) teaches unrealistic things.",
               "Forgetting the seed: you can never make the same dataset again (rep.set_global_seed)."],
     "say_back": "Why do we randomize at all?"},
    {"title": "Annotators and the writer", "picture": (
        "Choose which answers you want written (boxes? outlines? depth?) and who writes them (BasicWriter = "
        "plain files; COCO/KITTI writers = formats training code expects)."),
     "words": {"rgb": "the photo", "bounding_box_2d_tight": "the smallest rectangle around each visible object",
               "semantic_segmentation": "every pixel coloured by class", "distance_to_image_plane": "depth",
               "instance_segmentation": "every object gets its own colour, even two of the same class",
               "camera_params": "the camera's lens and position, for 3D work"},
     "do": ["writer = rep.writers.get('BasicWriter'); writer.initialize(output_dir=..., rgb=True, "
            "bounding_box_2d_tight=True); writer.attach(rp)",
            "sdg_map(topic='annotators') explains every output."],
     "check": "sdg_dataset_quality after the run",
     "traps": ["Boxes and masks only exist for LABELLED objects (step 3).",
               "Asking for everything: huge files and slow; start with rgb + one answer type."],
     "say_back": "Which annotator would you pick to train a detector that draws rectangles?"},
    {"title": "Run (capture)", "picture": "Press the shutter N times: render, randomize, write, repeat.",
     "words": {"orchestrator": "the conductor that runs the capture (rep.orchestrator.step / run)",
               "rt_subframes": "render the same frame several times so it settles (less ghosting, sharp textures)"},
     "do": ["Small test first: 3-5 frames (sdg_start with the plan from sdg_plan; sdg_status to follow it).",
            "Python: for i in range(n): rep.orchestrator.step(rt_subframes=4); then "
            "rep.orchestrator.wait_until_complete()"],
     "check": "sdg_status, then sdg_dataset_quality",
     "traps": ["Not waiting for the end (wait_until_complete): the last files are missing or cut.",
               "Ghosting / blurry objects after big moves: raise rt_subframes (4-8 real-time, 16-32 path tracing).",
               "Static scene: step with delta_time=0.0 so physics and the timeline do not move between photos."],
     "say_back": "What does rt_subframes fix?"},
    {"title": "Check the data", "picture": "Mark the homework before handing it in: is every photo usable?",
     "words": {"checklist": "NVIDIA's 6 checks: frame count, non-black RGB, annotations per frame, labels "
                            "present, boxes with area, no NaN depth"},
     "do": ["sdg_dataset_quality(directory=...): NVIDIA's checklist on your folder.",
            "dataset_check: every file complete and readable.",
            "Open 2-3 rgb PNGs yourself and compare with their boxes."],
     "check": "sdg_dataset_quality",
     "traps": ["Black photos (mean < 30): lights off or render mode wrong.",
               "Boxes with zero area / no boxes: object not labelled or hidden behind something.",
               "NaN in depth: pixels that see the empty sky; fine for sky, bad on objects."],
     "say_back": "Name two of NVIDIA's six dataset checks."},
    {"title": "Use the data", "picture": "Hand the folder to a training program.",
     "words": {"COCO / KITTI": "common dataset formats; Replicator has CocoWriter and KittiWriter"},
     "do": ["Toy example: sdg_train_colour_model trains a tiny colour classifier on your folder.",
            "Real training (e.g. a detector) reads COCO/KITTI; pick that writer in step 6."],
     "check": "a model that works on photos it never saw (that's the real test)",
     "traps": ["Training and testing on the same photos tells you nothing."],
     "say_back": "Why test the model on photos it never saw?"},
]

_ACTOR = [
    {"title": "What Actor SDG is", "picture": (
        "A theatre play recorded by CCTV: actors (3D people) walk by small scripts (routines: wander, patrol), "
        "cameras on the ceiling film them, and a secretary writes photos + answer sheets (where each person is)."),
     "words": {"actor / character": "an animated 3D person", "routine": "what a character does: wander, patrol, idle",
               "NavMesh": "the floor map of where people may walk",
               "config (YAML)": "one text file that describes the whole play"},
     "do": ["Your file: isaacsim-study/my_wander.yaml (5 wandering workers).",
            "sdg_actor_config_check(path=...) tells you what is there and what is missing."],
     "check": "sdg_actor_config_check",
     "traps": ["A config with people but no cameras and no writer runs fine and saves NOTHING."],
     "say_back": "What are the three parts every Actor SDG play needs (who, filmed by what, written by whom)?"},
    {"title": "The config file", "picture": "The play's script on paper; Isaac reads it and builds everything.",
     "words": {"environment": "the set (a warehouse USD)", "character": "the actors + routines",
               "sensor": "the cameras", "replicator": "the writer(s)", "seed": "same seed = same play again",
               "simulation_duration": "how many seconds the play runs"},
     "do": ["sdg_actor_config_check checks it against NVIDIA's own schema (the same rules Isaac uses)."],
     "check": "sdg_actor_config_check",
     "traps": ["Indentation is meaning in YAML: two spaces too few moves a setting into another section.",
               "Version line must match the extension (1.7.0 here)."],
     "say_back": "Which section holds the cameras, and which one holds the writer?"},
    {"title": "Environment", "picture": "The stage the actors walk on.",
     "words": {"base_stage_asset_path": "the warehouse file; 'Isaac/...' means inside NVIDIA's asset library"},
     "do": ["Point it at a local file (faster, works offline) or an 'Isaac/...' library path."],
     "check": "sdg_actor_config_check (path exists?)",
     "traps": ["No NavMesh on the floor: characters cannot find walkable ground.",
               "Path typo: the stage never loads."],
     "say_back": "What does the NavMesh tell the actors?"},
    {"title": "Characters and routines", "picture": "Casting: how many actors, which wardrobe folder, what they do.",
     "words": {"group": "a set of identical-behaving characters", "num": "how many in the group",
               "wander": "walk to random points, idle, repeat"},
     "do": ["Start small (3-5 people) on a 6 GB GPU."],
     "check": "sdg_actor_config_check (asset folders exist?)",
     "traps": ["motion_library_path on an https/s3 address needs internet every run.",
               "Too many characters: slow or out of GPU memory on a laptop."],
     "say_back": "What does 'num: 5' mean in a character group?"},
    {"title": "Sensors (cameras)", "picture": "Where the CCTV cameras hang and where they look.",
     "words": {"aim_at_targets": "place cameras automatically so they look at the people",
               "height_range / look_down_angle_range": "how high and how steeply they hang"},
     "do": ["Add a sensor group (sdg_actor_config_check suggests one taken from NVIDIA's full_pipeline sample)."],
     "check": "sdg_actor_config_check",
     "traps": ["No sensor section = no cameras = no data."],
     "say_back": "Without a sensor section, what does the run save?"},
    {"title": "Writer", "picture": "The secretary: which answers to write, and from which frame on.",
     "words": {"IRABasicWriter": "the Actor SDG writer (like BasicWriter, with per-person info)",
               "semantic_filter_predicate": "which tagged things count, e.g. class:character|robot;id:*",
               "start_frame": "skip the first frames while people are still appearing"},
     "do": ["Add replicator > writers > IRABasicWriter with rgb + camera_params + 2D boxes, and an output_dir."],
     "check": "sdg_actor_config_check",
     "traps": ["No output_dir: you won't know where the files went.",
               "start_frame 0: first photos show people popping in."],
     "say_back": "Why skip the first frames?"},
    {"title": "Run", "picture": "Raise the curtain: load the YAML in Isaac's Actor SDG window and start.",
     "words": {"Actor SDG window": "the UI of isaacsim.replicator.agent.ui"},
     "do": ["Find the window's exact menu in YOUR app: ui_targets(query='actor').",
            "Load the YAML, set it up, start; keep the first run short (10-20 s)."],
     "check": "files appearing in output_dir",
     "traps": ["Changing the scene by hand after loading the config: the next load rebuilds it from the YAML."],
     "say_back": "Why keep the first run short?"},
    {"title": "Check the data", "picture": "Same homework check as Replicator SDG.",
     "words": {},
     "do": ["sdg_dataset_quality(directory=<output_dir>)."],
     "check": "sdg_dataset_quality",
     "traps": ["Boxes only for people: other objects need their own labels."],
     "say_back": "What would black photos tell you?"},
]

_TOPICS = {
    "annotators": {
        "rgb": "The photo itself (RGBA, 8-bit).",
        "bounding_box_2d_tight": "Smallest rectangle around the VISIBLE part of each labelled object.",
        "bounding_box_2d_loose": "Rectangle around the WHOLE object, even hidden parts.",
        "bounding_box_3d": "A 3D box around each labelled object, in world coordinates.",
        "semantic_segmentation": "Every pixel coloured by class (all pallets the same colour).",
        "instance_segmentation": "Every object its own colour (pallet 1 vs pallet 2).",
        "instance_id_segmentation": "Like instance segmentation, per prim id, also unlabelled objects.",
        "distance_to_image_plane": "Depth: distance from the camera's flat image plane (float metres).",
        "distance_to_camera": "Depth measured from the camera's centre point (a ray length).",
        "normals": "Which way each surface faces, per pixel.",
        "motion_vectors": "How far each pixel moved since the previous frame.",
        "occlusion": "How much of each object is hidden (0 = fully visible).",
        "camera_params": "Lens, resolution and camera pose for each frame.",
        "pointcloud": "3D points of what the camera sees.",
        "skeleton_data": "Joint positions of animated characters (people).",
    },
    "writers": {
        "BasicWriter": "Plain files: rgb_0000.png, bounding_box_2d_tight_0000.npy + _labels_0000.json, ...",
        "CocoWriter": "COCO format (instance boxes/masks) that many detectors read.",
        "KittiWriter": "KITTI format (driving datasets).",
        "PoseWriter": "Isaac: 6-DoF object poses (isaacsim.replicator.writers).",
        "IRABasicWriter": "Actor SDG: BasicWriter plus per-person information.",
        "CosmosWriter": "Video clips per modality for NVIDIA Cosmos.",
    },
}

_TRACKS = {"replicator": _REPLICATOR, "actor": _ACTOR}


def sdg_map(track: str = "replicator", step: int | None = None, topic: str | None = None) -> dict[str, Any]:
    """Read-only SDG (synthetic data generation) learning map for Isaac Sim 6.1, one idea at a time. No step: the
    whole route with one line per step. step=N: that step only (everyday picture, new words, what to do, which
    MCP tool checks it, traps, a say-back question). track='replicator' (objects, Replicator scripts) or 'actor'
    (people walking, YAML config). topic='annotators' / 'writers' / 'traps' explains those."""
    if topic is not None:
        if topic == "traps":
            traps = [{"track": name, "step": i + 1, "title": s["title"], "trap": t}
                     for name, steps in _TRACKS.items() for i, s in enumerate(steps) for t in s["traps"]]
            return {"ok": True, "read_only": True, "topic": "traps", "traps": traps}
        if topic not in _TOPICS:
            return {"ok": False, "error": f"topic must be one of annotators, writers, traps, not {topic!r}"}
        return {"ok": True, "read_only": True, "topic": topic, "explained": _TOPICS[topic]}
    if track not in _TRACKS:
        return {"ok": False, "error": "track must be 'replicator' (objects) or 'actor' (people walking)"}
    steps = _TRACKS[track]
    if step is None:
        return {"ok": True, "read_only": True, "track": track,
                "route": [{"step": i + 1, "title": s["title"], "in_one_line": s["picture"].split(". ")[0]}
                          for i, s in enumerate(steps)],
                "how_to_use": f"sdg_map(track='{track}', step=1) opens step 1. sdg_where_am_i (scene) or "
                              "sdg_actor_config_check (YAML) tells you which step you are at.",
                "other_track": "actor" if track == "replicator" else "replicator"}
    if isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= len(steps):
        return {"ok": False, "error": f"step must be 1-{len(steps)} for track {track!r}"}
    data = dict(steps[step - 1])
    return {"ok": True, "read_only": True, "track": track, "step": step, "of": len(steps), **data,
            "next": (f"sdg_map(track='{track}', step={step + 1}): {steps[step]['title']}" if step < len(steps)
                     else "End of the route: run it on your own scene/config.")}


# ------------------------------------------------------------------------------------------------ where am I


def sdg_where_am_i(stage: Any, max_prims: int = 50000, resolution_width: int = 1280) -> dict[str, Any]:
    """Read-only: check the open (or saved) scene against the SDG route and say which step you are at and what
    to do next: lights, units/up axis, cameras, semantic labels (new LabelsAPI vs old SemanticsAPI, unlabelled
    geometry), Replicator graph / render products, and for Actor SDG characters + NavMesh. Expert part: which
    camera sees each labelled class and about how many pixels wide it appears (at resolution_width)."""
    from pxr import Usd, UsdGeom, UsdLux

    try:
        from pxr import UsdSemantics
    except ImportError:  # pragma: no cover - very old USD
        UsdSemantics = None
    up = str(UsdGeom.GetStageUpAxis(stage))
    mpu = float(UsdGeom.GetStageMetersPerUnit(stage))
    lights, cameras, labelled, old_labels, gprims, unlabelled = [], [], {}, [], 0, []
    replicator, render_products, characters, navmesh = [], [], [], []
    tagged_paths: set[str] = set()
    tagged_by_class: dict[str, list[str]] = {}
    scanned = 0
    for prim in Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)):
        scanned += 1
        if scanned > max_prims:
            break
        path = str(prim.GetPath())
        type_name = prim.GetTypeName()
        if prim.HasAPI(UsdLux.LightAPI) or type_name.endswith("Light"):
            lights.append(path)
        if prim.IsA(UsdGeom.Camera) and not prim.GetName().startswith("OmniverseKit_"):
            cameras.append(path)
        if type_name == "RenderProduct" and "OmniverseKit" not in path:
            render_products.append(path)
        if "Replicator" in path or "SDGPipeline" in path:
            if path.count("/") <= 2:
                replicator.append(path)
        if type_name == "SkelRoot":
            characters.append(path)
        if "NavMesh" in type_name or "NavMesh" in prim.GetName():
            navmesh.append(path)
        schemas = list(prim.GetAppliedSchemas())
        listed = prim.GetMetadata("apiSchemas")  # also names schemas this USD build doesn't know (old SemanticsAPI)
        if listed:
            schemas += [str(name) for name in listed.ApplyOperations([])]
        if any(s.startswith("SemanticsAPI:") for s in schemas):
            old_labels.append(path)
        if UsdSemantics is not None and any(s.startswith("SemanticsLabelsAPI:") for s in schemas):
            classes = UsdSemantics.LabelsAPI.Get(prim, "class").GetLabelsAttr().Get() or []
            for label in classes:
                labelled[label] = labelled.get(label, 0) + 1
                tagged_by_class.setdefault(label, []).append(path)
            tagged_paths.add(path)
        if prim.IsA(UsdGeom.Gprim) and not prim.IsInstanceProxy():
            gprims += 1
            if not any(path == t or path.startswith(t + "/") for t in tagged_paths):
                unlabelled.append(path)
    complete = scanned <= max_prims
    steps = []

    def add(step: int, name: str, ok: bool | None, said: str, fix: str = "") -> None:
        row = {"step": step, "part": name, "status": "ok" if ok else ("missing" if ok is False else "info"),
               "found": said}
        if fix and not ok:
            row["do_next"] = fix
        steps.append(row)

    add(2, "lights", bool(lights), f"{len(lights)} light(s)" + (f", e.g. {lights[0]}" if lights else ""),
        "Add a Dome Light (Create > Light > Dome Light): without light every RGB frame is black.")
    units_ok = up == "Z" and abs(mpu - 1.0) < 1e-9
    add(2, "units", units_ok if characters or units_ok else None, f"up axis {up}, {mpu:g} m per unit",
        "Isaac expects Z up and metres; randomization ranges are in scene units, so check them.")
    add(4, "cameras", bool(cameras), f"{len(cameras)} own camera(s)" + (f": {', '.join(cameras[:4])}" if cameras else ""),
        "Create a camera of your own (Create > Camera); the viewport camera moves when you look around.")
    label_text = (f"{sum(labelled.values())} tagged prim(s), classes {dict(sorted(labelled.items())[:12])}"
                  if labelled else "no LabelsAPI tags")
    add(3, "labels", bool(labelled), label_text,
        "Tag what you want in the answer sheets: semantic_labels (preview first) or rep.modify.semantics.")
    if old_labels:
        # Seen live 2026-12-02: NVIDIA's warehouse carries 496 old tags on beams/racks. They only matter when those
        # objects should be in the answer sheets, so this is a warning, not the next step.
        steps.append({"step": 3, "part": "old-style labels", "status": "warning",
                      "found": f"{len(old_labels)} prim(s) with the OLD SemanticsAPI, e.g. {old_labels[0]}",
                      "do_next": "Only if you want these objects in your data: upgrade them to LabelsAPI "
                                 "(isaacsim.core.experimental.utils.semantics.upgrade_prim_semantics_to_labels); "
                                 "Isaac 6 tools read LabelsAPI."})
    if gprims:
        add(3, "unlabelled geometry", None, f"{len(unlabelled)} of {gprims} geometry prim(s) have no tag (they will be "
            "background)" + (f", e.g. {unlabelled[0]}" if unlabelled else ""))
    add(4, "render products / Replicator graph", None,
        (f"{len(render_products)} render product(s), Replicator prims {replicator[:3]}" if render_products or replicator
         else "none saved in the scene (normal: Replicator usually builds them when the script runs)"))
    track = "actor" if characters or navmesh else "replicator"
    if track == "actor":
        add(4, "characters", bool(characters), f"{len(characters)} character(s) (SkelRoot)")
        add(3, "NavMesh", bool(navmesh), f"{len(navmesh)} NavMesh prim(s)",
            "Characters need a NavMesh (walkable floor map) to move.")
        # Same checks, Actor route numbers: scene/lights -> 3 Environment, labels -> 4, cameras -> 5 Sensors.
        actor_step = {"lights": 3, "units": 3, "NavMesh": 3, "labels": 4, "old-style labels": 4,
                      "unlabelled geometry": 4, "characters": 4, "cameras": 5,
                      "render products / Replicator graph": 6}
        for row in steps:
            row["step"] = actor_step.get(row["part"], row["step"])
    missing = [row for row in steps if row["status"] == "missing"]
    missing.sort(key=lambda row: row["step"])
    if missing:
        first = missing[0]
        verdict = f"You are at step {first['step']} ({first['part']}): {first['do_next']}"
    else:
        verdict = ("The scene is ready to capture: next is step 5/6 (randomizers + writer). Plan a 3-frame test "
                   "with sdg_plan." if track == "replicator" else
                   "The scene has people, NavMesh, cameras, lights and labels: check the YAML with "
                   "sdg_actor_config_check, then run a short test.")
    result = {"ok": True, "read_only": True, "track_guess": track, "checks": steps, "verdict": verdict,
              "scanned_prims": min(scanned, max_prims), "complete": complete,
              "map": f"sdg_map(track='{track}') shows the whole route; step=N explains one step."}
    if cameras and tagged_by_class:
        from .sdg_expert import camera_coverage

        coverage = camera_coverage(stage, cameras, tagged_by_class, resolution_width=resolution_width)
        result["camera_coverage"] = coverage
        if track == "actor":
            # Actor SDG builds its own cameras from the YAML at run time (sensor groups), so the saved cameras
            # don't decide what gets recorded: inform, never block (seen live on actor_sdg_warehouse.usd).
            for finding in coverage["findings"]:
                finding["severity"] = "info"
                finding["fix"] += " (Actor SDG: the YAML's sensor groups create the recording cameras at run time.)"
        result["expert_findings"] = coverage["findings"]
        if not missing and any(f["severity"] == "high" for f in coverage["findings"]):
            first = next(f for f in coverage["findings"] if f["severity"] == "high")
            result["verdict"] = f"Almost ready, but: {first['what']} {first['fix']}"
    return result


# ------------------------------------------------------------------------------------------------ Actor SDG config


def _isaac_root() -> Path | None:
    for name in ISAAC_DIRS:
        root = WORKSPACE / name
        if (root / "extscache").is_dir():
            return root
    return None


def _agent_dir(root: Path) -> Path | None:
    found = sorted(root.glob("extscache/isaacsim.replicator.agent.core-*"))
    return found[-1] if found else None


def _isaac_libs() -> tuple[Any, Any, Path] | str:
    """yaml + jsonschema as shipped INSIDE the Isaac install (the router's Python has neither)."""
    root = _isaac_root()
    agent = _agent_dir(root) if root else None
    if root is None or agent is None:
        return "Isaac Sim 6.x with isaacsim.replicator.agent.core was not found next to the workspace."
    for extra in (agent / "pip_prebundle", root / "exts" / "omni.pip.compute" / "pip_prebundle"):
        if extra.is_dir() and str(extra) not in sys.path:
            sys.path.append(str(extra))  # appended: the router's own packages always win
    try:
        import jsonschema
        import yaml
    except ImportError as exc:
        return f"Could not load Isaac's bundled yaml/jsonschema: {exc}"
    return yaml, jsonschema, agent / "data" / "config_schema"


def _strip_ids(node: Any) -> None:
    if isinstance(node, dict):
        node.pop("$id", None)
        for value in node.values():
            _strip_ids(value)
    elif isinstance(node, list):
        for item in node:
            _strip_ids(item)


def _rewrite_fragments(node: Any, uri: str) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#"):
            node["$ref"] = uri + ref
        for value in node.values():
            _rewrite_fragments(value, uri)
    elif isinstance(node, list):
        for item in node:
            _rewrite_fragments(item, uri)


def _validator(jsonschema: Any, schema_dir: Path) -> Any:
    """Exactly like isaacsim.replicator.agent.core configuration/config_loader.py: strip $id, resolve file refs."""
    from urllib.parse import unquote, urlparse
    from urllib.request import url2pathname

    def load(uri: str) -> Any:
        parsed = urlparse(uri)
        if parsed.scheme not in ("", "file"):
            raise ValueError("only local schema files are read")
        raw = f"//{parsed.netloc}{parsed.path}" if parsed.netloc else parsed.path
        text = url2pathname(raw) if parsed.scheme == "file" else unquote(parsed.path)
        if os.name == "nt" and len(text) >= 3 and text[0] in "/\\" and text[1].isalpha() and text[2] == ":":
            text = text[1:]
        path = Path(text)
        data = json.loads(path.read_text(encoding="utf-8"))
        _rewrite_fragments(data, path.resolve().as_uri())
        _strip_ids(data)
        return data

    schema = json.loads((schema_dir / "config_schema.json").read_text(encoding="utf-8"))
    _strip_ids(schema)
    resolver = jsonschema.RefResolver(base_uri=schema_dir.resolve().as_uri().rstrip("/") + "/", referrer=schema,
                                      handlers={"file": load})
    return jsonschema.Draft202012Validator(schema, resolver=resolver)


def _schema_errors(validator: Any, data: Any) -> list[dict[str, str]]:
    """Errors with the deepest real cause: a 'not valid under any of the given schemas' (oneOf/anyOf) is followed
    down to the closest alternative's own error, and pasted copies of the user's data are not repeated back."""
    shape_only = ("additionalProperties", "unevaluatedProperties", "required", "oneOf", "anyOf", "not", "const")

    def cause(errors: Any) -> Any:
        # The alternative that got furthest into the user's data is the one they meant; 'unexpected key' errors
        # come from the alternatives they did NOT mean (seen with num: -2 under a character group).
        return max(errors, key=lambda e: (len(list(e.absolute_path)), e.validator not in shape_only))

    rows = []
    for error in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.path])[:20]:
        deepest = error
        while deepest.context:
            deepest = cause(deepest.context)
        where = "/".join(str(p) for p in deepest.absolute_path) or "(top)"
        message = deepest.message
        if message.startswith(("{", "[")) and deepest.validator in ("oneOf", "anyOf", "additionalProperties",
                                                                    "required", "not"):
            message = f"does not match what this setting allows ({deepest.validator})"
        rows.append({"where": where, "problem": message[:240]})
    return rows


def _asset_roots() -> list[Path]:
    """Assets/Isaac/<X.Y> of the newest local asset pack (6.2 on the Linux PC, 6.1 on the laptop)."""
    from .kit_index import newest_folder
    pack = newest_folder(WORKSPACE, "isaacsim-assets-", "isaacsim-assets-6.1.0")
    version = ".".join(pack.rsplit("-", 1)[1].split(".")[:2])
    return [p for p in (WORKSPACE / pack / "Assets" / "Isaac" / version,) if p.is_dir()]


def _path_finding(label: str, value: Any, want_dir: bool) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    if value.startswith(("http://", "https://", "omniverse://", "s3://")):
        return f"{label} is online ({value[:80]}...): every run needs internet; a local copy is faster and offline-safe."
    if os.name != "nt" and re.match(r"^[A-Za-z]:[/\\\\]", value):
        return f"{label} not found on disk: {value} is a Windows path; on this PC use the Linux path of that file."
    candidate = Path(value)
    if candidate.is_absolute():
        exists = candidate.is_dir() if want_dir else candidate.is_file()
        return None if exists else f"{label} not found on disk: {value}"
    for root in _asset_roots():  # 'Isaac/...' = inside NVIDIA's asset library
        relative = value.split("Isaac/", 1)[1] if value.startswith("Isaac/") else value
        if (root / "Isaac" / relative).exists() or (root / relative).exists():
            return None
    return (f"{label} '{value}' is a library path: it works only when Isaac's asset root points at a library that "
            "has it (the local asset pack did not).")


def _suggestion(ira: dict[str, Any], yaml_path: Path) -> dict[str, Any]:
    """The user's own config plus the missing parts, taken from NVIDIA's sample_configs/full_pipeline.yaml (camera
    group made smaller for a 6 GB laptop GPU)."""
    import copy

    out = copy.deepcopy(ira)
    out.setdefault("simulation_duration", 20.0)
    if not (out.get("sensor") or {}).get("groups"):
        out["sensor"] = {"groups": {"ceiling_cameras": {"num": 2, "aim_at_targets": {
            "height_range": [7.0, 10.0], "look_down_angle_range": [30.0, 45.0],
            "focal_length_range": [10.0, 15.0], "distance_range": [5.0, 10.0]}}}}
    writers = (out.get("replicator") or {}).get("writers")
    if not writers:
        out.setdefault("replicator", {})["writers"] = {"IRABasicWriter": {
            "output_dir": str((yaml_path.parent / f"{yaml_path.stem}_output").as_posix()),
            "semantic_filter_predicate": "class:character|robot;id:*", "rgb": True, "camera_params": True,
            "object_info_bounding_box_2d_tight": True, "start_frame": 30}}
    return out


def sdg_actor_config_check(path: str, write_completed: bool = False, dry_run: bool = True) -> dict[str, Any]:
    """Check an Actor SDG YAML (isaacsim.replicator.agent) against NVIDIA's own schema from the installed Isaac 6.1
    (same rules Isaac applies when loading it) and against the SDG route: environment and asset paths exist,
    online paths, missing cameras (sensor) or writer (replicator) = nothing saved, output folder. Returns the
    completed config (yours + the missing parts from NVIDIA's full_pipeline sample), itself schema-checked.
    write_completed=True with dry_run=False writes it as a NEW file <name>.completed.yaml (never overwrites)."""
    libs = _isaac_libs()
    if isinstance(libs, str):
        return {"ok": False, "error": libs}
    yaml, jsonschema, schema_dir = libs
    source = Path(path) if isinstance(path, str) else None
    if source is None or not source.is_absolute():
        return {"ok": False, "error": "path must be an absolute path to a .yaml file"}
    if not source.is_file() or source.suffix.lower() not in (".yaml", ".yml"):
        return {"ok": False, "error": f"Not a YAML file: {path}"}
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - yaml.YAMLError, with line/column in its text
        return {"ok": False, "error": f"YAML could not be read (indentation or a missing ':'?): {exc}"[:600]}
    validator = _validator(jsonschema, schema_dir)
    errors = _schema_errors(validator, data)
    ira = (data or {}).get("isaacsim.replicator.agent") if isinstance(data, dict) else None
    findings: list[str] = []
    if not isinstance(ira, dict):
        return {"ok": True, "valid": False, "schema_errors": errors,
                "findings": ["The file must start with 'isaacsim.replicator.agent:' (everything indented below it)."]}
    env = ira.get("environment") or {}
    problem = _path_finding("environment.base_stage_asset_path", env.get("base_stage_asset_path"), False)
    if problem:
        findings.append(problem)
    character = ira.get("character") or {}
    problem = _path_finding("character.motion_library_path", character.get("motion_library_path"), False)
    if problem:
        findings.append(problem)
    people = 0
    for name, group in (character.get("groups") or {}).items():
        people += int(group.get("num") or 0) if isinstance(group, dict) else 0
        problem = _path_finding(f"character.groups.{name}.asset_path", (group or {}).get("asset_path"), True)
        if problem:
            findings.append(problem)
    cameras = sum(int((g or {}).get("num") or 0) for g in ((ira.get("sensor") or {}).get("groups") or {}).values())
    writers = (ira.get("replicator") or {}).get("writers") or {}
    if not cameras:
        findings.append("No cameras (no 'sensor' groups): the people walk, but nothing films them.")
    if not writers:
        findings.append("No writer (no 'replicator: writers:'): nothing is saved to disk. This config can't make data yet.")
    for name, settings in writers.items():
        if not isinstance(settings, dict):
            continue
        if not (settings.get("output_dir") or settings.get("backend") or settings.get("s3_bucket")):
            home = (Path.home() / "IRA_output").as_posix()
            findings.append(f"Writer {name} has no output_dir: Isaac then writes to {home} (its default). Set one "
                            "next to your project so you find the files.")
        if settings.get("semantic_types") and settings.get("semantic_filter_predicate"):
            findings.append(f"Writer {name} sets both semantic_types and semantic_filter_predicate: Isaac refuses "
                            "that (choose one).")
    if people > 8:
        findings.append(f"{people} characters: heavy for a 6 GB laptop GPU; try 3-5 first.")
    stage_step = 1
    if errors:
        stage_step = 2
    elif not cameras:
        stage_step = 5
    elif not writers:
        stage_step = 6
    else:
        stage_step = 7
    completed = _suggestion(ira, source)
    completed_doc = {"isaacsim.replicator.agent": completed}
    completed_errors = _schema_errors(validator, completed_doc)
    completed_text = yaml.safe_dump(completed_doc, sort_keys=False, default_flow_style=False)
    result: dict[str, Any] = {
        "ok": True, "read_only": not (write_completed and dry_run is False), "file": str(source),
        "valid": not errors, "schema_errors": errors, "checked_with": str(schema_dir),
        "summary": {"people": people, "cameras": cameras, "writers": list(writers),
                    "simulation_duration_s": ira.get("simulation_duration"), "seed": ira.get("seed")},
        "findings": findings, "you_are_at": f"Actor SDG step {stage_step}: sdg_map(track='actor', step={stage_step})",
        "completed_config": completed_text if completed_doc["isaacsim.replicator.agent"] != ira else None,
        "completed_config_valid": not completed_errors,
    }
    if completed_errors:
        result["completed_config_errors"] = completed_errors
    if write_completed:
        target = source.with_name(source.stem + ".completed.yaml")
        counter = 2
        while target.exists():
            target = source.with_name(f"{source.stem}.completed{counter}.yaml")
            counter += 1
        if dry_run is not False:
            result["would_write"] = str(target)
            result["note"] = "Preview: dry_run=False writes the completed config as this NEW file (yours stays as is)."
        elif completed_errors:
            result["error"] = "Not written: the completed config itself fails the schema (see completed_config_errors)."
        else:
            target.write_text(completed_text, encoding="utf-8")
            result.update(written=str(target), note="Written as a new file; your original YAML is unchanged.")
    return result


# ------------------------------------------------------------------------------------------------ dataset quality


def _npy(path: Path) -> tuple[list[int], Any, list[tuple[str, str]] | str] | None:
    """Small pure-Python NPY reader (no numpy, never unpickles): (shape, raw bytes, dtype descr) or None."""
    if path.stat().st_size > MAX_NPY_BYTES:
        return None
    data = path.read_bytes()
    if data[:6] != b"\x93NUMPY":
        return None
    major = data[6]
    size_bytes = 2 if major == 1 else 4
    length = int.from_bytes(data[8:8 + size_bytes], "little")
    start = 8 + size_bytes
    header = ast.literal_eval(data[start:start + length].decode("latin1"))
    if header.get("fortran_order"):
        return None
    return list(header["shape"]), data[start + length:], header["descr"]


def _float_values(raw: bytes, descr: str) -> array.array | None:
    if descr not in ("<f4", "<f8"):
        return None
    values = array.array("f" if descr == "<f4" else "d")
    values.frombytes(raw[: len(raw) - len(raw) % values.itemsize])
    return values


_STRUCT_CODES = {"<u1": "B", "<i1": "b", "<u2": "H", "<i2": "h", "<u4": "I", "<i4": "i", "<f4": "f", "<f8": "d",
                 "<u8": "Q", "<i8": "q", "|u1": "B", "|i1": "b"}


def _boxes(raw: bytes, descr: Any, count: int) -> list[dict[str, float]] | None:
    import struct

    if not isinstance(descr, list):
        return None
    names, codes = [], "<"
    for field in descr:
        code = _STRUCT_CODES.get(field[1]) if len(field) == 2 else None
        if code is None:
            return None
        names.append(field[0])
        codes += code
    size = struct.calcsize(codes)
    rows = []
    for i in range(min(count, 5000)):
        rows.append(dict(zip(names, struct.unpack_from(codes, raw, i * size))))
    return rows


def _rgb_stats(path: Path) -> tuple[float, tuple[float, ...]]:
    """(mean brightness 0-255, grey thumbnail for the near-duplicate test) from one decode of the PNG."""
    from .colour_model import read_png
    from .sdg_expert import thumbnail

    width, height, channels, pixels = read_png(path)
    step = max(1, (width * height) // 20000)  # sample about 20k pixels
    total, n = 0, 0
    for i in range(0, width * height, step):
        base = i * channels
        total += pixels[base] + pixels[base + 1] + pixels[base + 2]
        n += 3
    return total / max(n, 1), thumbnail(width, height, channels, pixels)


def sdg_dataset_quality(directory: str, sample_frames: int = 4) -> dict[str, Any]:
    """Read-only: NVIDIA's SDG validation checklist (Isaac 6.1 data-collection skill) on a dataset folder: frames
    per output type, RGB not black (mean > 30, sampled frames), identical frames (randomization not working),
    2D boxes with zero area / frames without boxes, NaN or infinite depth values, classes seen in the labels.
    Pure Python (PNG/NPY read without numpy); dataset_check covers file integrity."""
    root = Path(directory) if isinstance(directory, str) else None
    if root is None or not root.is_absolute() or not root.is_dir():
        return {"ok": False, "error": "directory must be an absolute path to a dataset folder"}
    sample = max(1, min(int(sample_frames), 12))
    files: dict[str, list[Path]] = {}
    scanned = 0
    for current, _dirs, names in os.walk(root):
        for name in names:
            scanned += 1
            if scanned > MAX_SCAN:
                break
            stem, ext = os.path.splitext(name)
            kind = stem.rstrip("0123456789").rstrip("_")
            if kind and stem[len(kind):].lstrip("_").isdigit():
                files.setdefault(f"{kind}{ext}", []).append(Path(current) / name)
    for paths in files.values():
        paths.sort()
    counts = {kind: len(paths) for kind, paths in sorted(files.items())}
    checks, findings = [], []
    rgb = files.get("rgb.png", [])
    if not rgb:
        findings.append("No rgb_NNNN.png files: the writer did not save photos (rgb=True?) or this is not the "
                        "writer's folder.")
    picks = [rgb[round(i * (len(rgb) - 1) / max(sample - 1, 1))] for i in range(min(sample, len(rgb)))] if rgb else []
    means, digests, hashes = [], {}, {}
    for path in dict.fromkeys(picks):
        try:
            mean, hashes[path.name] = _rgb_stats(path)
            mean = round(mean, 1)
        except (ValueError, OSError) as exc:
            checks.append({"frame": path.name, "rgb": f"unreadable: {exc}"[:200]})
            continue
        means.append(mean)
        if mean <= DARK_MEAN:
            findings.append(f"{path.name} is (nearly) black: mean {mean} <= {DARK_MEAN}. Lights? Render mode?")
    for path in rgb[:400]:
        digests.setdefault(hashlib.sha1(path.read_bytes()).hexdigest(), []).append(path.name)
    same = [names for names in digests.values() if len(names) > 1]
    if same:
        findings.append(f"{sum(len(n) for n in same)} RGB frames are byte-identical (e.g. {same[0][:3]}): the "
                        "randomization or camera did not change between them.")
    box_files = files.get("bounding_box_2d_tight.npy", []) + files.get("bounding_box_2d_loose.npy", [])
    empty_frames, zero_area, total_boxes = [], 0, 0
    for path in box_files[:200]:
        parsed = _npy(path)
        if not parsed:
            continue
        shape, raw, descr = parsed
        rows = _boxes(raw, descr, shape[0] if shape else 0) or []
        if not rows:
            empty_frames.append(path.name)
        for row in rows:
            total_boxes += 1
            if row.get("x_max", 1) <= row.get("x_min", 0) or row.get("y_max", 1) <= row.get("y_min", 0):
                zero_area += 1
    if box_files:
        if empty_frames:
            findings.append(f"{len(empty_frames)} box file(s) have no boxes (e.g. {empty_frames[0]}): nothing "
                            "labelled in view.")
        if zero_area:
            findings.append(f"{zero_area} of {total_boxes} box(es) have zero area.")
    bad_depth = []
    for kind in ("distance_to_image_plane.npy", "distance_to_camera.npy"):
        for path in files.get(kind, [])[:sample]:
            parsed = _npy(path)
            values = _float_values(parsed[1], parsed[2]) if parsed else None
            if values is None:
                continue
            nan = sum(1 for v in values if v != v)
            inf = sum(1 for v in values if v in (math.inf, -math.inf))
            if nan or inf:
                bad_depth.append({"frame": path.name, "nan": nan, "infinite": inf, "pixels": len(values)})
    if bad_depth:
        findings.append(f"Depth has NaN/infinite pixels in {len(bad_depth)} sampled frame(s): fine where the camera "
                        "sees empty sky, a problem on objects.")
    classes: dict[str, int] = {}
    for path in (files.get("bounding_box_2d_tight_labels.json", []) + files.get("semantic_segmentation_labels.json", []))[:200]:
        try:
            labels = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        for value in (labels.values() if isinstance(labels, dict) else []):
            name = value.get("class") if isinstance(value, dict) else value
            if isinstance(name, str):
                classes[name] = classes.get(name, 0) + 1
    frame_counts = {kind: n for kind, n in counts.items() if kind.endswith((".png", ".npy"))}
    uneven = len(set(frame_counts.values())) > 1
    if uneven:
        findings.append(f"Output types have different frame counts {frame_counts}: a run stopped early or an "
                        "annotator started later.")
    # Expert part: what decides whether the data TRAINS well (sdg_expert.py).
    from .sdg_expert import box_insights, frame_variety, png_size

    tight = files.get("bounding_box_2d_tight.npy", [])
    boxes_used = tight or files.get("bounding_box_2d_loose.npy", [])
    label_kind = "bounding_box_2d_tight_labels.json" if tight else "bounding_box_2d_loose_labels.json"
    label_map = {str(p.parent / p.name.replace("_labels", "").replace(".json", "")): p
                 for p in files.get(label_kind, [])}

    def read_boxes(path: Path) -> list[dict[str, Any]] | None:
        parsed = _npy(path)
        return None if not parsed else (_boxes(parsed[1], parsed[2], parsed[0][0] if parsed[0] else 0) or [])

    insights = box_insights(boxes_used[:500], label_map, png_size(rgb[0]) if rgb else None, read_boxes) \
        if boxes_used else None
    order = {"high": 0, "medium": 1, "info": 2}
    expert = sorted((insights["findings"] if insights else []) + frame_variety(hashes, means),
                    key=lambda f: order[f["severity"]])
    highs = [f for f in expert if f["severity"] == "high"]
    if findings:
        verdict = f"{len(findings)} problem(s): {findings[0]}"
    elif not rgb:
        verdict = "No photos found."
    elif highs:
        verdict = f"Passes NVIDIA's checklist, but fix this first: {highs[0]['what']} {highs[0]['fix']}"
    else:
        verdict = "Passes NVIDIA's checklist on the sampled frames" + (
            "; expert notes below are improvements, not blockers." if expert else ".")
    result = {"ok": True, "read_only": True, "directory": str(root), "files_per_type": counts,
              "rgb_frames": len(rgb), "sampled_rgb_means": means, "boxes_checked": total_boxes,
              "bad_depth": bad_depth[:10], "classes_seen": classes, "findings": findings, "checks": checks,
              "expert_findings": expert, "verdict": verdict,
              "also": "dataset_check verifies every file is complete and readable."}
    if insights:
        result["per_class"] = insights["classes"]
        result["objects_per_frame"] = insights["objects_per_frame"]
        result["box_centres_3x3"] = insights["image_grid_3x3"]
    return result
