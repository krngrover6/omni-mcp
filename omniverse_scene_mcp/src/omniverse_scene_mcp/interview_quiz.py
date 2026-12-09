"""interview_quiz: BMW / Mercedes interview questions made from the user's OWN projects.

Advice from a Mercedes-Benz Omniverse interviewer (2026-11-07): show real projects and explain them. Each question
here comes from something the user really built or debugged (facts from CLAUDE_PRO_START.md section 5, checked live
with this MCP), with the key points a strong answer names. interview_quiz gives questions only; interview_answer
gives the model answer + key points, so the user can answer out loud first and then compare.
"""
from __future__ import annotations

import random
from typing import Any

QUESTIONS: list[dict[str, Any]] = [
    {"id": "nova-1", "project": "nova", "q": "You converted a CAD robot (Nova Carter, Onshape JT) to USD. Where did "
     "you put your changes, and why not in the converted file?",
     "points": ["nova_master.usd = exact converter output, never edited (Composer even marks it dirty on open)",
                "changes live in a sublayer nova_mat.usda: sparse overs (17 prim specs vs 2,256 prims)",
                "re-converting the CAD replaces the master without losing the overrides"],
     "answer": "The converted file nova_master.usd stays an exact copy of the CAD export. My scene nova_opt.usda "
               "payloads it and has a sublayer nova_mat.usda as the authoring layer, so every material or transform "
               "change is a small over (17 specs against 2,256 prims). If engineering sends a new CAD version I "
               "convert again and my overrides still apply."},
    {"id": "nova-2", "project": "nova", "q": "Dropping a material on a part of the Nova gave an 'instance proxies' "
     "error. What does it mean and how did you fix it?",
     "points": ["the converter made 212 instances: their children are instance proxies, read-only",
                "quick fix: untick Instanceable on that prim (it becomes unique, costs memory)",
                "better fix: bind on the instance prim itself (the instanceable top); the parts have their own "
                "bindings, so that binding needs strength strongerThanDescendants"],
     "answer": "The JT converter instanced repeated parts (212 instances). Prims under an instance are proxies of "
               "a shared prototype, so you cannot author on them. I unticked Instanceable on the side panel "
               "(it becomes its own copy) and painted it; the cleaner fix keeps the instance and binds the material "
               "on the instance's top prim with binding strength strongerThanDescendants, because each part already has its "
               "own binding."},
    {"id": "nova-3", "project": "nova", "q": "Composer created Carpaint_03 when you dropped the same red paint twice. "
     "Why does that matter in a big scene and how do you clean it?",
     "points": ["each drag from the browser makes a NEW material prim, even for the same MDL",
                "duplicates cost memory/shader compiles and confuse look changes",
                "rebind parts to one material (Carpaint_02), then delete the copy; material_dedupe finds exact copies"],
     "answer": "Dragging from the Materials browser always creates a new material, so I ended up with Carpaint_03 "
               "as an exact copy of Carpaint_02. In a factory with thousands of parts that means extra shaders and "
               "two places to change one look. I reassign the parts to Carpaint_02 and delete the copy; a dedupe "
               "check finds exact copies automatically."},
    {"id": "nova-4", "project": "nova", "q": "What did Scene Optimizer do to the Nova, and why did you not keep it?",
     "points": ["merge preset: de-instanced all 212 instances, merged meshes by spatial clustering into 101 meshes",
                "it also merged Composer's own ground plane",
                "Ctrl+Z could not undo it: reopened without saving; materials must be done on the UN-optimized asset"],
     "answer": "With the merge preset it de-instanced the 212 instances and merged by spatial clustering into 101 "
               "meshes, even Composer's ground. It was not undoable with Ctrl+Z, so I reopened without saving. "
               "Optimization is a last step on a copy: you lose part names and per-part materials once merged."},
    {"id": "factory-1", "project": "factory", "q": "In the Assembling Digital Twins course, the machines came in "
     "metres and the factory in centimetres. What happened when you dragged them in, and what did you check?",
     "points": ["Metrics Assembler adds a scale op xformOp:scale:unitsResolve on drop (m into mm = 1000)",
                "a wrong label (file says m but numbers are mm) makes the machine 1000x too big: ~1.7 km",
                "check real size = number x metersPerUnit; set unitsResolve to 1 where the label was wrong"],
     "answer": "Composer's Metrics Assembler adds xformOp:scale:unitsResolve when the dropped file's metersPerUnit "
               "differs from the stage's: 1000 for m into mm. Some course machines were labelled metres but "
               "modelled in millimetres, so they came in 1000x too big. I checked the real height (about 2 m per "
               "machine) and set unitsResolve to 1 on those."},
    {"id": "factory-2", "project": "factory", "q": "Why did your material override sublayer not change the "
     "machine's colour, and what worked instead?",
     "points": ["the original bindings were in the ROOT layer of N_02: root beats any sublayer (LIVERPS, local)",
                "a wrapper file that payloads N_02 + material overs in the wrapper's own layer wins",
                "asset file untouched"],
     "answer": "The machine's material bindings were authored in its root layer, and inside a layer stack the root "
               "is stronger than every sublayer, so my MaterialOverride.usd sublayer lost. A wrapper asset "
               "(N_02_Steel.usd) that payloads the machine and rebinds in its own root layer wins, and the "
               "original asset stays untouched. Short version: root beats sublayer, local beats payload."},
    {"id": "factory-3", "project": "factory", "q": "56 identical fence pieces: what did you change and how did you "
     "prove it helped?",
     "points": ["ticked instanceable on the 56 MetalFencing_A2 references (overs in FactoryProps.usd)",
                "1 prototype shared by 56 instances",
                "prims 30,918 -> 30,694 (56 x 4 inner prims no longer duplicated)"],
     "answer": "Each fence was a reference to the same file, so I made them instanceable with overs in "
               "FactoryProps.usd. USD then built one prototype shared by all 56 instances: the stage went from "
               "30,918 to 30,694 prims, and memory/load scale with unique content, not with copies."},
    {"id": "factory-4", "project": "factory", "q": "How did you organise who edits what in the factory scene?",
     "points": ["Factory.usd root with sublayers FactoryProps.usd and ProductionLines.usd",
                "the pen (authoring layer) picks where edits go; waypoints landed in FactoryProps.usd",
                "line placed as a reference of CL6_Line_My.usd, props collected locally with relative paths"],
     "answer": "Factory.usd is a thin root with two sublayers, FactoryProps.usd for props and ProductionLines.usd "
               "for the lines, so two people can work without clobbering each other. Composer writes into the "
               "authoring layer, which is how my saved waypoints ended up in FactoryProps.usd. Assets were "
               "collected next to the project with relative paths so it opens on any machine."},
    {"id": "factory-5", "project": "factory", "q": "How would you attach production data like a line ID or a "
     "capacity to a USD prim?",
     "points": ["custom attributes on the line prim: ProductionLine_ID (string), Capacity_UnitsPerHour (int)",
                "pick the right type: first saved 450 as a string, fixed to int",
                "namespaced names (bmw:line:id) keep them apart from schema attributes; assetInfo for identity"],
     "answer": "I added custom attributes to /World of CL6_Line_My.usd: ProductionLine_ID as a string and "
               "Capacity_UnitsPerHour as an int (I first saved 450 as a string and had to fix the type, numbers "
               "must be numeric to compute with). In a pipeline I would namespace them, like bmw:line:capacity."},
    {"id": "toyota-1", "project": "toyota", "q": "Your WASD car in Isaac Sim pulled to the left. How did you find "
     "and fix the cause?",
     "points": ["measured drift with a straight-drive test: 7.1 cm per metre, 12.3 deg turn",
                "wheel pairs were ~12 mm off the body centre and the body had no centre of mass set",
                "set centerOfMass (1.2, 40, 0) in BODY axes (Y-up import): drift 1.3 cm/m, 3.6 deg"],
     "answer": "I measured it: driving straight it pulled left 7.1 cm per metre. A symmetry check showed the wheel "
               "pairs about 12 mm off the body centre and no centre of mass on the 1500 kg body. The body was a "
               "Y-up Sketchfab import, so centerOfMass is in its local axes: (1.2, 40, 0) put it over the wheels' "
               "middle and the drift fell to 1.3 cm/m."},
    {"id": "toyota-2", "project": "toyota", "q": "How is steering built on your car's front wheels?",
     "points": ["a knuckle body per front wheel with a revolute steer joint about Z, limits +-35 deg",
                "angular position drive stiffness 10000 / damping 1000; +angle = left",
                "step response: 20 deg in 0.22 s, no overshoot"],
     "answer": "Each front wheel hangs on a knuckle (10 kg) joined to the car by a revolute joint about the up axis "
               "with +-35 degree limits and a position drive (stiffness 10000, damping 1000). The wheel spins on "
               "its own hinge on the knuckle. I tested the drive: a 20 degree step settles in 0.22 s with no "
               "overshoot."},
    {"id": "core-1", "project": "core", "q": "Explain LIVERPS with one example from your own work.",
     "points": ["Local, Inherits, Variants, rElocates, References, Payloads, Specializes = strength order",
                "local = root + all its sublayers",
                "example: the N_02 root binding beat my sublayer; a wrapper's local opinion beat the payload"],
     "answer": "LIVERPS is the order in which composition arcs win: Local (the layer stack: root and its "
               "sublayers), Inherits, Variants, rElocates, References, Payloads, Specializes. In the factory course "
               "my material over in a weak sublayer lost to the machine's own root layer, and an over in a wrapper "
               "file (local) won over the payloaded machine."},
    {"id": "core-2", "project": "core", "q": "Reference vs payload vs sublayer: which did you use where?",
     "points": ["sublayer: same namespace, team/department split (FactoryProps, nova_mat)",
                "reference: put a file under a prim I choose (pallet, line into the factory)",
                "payload: like a reference but can be unloaded (machines, Nova master) for big data"],
     "answer": "Sublayers stack whole files in the same namespace: nova_mat.usda over the Nova, FactoryProps.usd in "
               "the factory. References place another file's defaultPrim under a prim I pick, like the production "
               "line in the factory. Payloads are references you can unload, so I used them for the heavy machines "
               "and the CAD master."},
]

