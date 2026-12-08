"""exam_lab / exam_lab_check: tiny practice scenes for the exam objectives the user had not touched yet.

exam_readiness (2026-12-08) showed Content Aggregation 0/5 and Debugging 1/5. Each lab here is one small .usda file
(written into composer-study/exam_labs/, cm + Y up like the other practice scenes) with a story ("why is my ball
small?"), a prediction question to answer BEFORE touching anything, the task, Composer clicks where they exist, the
Python way (run in Script Editor, checked by the tests), and a checker that opens the SAVED file and says what is
right or still wrong, plus the exam takeaway.

Labs (blueprint objective in brackets):
  instancer_add_prototype [2.1]   instance_recolor [2.2]   instancer_hide [2.3]   make_instances [2.4]
  instance_block_property [2.5]   value_time_samples [6.2]   value_layer_strength [6.2]   xform_op_order [6.2]
  hidden_in_render [6.4]          units_mismatch [6.4]

exam_lab() with no lab lists them; exam_lab(lab) previews (nothing written); exam_lab(lab, dry_run=False) writes the
file(s) (an existing lab file is kept unless overwrite=True, which makes a .bak first). exam_lab_check(lab) reads the
saved file only: save in Composer (Ctrl+S) before checking.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

LAB_DIR_ENV = "OMNIVERSE_EXAM_LAB_DIR"

_HEADER = '#usda 1.0\n(\n    defaultPrim = "World"\n    metersPerUnit = {mpu}\n    upAxis = "Y"\n)\n\n'

_CRATES = _HEADER.format(mpu=0.01) + '''def Xform "World"
{
    def PointInstancer "Crates"
    {
        point3f[] positions = [(-150, 25, 0), (0, 25, 0), (150, 25, 0)]
        int[] protoIndices = [0, 1, 0]
        rel prototypes = [</World/Crates/Prototypes/Box>, </World/Crates/Prototypes/Ball>]

        def Scope "Prototypes"
        {
            def Cube "Box"
            {
                double size = 50
            }

            def Sphere "Ball"
            {
                double radius = 25
            }
        }
    }
}
'''


def _shelves(names: tuple[str, ...], instanceable: bool, prototype: str, board_extra: str = "") -> str:
    body = ""
    for index, name in enumerate(names):
        x = (index - (len(names) - 1) / 2) * 120
        meta = f"\n        instanceable = true" if instanceable else ""
        body += f'''    def Xform "{name}" (
        prepend references = </Prototypes/{prototype}>{meta}
    )
    {{
        double3 xformOp:translate = ({x:g}, 0, 0)
        uniform token[] xformOpOrder = ["xformOp:translate"]
    }}

'''
    return _HEADER.format(mpu=0.01) + 'def Xform "World"\n{\n' + body.rstrip() + "\n}\n\n" + f'''class "Prototypes"
{{
    def Xform "{prototype}"
    {{
        def Cube "Board"
        {{
            double size = 50{board_extra}
        }}
    }}
}}
'''


_BALL_TIME = _HEADER.format(mpu=0.01) + '''def Xform "World"
{
    def Sphere "Ball"
    {
        double radius = 50
        double radius.timeSamples = {
            0: 10,
        }
    }
}
'''

_DESIGNER = '''#usda 1.0
(
    metersPerUnit = 0.01
    upAxis = "Y"
)

def Xform "World"
{
    def Sphere "Ball"
    {
        double radius = 50
    }
}
'''

_STRENGTH_ROOT = '''#usda 1.0
(
    defaultPrim = "World"
    metersPerUnit = 0.01
    upAxis = "Y"
    subLayers = [
        @./value_layer_strength_designer.usda@
    ]
)

over "World"
{
    over "Ball"
    {
        double radius = 10
    }
}
'''

_CRATE_OP = _HEADER.format(mpu=0.01) + '''def Xform "World"
{
    def Cube "Crate"
    {
        double size = 50
        double3 xformOp:translate = (0, 100, 0)
    }
}
'''

_HIDDEN = _HEADER.format(mpu=0.01) + '''def Xform "World"
{
    def Xform "Robot"
    {
        token visibility = "invisible"

        def Cube "Body"
        {
            double size = 50
            token visibility = "inherited"
        }
    }

    def Cube "Helper"
    {
        double size = 30
        uniform token purpose = "guide"
        double3 xformOp:translate = (100, 0, 0)
        uniform token[] xformOpOrder = ["xformOp:translate"]
    }
}
'''

_CHAIR_CM = '''#usda 1.0
(
    defaultPrim = "Chair"
    metersPerUnit = 0.01
    upAxis = "Y"
)

def Xform "Chair" (
    kind = "component"
)
{
    def Cube "Seat"
    {
        double size = 100
    }
}
'''

_UNITS_ROOT = _HEADER.format(mpu=1) + '''def Xform "World"
{
    def Xform "Chair" (
        prepend references = @./units_mismatch_chair_cm.usda@
    )
    {
    }
}
'''


def _lab(objective: str, title: str, story: str, predict: str, answer: str, task: str, clicks: list[str],
         python: str, takeaway: str, files: dict[str, str]) -> dict[str, Any]:
    return {"objective": objective, "title": title, "story": story, "predict": predict, "predict_answer": answer,
            "task": task, "clicks": clicks, "python": python.strip() + "\n", "takeaway": takeaway, "files": files}


LABS: dict[str, dict[str, Any]] = {
    "instancer_add_prototype": _lab(
        "2.1", "Add a third prototype to a PointInstancer",
        "A PointInstancer draws 3 crates from 2 prototypes (Box, Ball). Your boss wants the right one to be a cone.",
        "protoIndices = [0, 1, 0]. How many BALLS are drawn?", "1: index 1 = the 2nd prototype (Ball), used once.",
        "Add a Cone prototype under /World/Crates/Prototypes, add it as the 3rd target of 'prototypes', and make the "
        "3rd instance use it (protoIndices = [0, 1, 2]).",
        ["File > Open composer-study/exam_labs/instancer_add_prototype.usda.",
         "The relationship and the int array are easiest in Window > Script Editor: paste the Python below, Run.",
         "Look: the right crate is now a cone. File > Save (Ctrl+S), then ask Claude to check."],
        '''
from pxr import UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
instancer = UsdGeom.PointInstancer(stage.GetPrimAtPath("/World/Crates"))
cone = UsdGeom.Cone.Define(stage, "/World/Crates/Prototypes/Cone")
cone.GetRadiusAttr().Set(25.0)
cone.GetHeightAttr().Set(50.0)
instancer.GetPrototypesRel().AddTarget("/World/Crates/Prototypes/Cone")
instancer.GetProtoIndicesAttr().Set([0, 1, 2])
''',
        "protoIndices holds one number per instance (same length as positions); each number is a position in the "
        "'prototypes' target list, counted from 0.",
        {"instancer_add_prototype.usda": _CRATES}),
    "instance_recolor": _lab(
        "2.2", "Recolour ONE instance and keep it instanced",
        "Two shelves are instances of the same prototype. Shelf_B must be red, Shelf_A stays plain, and both must stay "
        "instanceable (the factory has 5,000 of them).",
        "You click /World/Shelf_B/Board (inside the instance) and change its colour. A: it works  B: refused / greyed "
        "out", "B: Board is an instance proxy, a read-only view of the shared prototype.",
        "Author primvars:displayColor = red on the instance ROOT /World/Shelf_B (not on Board). Constant primvars "
        "inherit down to Board, and the instance root itself may be edited.",
        ["File > Open composer-study/exam_labs/instance_recolor.usda.",
         "Try the trap first: Stage panel > expand Shelf_B > click Board > try to change anything in the Property "
         "panel (it is greyed / refused).",
         "Then Script Editor: paste the Python below, Run. File > Save, then ask Claude to check."],
        '''
from pxr import Sdf, UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
shelf_b = stage.GetPrimAtPath("/World/Shelf_B")
primvar = UsdGeom.PrimvarsAPI(shelf_b).CreatePrimvar("displayColor", Sdf.ValueTypeNames.Color3fArray,
                                                    UsdGeom.Tokens.constant)
primvar.Set([(1.0, 0.0, 0.0)])
''',
        "Prims under an instance cannot be edited; per-instance variation goes on the instance root as an inherited "
        "(constant) primvar, so the prototype stays shared.",
        {"instance_recolor.usda": _shelves(("Shelf_A", "Shelf_B"), True, "Shelf")}),
    "instancer_hide": _lab(
        "2.3", "Hide one PointInstancer instance cheaply",
        "The middle crate must disappear for one shot, but positions/protoIndices are shared with another tool and "
        "must not change.",
        "Deleting entry 1 from positions would also need what? A: nothing  B: deleting entry 1 from protoIndices (and "
        "every other per-instance array)", "B: all per-instance arrays must stay the same length.",
        "Hide instance id 1 with invisibleIds; leave positions and protoIndices exactly as they are.",
        ["File > Open composer-study/exam_labs/instancer_hide.usda.",
         "Script Editor: paste the Python below, Run (the middle crate vanishes). File > Save, ask Claude to check."],
        '''
from pxr import Usd, UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
instancer = UsdGeom.PointInstancer(stage.GetPrimAtPath("/World/Crates"))
instancer.InvisId(1, Usd.TimeCode.Default())
''',
        "invisibleIds is a list of instance ids to skip (ids = index unless an 'ids' array is authored): one small "
        "edit, every other array untouched, and it can be animated.",
        {"instancer_hide.usda": _CRATES}),
    "make_instances": _lab(
        "2.4", "Make 3 copies share ONE prototype",
        "Three shelves reference the same asset, but each one is loaded as its own full copy.",
        "After ticking Instanceable on all 3, how many prototypes does USD build? A: 1  B: 3",
        "A: same referenced asset + same arcs = one shared prototype.",
        "Make /World/Shelf_A, Shelf_B and Shelf_C instanceable.",
        ["File > Open composer-study/exam_labs/make_instances.usda.",
         "Stage panel: click Shelf_A. Property panel: tick 'Instanceable'. Same for Shelf_B and Shelf_C.",
         "Their children turn grey (instance proxies). File > Save, ask Claude to check."],
        '''
import omni.usd

stage = omni.usd.get_context().get_stage()
for name in ("Shelf_A", "Shelf_B", "Shelf_C"):
    stage.GetPrimAtPath(f"/World/{name}").SetInstanceable(True)
''',
        "instanceable = true on prims with the same composition arcs makes USD share one prototype "
        "(stage.GetPrototypes()); you edit the source asset, not the instances.",
        {"make_instances.usda": _shelves(("Shelf_A", "Shelf_B", "Shelf_C"), False, "Shelf")}),
    "instance_block_property": _lab(
        "2.5", "Block a property on ONE instanced component",
        "Both shelves come red from the asset. Shelf_B's Board must have NO colour at all (blocked), Shelf_A stays "
        "red and instanced. You may not edit the asset (class Prototypes).",
        "Editing Board inside the 'Prototypes' class would change A: only Shelf_B  B: every shelf",
        "B: the class is the shared source of every instance.",
        "Turn off Instanceable on Shelf_B only, then block primvars:displayColor on /World/Shelf_B/Board.",
        ["File > Open composer-study/exam_labs/instance_block_property.usda.",
         "Stage panel: click Shelf_B, Property panel: untick 'Instanceable' (its children become editable).",
         "Script Editor: paste the Python below (the Block line), Run. File > Save, ask Claude to check."],
        '''
import omni.usd

stage = omni.usd.get_context().get_stage()
stage.GetPrimAtPath("/World/Shelf_B").SetInstanceable(False)
board = stage.GetPrimAtPath("/World/Shelf_B/Board")
board.GetAttribute("primvars:displayColor").Block()
''',
        "You cannot edit under an instance: de-instance just that one (instanceable = false) and author the block "
        "there; Block() writes 'None', which hides every weaker opinion (the value becomes the fallback).",
        {"instance_block_property.usda": _shelves(("Shelf_A", "Shelf_B"), True, "RedShelf",
                                                  "\n            color3f[] primvars:displayColor = [(1, 0, 0)]")}),
    "value_time_samples": _lab(
        "6.2", "Why is my radius ignored? (time samples)",
        "The file says radius = 50, but the ball in the viewport is small.",
        "attr.Get() with NO time returns? A: 50  B: 10",
        "A: 50, the default value. But the viewport asks at a frame, and time samples beat the default: 10.",
        "Make the ball radius 50 at every frame (remove the time sample; keep the default 50).",
        ["File > Open composer-study/exam_labs/value_time_samples.usda. Click Ball, look at Radius in the Property "
         "panel (the key icon shows it is animated).",
         "Script Editor: paste the Python below, Run. File > Save, ask Claude to check."],
        '''
import omni.usd

stage = omni.usd.get_context().get_stage()
radius = stage.GetPrimAtPath("/World/Ball").GetAttribute("radius")
for time in radius.GetTimeSamples():
    radius.ClearAtTime(time)
''',
        "Value resolution: within the strongest layer that has an opinion, time samples beat the default value; "
        "Get() with no time reads the default only.",
        {"value_time_samples.usda": _BALL_TIME}),
    "value_layer_strength": _lab(
        "6.2", "Why is the designer's value ignored? (layer strength)",
        "The designer set radius 50 in value_layer_strength_designer.usda (a sublayer). The scene still shows 10.",
        "Which wins: the root layer's 10 or the sublayer's 50? A: 10  B: 50",
        "A: the root layer is the strongest layer of its layer stack.",
        "Make the designer's 50 show without editing the designer's file: remove the root layer's radius opinion.",
        ["File > Open composer-study/exam_labs/value_layer_strength.usda. Layer panel: root on top, designer below.",
         "Script Editor (the edit target is the root layer): paste the Python below, Run. File > Save, ask Claude "
         "to check."],
        '''
import omni.usd

stage = omni.usd.get_context().get_stage()
stage.GetPrimAtPath("/World/Ball").GetAttribute("radius").Clear()
''',
        "An opinion is ignored when a stronger layer also has one (root > its sublayers, in list order). Fix it by "
        "removing the stronger opinion or by writing into the stronger layer, never by editing the weak one again.",
        {"value_layer_strength.usda": _STRENGTH_ROOT, "value_layer_strength_designer.usda": _DESIGNER}),
    "xform_op_order": _lab(
        "6.2", "Why doesn't my crate move? (xformOpOrder)",
        "The crate has xformOp:translate = (0, 100, 0), yet it sits at the origin.",
        "Does an xformOp attribute move a prim by itself? A: yes  B: only if xformOpOrder lists it",
        "B: xformOpOrder is the recipe; ops not listed are ignored.",
        "Make the crate stand 100 cm up by putting its translate op into xformOpOrder.",
        ["File > Open composer-study/exam_labs/xform_op_order.usda.",
         "Script Editor: paste the Python below, Run (the crate jumps up). File > Save, ask Claude to check."],
        '''
from pxr import UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
xformable = UsdGeom.Xformable(stage.GetPrimAtPath("/World/Crate"))
translate = UsdGeom.XformOp(xformable.GetPrim().GetAttribute("xformOp:translate"))
xformable.SetXformOpOrder([translate])
''',
        "Only ops named in xformOpOrder are applied, in that order; an authored xformOp:* attribute outside the "
        "order is silently ignored.",
        {"xform_op_order.usda": _CRATE_OP}),
    "hidden_in_render": _lab(
        "6.4", "Why are Body and Helper missing in the render?",
        "Body says visibility = inherited, Helper is a normal cube, but neither shows in the final render.",
        "Body is 'inherited' under an invisible Robot. Is Body visible? A: yes  B: no",
        "B: invisible hides the whole subtree; a child cannot switch itself back on.",
        "Make Body visible (fix its PARENT) and make Helper render (purpose guide -> default).",
        ["File > Open composer-study/exam_labs/hidden_in_render.usda.",
         "Stage panel: click Robot, use the eye icon (or Property panel Visibility) to make it visible.",
         "Click Helper: Property panel > Purpose > default. File > Save, ask Claude to check."],
        '''
from pxr import UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
UsdGeom.Imageable(stage.GetPrimAtPath("/World/Robot")).MakeVisible()
UsdGeom.Imageable(stage.GetPrimAtPath("/World/Helper")).GetPurposeAttr().Set(UsdGeom.Tokens.default_)
''',
        "Surprising renders: an invisible ancestor hides everything below it; purpose guide/proxy prims are skipped "
        "by final renders (only default and render purpose are drawn).",
        {"hidden_in_render.usda": _HIDDEN}),
    "units_mismatch": _lab(
        "6.4", "Why is the chair 100 m tall? (units)",
        "A 1 m chair made in centimetres (metersPerUnit 0.01) is referenced into a metre scene (metersPerUnit 1).",
        "USD copies the raw number 100. In the metre scene that is A: 1 m  B: 100 m",
        "B: references do not convert units; 100 units x 1 m = 100 m.",
        "Make the chair 1 m tall in units_mismatch.usda WITHOUT editing the chair file: scale the referencing prim "
        "by 0.01.",
        ["File > Open composer-study/exam_labs/units_mismatch.usda (Composer's Metrics Assembler may already add a "
         "unitsResolve scale when it opens: if the chair looks right, look at its Scale in the Property panel).",
         "Script Editor: paste the Python below, Run. File > Save, ask Claude to check."],
        '''
from pxr import UsdGeom
import omni.usd

stage = omni.usd.get_context().get_stage()
UsdGeom.Xformable(stage.GetPrimAtPath("/World/Chair")).AddScaleOp().Set((0.01, 0.01, 0.01))
''',
        "USD never rescales on composition: compare metersPerUnit (and upAxis) of both layers and fix on the "
        "referencing prim (scale = asset mpu / stage mpu).",
        {"units_mismatch.usda": _UNITS_ROOT, "units_mismatch_chair_cm.usda": _CHAIR_CM}),
}


def lab_dir() -> Path:
    configured = os.environ.get(LAB_DIR_ENV, "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "composer-study" / "exam_labs"


def _main_file(name: str) -> str:
    return next(iter(LABS[name]["files"]))


def _unknown(lab: Any) -> dict[str, Any]:
    return {"ok": False, "error": f"Unknown lab {lab!r}.", "labs": sorted(LABS)}


def exam_lab(lab: Any = None, overwrite: Any = False, dry_run: Any = True) -> dict[str, Any]:
    """Exam practice labs (Content Aggregation 2.1-2.5, Debugging 6.2/6.4): no lab = the list; lab = story,
    prediction question, task, Composer clicks, Python way and the file text (preview); dry_run=False writes the
    lab file(s) into composer-study/exam_labs/ (kept if they exist unless overwrite=True, which makes a .bak).
    Then open it in Composer, do the task, save, and call exam_lab_check."""
    if lab is None or lab == "":
        return {"ok": True, "read_only": True, "folder": str(lab_dir()),
                "labs": [{"lab": name, "objective": data["objective"], "title": data["title"]}
                         for name, data in LABS.items()],
                "plain": "Pick one: exam_lab(lab='make_instances') shows it; dry_run=False writes the file."}
    if lab not in LABS:
        return _unknown(lab)
    data = LABS[lab]
    folder = lab_dir()
    files = {name: folder / name for name in data["files"]}
    existing = [name for name, path in files.items() if path.exists()]
    result = {"ok": True, "lab": lab, "objective": data["objective"], "title": data["title"],
              "story": data["story"], "predict_first": data["predict"],
              "predict_answer": data["predict_answer"] + " (show only after the learner answered)",
              "task": data["task"], "clicks": data["clicks"], "python": data["python"],
              "file": str(files[_main_file(lab)]), "check_with": f"exam_lab_check(lab='{lab}')"}
    if dry_run is not False:
        result.update({"dry_run": True, "written": False, "would_write": [str(p) for p in files.values()],
                       "already_there": existing, "usda": data["files"][_main_file(lab)]})
        return result
    if existing and overwrite is not True:
        result.update({"dry_run": False, "written": False, "already_there": existing,
                       "plain": "The lab file is already there (your work is kept). Open it, or pass overwrite=True "
                                "to start fresh (a .bak copy is made first)."})
        return result
    folder.mkdir(parents=True, exist_ok=True)
    backups = []
    for name, path in files.items():
        if path.exists():
            backup = path.with_name(path.name + ".bak")
            shutil.copy2(path, backup)
            backups.append(str(backup))
        path.write_text(data["files"][name], encoding="utf-8", newline="\n")
    result.update({"dry_run": False, "written": True, "files": [str(p) for p in files.values()], "backups": backups,
                   "plain": f"Written. In Composer: File > Open {files[_main_file(lab)].name}, answer the prediction "
                            "first, then do the task, save, and check."})
    return result


def _open(path: Path) -> Any:
    from pxr import Sdf, Usd

    layer = Sdf.Layer.FindOrOpen(str(path))
    if layer is None:
        return None
    layer.Reload(force=True)
    for sub in layer.subLayerPaths:
        found = Sdf.Layer.FindOrOpenRelativeToLayer(layer, sub)
        if found is not None:
            found.Reload(force=True)
    return Usd.Stage.Open(layer, Usd.Stage.LoadAll)


def _row(label: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"check": label, "ok": bool(ok), "detail": detail}


def _close(a: Any, b: float, tol: float = 1e-3) -> bool:
    try:
        return abs(float(a) - b) <= tol
    except (TypeError, ValueError):
        return False


def _check_instancer_add_prototype(stage: Any, folder: Path) -> list[dict[str, Any]]:
    from pxr import UsdGeom

    inst = UsdGeom.PointInstancer(stage.GetPrimAtPath("/World/Crates"))
    targets = [str(t) for t in inst.GetPrototypesRel().GetTargets()]
    indices = list(inst.GetProtoIndicesAttr().Get() or [])
    positions = list(inst.GetPositionsAttr().Get() or [])
    third = targets[2] if len(targets) > 2 else None
    return [
        _row("3 prototype targets", len(targets) == 3, f"prototypes = {targets}"),
        _row("3rd prototype exists", bool(third and stage.GetPrimAtPath(third).IsValid()), f"{third}"),
        _row("3rd instance uses it", len(indices) > 2 and indices[2] == 2, f"protoIndices = {indices}"),
        _row("arrays line up", len(indices) == len(positions) and all(0 <= i < len(targets) for i in indices),
             f"{len(indices)} indices for {len(positions)} positions, every index < {len(targets)}"),
    ]


def _board_colour(stage: Any, shelf: str) -> Any:
    from pxr import UsdGeom

    board = stage.GetPrimAtPath(f"/World/{shelf}/Board")
    if not board.IsValid():
        return None
    primvar = UsdGeom.PrimvarsAPI(board).FindPrimvarWithInheritance("displayColor")
    value = primvar.Get() if primvar else None
    return [tuple(round(float(c), 3) for c in v) for v in value] if value else None


def _check_instance_recolor(stage: Any, folder: Path) -> list[dict[str, Any]]:
    a, b = stage.GetPrimAtPath("/World/Shelf_A"), stage.GetPrimAtPath("/World/Shelf_B")
    colour_b, colour_a = _board_colour(stage, "Shelf_B"), _board_colour(stage, "Shelf_A")
    return [
        _row("Shelf_B still instanced", b.IsInstance(), "instanceable kept" if b.IsInstance() else
             "instanceable was turned off: it works, but the exam wants the instance kept"),
        _row("Shelf_A still instanced", a.IsInstance(), f"IsInstance = {a.IsInstance()}"),
        _row("Shelf_B's Board is red", colour_b == [(1.0, 0.0, 0.0)], f"displayColor seen by Board = {colour_b}"),
        _row("Shelf_A unchanged", colour_a is None, f"displayColor seen by Shelf_A's Board = {colour_a}"),
    ]


def _check_instancer_hide(stage: Any, folder: Path) -> list[dict[str, Any]]:
    from pxr import UsdGeom

    inst = UsdGeom.PointInstancer(stage.GetPrimAtPath("/World/Crates"))
    hidden = list(inst.GetInvisibleIdsAttr().Get() or [])
    return [
        _row("instance 1 hidden", 1 in hidden, f"invisibleIds = {hidden}"),
        _row("only that one", sorted(hidden) == [1], "nothing else hidden" if sorted(hidden) == [1] else
             f"also hidden: {[i for i in hidden if i != 1]}"),
        _row("positions untouched", len(inst.GetPositionsAttr().Get() or []) == 3, "3 positions"),
        _row("protoIndices untouched", list(inst.GetProtoIndicesAttr().Get() or []) == [0, 1, 0],
             f"protoIndices = {list(inst.GetProtoIndicesAttr().Get() or [])}"),
    ]


def _check_make_instances(stage: Any, folder: Path) -> list[dict[str, Any]]:
    shelves = {n: stage.GetPrimAtPath(f"/World/{n}").IsInstance() for n in ("Shelf_A", "Shelf_B", "Shelf_C")}
    prototypes = len(stage.GetPrototypes())
    return [
        _row("all 3 instanceable", all(shelves.values()), ", ".join(f"{n} {v}" for n, v in shelves.items())),
        _row("one shared prototype", prototypes == 1, f"stage.GetPrototypes() = {prototypes}"),
    ]


def _check_instance_block_property(stage: Any, folder: Path) -> list[dict[str, Any]]:
    a = stage.GetPrimAtPath("/World/Shelf_A")
    board_b = stage.GetPrimAtPath("/World/Shelf_B/Board")
    attr = board_b.GetAttribute("primvars:displayColor") if board_b.IsValid() else None
    blocked = bool(attr) and attr.Get() is None
    class_board = stage.GetPrimAtPath("/Prototypes/RedShelf/Board").GetAttribute("primvars:displayColor").Get()
    return [
        _row("Shelf_A still instanced", a.IsInstance(), f"IsInstance = {a.IsInstance()}"),
        _row("Shelf_A still red", _board_colour(stage, "Shelf_A") == [(1.0, 0.0, 0.0)],
             f"{_board_colour(stage, 'Shelf_A')}"),
        _row("Shelf_B's Board colour blocked", blocked, "value is None (blocked)" if blocked else
             f"value = {attr.Get() if attr else 'no attribute'}"),
        _row("asset (class) untouched", class_board is not None, "the class still has its red" if class_board is not None
             else "the class lost its colour: that edits every shelf"),
    ]


def _check_value_time_samples(stage: Any, folder: Path) -> list[dict[str, Any]]:
    radius = stage.GetPrimAtPath("/World/Ball").GetAttribute("radius")
    return [
        _row("no time samples left", not radius.GetTimeSamples(), f"time samples at {list(radius.GetTimeSamples())}"),
        _row("50 at frame 0", _close(radius.Get(0), 50), f"Get(0) = {radius.Get(0)}"),
        _row("50 at frame 100", _close(radius.Get(100), 50), f"Get(100) = {radius.Get(100)}"),
        _row("default still 50", _close(radius.Get(), 50), f"Get() = {radius.Get()}"),
    ]


def _check_value_layer_strength(stage: Any, folder: Path) -> list[dict[str, Any]]:
    radius = stage.GetPrimAtPath("/World/Ball").GetAttribute("radius")
    designer = folder / "value_layer_strength_designer.usda"
    untouched = designer.is_file() and designer.read_text(encoding="utf-8") == _DESIGNER
    return [
        _row("composed radius is 50", _close(radius.Get(), 50), f"radius = {radius.Get()}"),
        _row("designer file untouched", untouched, "same as written" if untouched else
             "the designer's file was edited or is missing: fix the stronger layer instead"),
    ]


def _check_xform_op_order(stage: Any, folder: Path) -> list[dict[str, Any]]:
    from pxr import Usd, UsdGeom

    prim = stage.GetPrimAtPath("/World/Crate")
    order = [str(op.GetOpName()) for op in UsdGeom.Xformable(prim).GetOrderedXformOps()]
    y = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()[1]
    return [
        _row("translate is in xformOpOrder", "xformOp:translate" in order, f"xformOpOrder = {order}"),
        _row("crate is 100 cm up", _close(y, 100, 0.01), f"world Y = {y:g}"),
    ]


def _check_hidden_in_render(stage: Any, folder: Path) -> list[dict[str, Any]]:
    from pxr import UsdGeom

    body = UsdGeom.Imageable(stage.GetPrimAtPath("/World/Robot/Body")).ComputeVisibility()
    purpose = UsdGeom.Imageable(stage.GetPrimAtPath("/World/Helper")).ComputePurpose()
    return [
        _row("Body visible", body == UsdGeom.Tokens.inherited, f"computed visibility = {body}"),
        _row("Helper renders", purpose in (UsdGeom.Tokens.default_, UsdGeom.Tokens.render),
             f"computed purpose = {purpose}"),
    ]


def _check_units_mismatch(stage: Any, folder: Path) -> list[dict[str, Any]]:
    from pxr import Usd, UsdGeom

    prim = stage.GetPrimAtPath("/World/Chair")
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    height = cache.ComputeWorldBound(prim).ComputeAlignedRange().GetSize()[1] * UsdGeom.GetStageMetersPerUnit(stage)
    chair = folder / "units_mismatch_chair_cm.usda"
    untouched = chair.is_file() and chair.read_text(encoding="utf-8") == _CHAIR_CM
    return [
        _row("chair is 1 m tall", 0.9 <= height <= 1.1, f"height = {height:g} m"),
        _row("chair file untouched", untouched, "same as written" if untouched else
             "the chair asset was edited: fix it on the referencing prim instead"),
    ]


_CHECKS = {name: globals()[f"_check_{name}"] for name in LABS}


def exam_lab_check(lab: Any, path: Any = None) -> dict[str, Any]:
    """Check a lab in its SAVED file (save in Composer first): each row says what is right or still wrong, then the
    exam takeaway. path = another copy of the lab file (default: composer-study/exam_labs/<lab>.usda). Read-only."""
    if lab not in LABS:
        return _unknown(lab)
    file = Path(path) if isinstance(path, str) and path.strip() else lab_dir() / _main_file(lab)
    if not file.is_file():
        return {"ok": False, "error": f"{file} not found: write it first with exam_lab(lab='{lab}', dry_run=False)."}
    stage = _open(file)
    if stage is None:
        return {"ok": False, "error": f"USD could not open {file}."}
    rows = _CHECKS[lab](stage, file.parent)
    passed = all(r["ok"] for r in rows)
    still = [r["check"] for r in rows if not r["ok"]]
    return {"ok": True, "read_only": True, "lab": lab, "objective": LABS[lab]["objective"], "passed": passed,
            "rows": rows, "takeaway": LABS[lab]["takeaway"],
            "plain": ("Passed: " + LABS[lab]["takeaway"]) if passed else
                     ("Not yet: " + "; ".join(still) + ". Saved the file (Ctrl+S)? The check reads the file on disk.")}
