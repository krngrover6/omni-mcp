"""instance_edit_help: why Composer refuses an edit on a part of an instance, and the two ways to do it anyway.

Seen live 2026-11-29 (CAD project, nova_opt.usda): dropping a material on tn__SidePanelCover_3_qGA/PolyShape gave the
"instance proxies" error, because that part lives inside an instance (greyed in the Stage panel): its prims are
shared by every copy, so they cannot be edited one by one. The fixes the user learned: untick Instanceable on the
instance's top prim (the video's fix), or bind the material on the instance's top prim with Strength "Stronger than
descendants". This tool names the exact top prim, how many copies share it and what each fix costs. Read-only.
"""

from __future__ import annotations

from typing import Any


def instance_edit_help(stage: Any, prim: str) -> dict[str, Any]:
    """Read-only: is this prim part of an instance (an "instance proxy")? Names the instance's top prim, how many
    copies share the same prototype, and the two fixes: untick Instanceable on the top prim (that copy becomes
    editable, costs memory) or edit the top prim itself, e.g. bind the material there with Strength 'Stronger than
    descendants' (every part of that one copy gets it, the shared parts stay shared)."""
    from pxr import Usd

    target = stage.GetPrimAtPath(prim) if isinstance(prim, str) and prim else None
    if not target:
        return {"ok": False, "error": f"No prim at {prim!r}"}
    if target.IsInstance():
        top = target
    elif target.IsInstanceProxy():
        top = target.GetParent()
        while top and not top.IsInstance():
            top = top.GetParent()
    else:
        return {"ok": True, "read_only": True, "prim": prim, "is_instance_part": False,
                "plain": f"{prim} is not part of an instance: it can be edited directly. If Composer still refuses, "
                         "check the authoring layer (scene_layers) instead."}
    prototype = top.GetPrototype()
    sharing = [str(p.GetPath()) for p in prototype.GetInstances()] if prototype else []
    top_path = str(top.GetPath())
    inside = target != top
    fixes = [
        {"fix": "Untick Instanceable on the top prim",
         "how": f"Select {top_path} in the Stage panel > Property panel > untick 'Instanceable'. "
                f"Then {prim} can be edited like any prim.",
         "cost": f"This copy stops sharing: its parts are loaded separately ({len(sharing)} copies share it now). "
                 "Fine for one or two copies; for many, prefer the second fix."},
        {"fix": "Edit the top prim instead",
         "how": f"Drop the material on {top_path} itself and set its binding Strength to 'Stronger than descendants' "
                "in the Property panel (Materials section).",
         "cost": "No memory cost and the copy stays an instance, but the material covers EVERY part of this copy, "
                 "not only one part."},
    ]
    return {
        "ok": True, "read_only": True, "prim": prim, "is_instance_part": inside, "instance_top_prim": top_path,
        "copies_sharing_it": len(sharing), "sharing_examples": sharing[:5],
        "why": (f"{prim} is inside the instance {top_path}. Instances share one set of prims (the prototype) with "
                f"{len(sharing) - 1} other cop{'y' if len(sharing) == 2 else 'ies'}, so a part cannot be changed for "
                "one copy only; that is the 'instance proxies' error. In the Stage panel these parts are greyed out."
                if inside else f"{prim} is the top prim of an instance: it can be edited, its parts cannot."),
        "fixes": fixes,
        "plain": (f"Composer refuses edits on {prim} because it is part of the instance {top_path} ({len(sharing)} "
                  "copies share it). Either untick Instanceable on that top prim, or edit the top prim itself."
                  if inside else f"{prim} is an instance's top prim: edit it directly; its parts are shared."),
    }