PROJECTS = sorted({q["project"] for q in QUESTIONS})


def interview_quiz(project: str = "", count: Any = 3, seed: Any = None) -> dict[str, Any]:
    """Interview questions from your OWN projects (nova, factory, toyota, core). Answer out loud first, then call
    interview_answer(id) for the model answer and the key points a strong answer names. Read-only."""
    try:
        count = max(1, min(int(count), len(QUESTIONS)))
    except (TypeError, ValueError):
        return {"ok": False, "error": "count must be a number"}
    pool = [q for q in QUESTIONS if not project or q["project"] == project]
    if not pool:
        return {"ok": False, "error": f"project must be one of {', '.join(PROJECTS)} (or empty for all)"}
    picked = random.Random(seed).sample(pool, min(count, len(pool)))
    return {"ok": True, "read_only": True, "questions": [{"id": q["id"], "project": q["project"], "question": q["q"]}
                                                         for q in picked],
            "how": "Say your answer out loud in 3-4 sentences with real numbers, then interview_answer(id) to compare.",
            "projects": PROJECTS}


def interview_answer(id: str) -> dict[str, Any]:  # noqa: A002 - MCP argument name
    """The model answer and key points for one interview_quiz question. Read-only."""
    for q in QUESTIONS:
        if q["id"] == id:
            return {"ok": True, "read_only": True, "id": id, "question": q["q"], "key_points": q["points"],
                    "model_answer": q["answer"],
                    "tip": "A strong answer names the problem, the number you measured, the fix and the result."}
    return {"ok": False, "error": f"unknown id {id!r}: use an id from interview_quiz"}


_STOP = {"with", "that", "this", "from", "into", "they", "their", "there", "which", "about", "would", "could",
         "after", "before", "where", "while", "every", "other", "than", "then", "them", "were", "your", "have",
         "only", "also", "more", "most", "same", "does", "when", "what", "because"}


def _tokens(text: str) -> tuple[set[str], set[str]]:
    import re

    low = text.lower().replace(",", "")
    numbers = set(re.findall(r"\d+(?:\.\d+)?", low))
    words = set()
    for w in re.findall(r"[a-z_][a-z_]{3,}", low):
        if w in _STOP:
            continue
        w = _SAME.get(w, w).rstrip("s")
        words.add(w[:6])  # crude stem: converted / converter, instances / instanced
    return words, numbers


# Seen live 2026-12-09: "kept nova_master untouched" missed "never edited". Same idea, other words.
_SAME = {"untouched": "edited", "unchanged": "edited", "original": "edited", "pristine": "edited",
         "overrides": "overs", "override": "overs", "shared": "share", "faster": "speed", "slower": "speed"}


def interview_answer_check(id: str, answer: str) -> dict[str, Any]:  # noqa: A002 - MCP argument name
    """Compare YOUR answer (typed or dictated) with the key points of one interview_quiz question: which points you
    covered, which you missed, and whether you used real numbers. A word-overlap check, not a judge: read the model
    answer after. Read-only."""
    q = next((q for q in QUESTIONS if q["id"] == id), None)
    if q is None:
        return {"ok": False, "error": f"unknown id {id!r}: use an id from interview_quiz"}
    if not isinstance(answer, str) or len(answer.split()) < 5:
        return {"ok": False, "error": "answer must be a few sentences (say it out loud, then type it)"}
    said_words, said_numbers = _tokens(answer)
    covered, missed = [], []
    for point in q["points"]:
        words, numbers = _tokens(point)
        hit_words = len(words & said_words) / max(1, len(words))
        hit_number = bool(numbers & said_numbers)
        (covered if hit_words >= 0.25 or (hit_number and hit_words >= 0.2) else missed).append(point)
    used_numbers = sorted(said_numbers & set().union(*(_tokens(p)[1] for p in q["points"]), _tokens(q["answer"])[1]))
    score = len(covered)
    verdict = ("strong" if score == len(q["points"]) and used_numbers else
               "good" if score >= len(q["points"]) - 1 else "add more")
    return {"ok": True, "read_only": True, "id": id, "covered": covered, "missed": missed,
            "score": f"{score}/{len(q['points'])}", "real_numbers_used": used_numbers, "verdict": verdict,
            "tip": ("Name the numbers you measured: interviewers remember them." if not used_numbers else
                    "Good: you backed it with real numbers.") + " Then compare with interview_answer(id)."}
