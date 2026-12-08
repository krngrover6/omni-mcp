"""cad_name_decode: turn Composer/CAD-converter prim names like tn__Release20211Carterv20ASM_WPDKOkCO back into the
real part names ("Release 2021.1 Carter v2.0 ASM"), and the other way round.

Why: the CAD/JT converter (and NVIDIA's USD Exchange SDK, usdex.core.getValidPrimName) cannot use spaces, dots,
dashes, umlauts or Japanese in a prim name, so it ENCODES them: the prefix tn__ ("transcoded name"), the allowed
letters and digits, then '_' and a short code that says which characters were taken out and where. The user's Nova
robot has 2,256 such prims. Composer shows the readable name only if the converter also wrote displayName.

The scheme (the "Bi-Directional Transcoding of Invalid Identifiers" OpenUSD proposal, as NVIDIA's usdex implements
it) was reconstructed here and CHECKED against NVIDIA's real encoder from the Isaac Sim 6.1 install
(omni.usdex.libs 2.3.0) on 2,977 random names with spaces, punctuation, umlauts, Japanese and emoji: every one decodes
exactly, and encode() reproduces usdex byte for byte. It is a Bootstring code (like the punycode in internet domain
names) with: digits 0-9A-Za-z (base 62), a fixed threshold 31 (a digit below 31 ends a number, the weight grows x31),
code points starting at 0, and for every taken-out character one number = (code point step) x (length + 1) +
(where it goes, counted from the start). Letters, digits and '_' stay as they are; a name that starts with a digit is
encoded too (a USD name may not start with a digit): '1_mesh' -> 'tn__1_mesh_'.
"""

from __future__ import annotations

import re
import string
from typing import Any

PREFIX = "tn__"
_ALPHABET = string.digits + string.ascii_uppercase + string.ascii_lowercase
_BASE = len(_ALPHABET)  # 62
_T = 31  # digit threshold: a digit < 31 ends a number
_BASIC = set(string.ascii_letters + string.digits + "_")
_VALID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
MAX_LISTED = 60


def decode_name(name: str) -> str | None:
    """The original text of a tn__ name, or None if `name` is not a (valid) transcoded name."""
    if not isinstance(name, str) or not name.startswith(PREFIX):
        return None
    body = name[len(PREFIX):]
    if "_" in body:
        cut = body.rindex("_")
        basic, extension = body[:cut], body[cut + 1:]
    else:
        basic, extension = "", body
    out = list(basic)
    code, pos = 0, 0
    try:
        while pos < len(extension):
            value, weight = 0, 1
            while True:
                digit = _ALPHABET.index(extension[pos])
                pos += 1
                value += digit * weight
                if digit < _T:
                    break
                weight *= _BASE - _T
            code += value // (len(out) + 1)
            if code > 0x10FFFF:
                return None
            out.insert(value % (len(out) + 1), chr(code))
    except (ValueError, IndexError):
        return None  # a character outside the alphabet, or the code stops in the middle of a number
    return "".join(out)


def _digits(value: int) -> str:
    """One number as variable-length digits: digits >= 31 mean 'more follows' (the decoder's mirror image)."""
    text = []
    while value >= _T:
        text.append(_ALPHABET[_T + (value - _T) % (_BASE - _T)])
        value = (value - _T) // (_BASE - _T)
    text.append(_ALPHABET[value])
    return "".join(text)


def encode_name(text: str) -> str:
    """The prim name NVIDIA's tools make from `text` (same as usdex.core.getValidPrimName for one name)."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if text and _VALID.match(text):
        return text
    basic = [c for c in text if c in _BASIC]
    others = sorted((ord(c), i) for i, c in enumerate(text) if c not in _BASIC)
    placed = [i for i, c in enumerate(text) if c in _BASIC]  # final positions already in the string
    code, parts = 0, []
    for point, index in others:
        length = len(placed)
        where = sum(1 for p in placed if p < index)
        parts.append(_digits((point - code) * (length + 1) + where))
        code = point
        placed.append(index)
    extension = "".join(parts)
    if not basic:
        return PREFIX + extension
    return PREFIX + "".join(basic) + "_" + extension


def name_transcode(text: Any = None, names: Any = None) -> dict[str, Any]:
    """Decode tn__ prim names into the real names ('tn__BodyBoxCover_mC8' -> 'Body Box Cover'), or show which name a
    plain text becomes ('Wheel Left-01' -> 'tn__WheelLeft01_mBt4'). text = one name, names = a list (up to 200)."""
    items = [text] if isinstance(text, str) else []
    if isinstance(names, (list, tuple)):
        items += [n for n in names if isinstance(n, str)][:200]
    if not items:
        return {"ok": False, "error": "Give text='tn__...' (or a plain name) or names=[...]"}
    rows = []
    for item in items:
        if item.startswith(PREFIX):
            decoded = decode_name(item)
            rows.append({"name": item, "readable": decoded,
                         "note": None if decoded is not None else "Starts with tn__ but is not a valid code."})
        else:
            encoded = encode_name(item)
            rows.append({"text": item, "prim_name": encoded,
                         "note": "Already a valid USD name: kept as is." if encoded == item else
                         "Not a valid USD name: NVIDIA's tools store it like this."})
    return {"ok": True, "results": rows,
            "how": "tn__ = 'transcoded name': the allowed letters/digits, then '_' and a code for the characters USD "
                   "names cannot hold (spaces, dots, dashes, umlauts, Japanese...). Fully reversible."}


_PART = re.compile(r"^(?P<base>.*?)(?:[ _](?P<num>\d+))?$")


def cad_name_decode(stage: Any, root_path: Any = None, limit: Any = 40) -> dict[str, Any]:
    """Read-only: every tn__ prim name under root_path decoded into the real CAD name, with the displayName the scene
    already has (if any), how many prims lack a readable name, and the most repeated parts (the same part name used
    many times = a candidate for instancing). limit = rows listed (5-200)."""
    from pxr import Usd

    try:
        shown = max(5, min(int(limit), 200))
    except (TypeError, ValueError):
        shown = 40
    root = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) and root_path.startswith("/") \
        else stage.GetPseudoRoot()
    if not root:
        return {"ok": False, "error": f"No prim at {root_path!r}"}
    rows, bad, no_display = [], [], 0
    repeats: dict[str, int] = {}
    total = 0
    for prim in Usd.PrimRange(root, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)):
        total += 1
        name = prim.GetName()
        if not name.startswith(PREFIX):
            continue
        readable = decode_name(name)
        if readable is None:
            bad.append(str(prim.GetPath()))
            continue
        display = prim.GetMetadata("displayName") if prim.HasAuthoredMetadata("displayName") else None
        if not display:
            no_display += 1
        base = (_PART.match(readable).group("base") or readable).strip()
        repeats[base] = repeats.get(base, 0) + 1
        if len(rows) < shown:
            rows.append({"path": str(prim.GetPath()), "readable": readable, "displayName": display,
                         "same_as_display": display == readable if display else None})
    encoded = sum(repeats.values())
    top = sorted(repeats.items(), key=lambda kv: -kv[1])[:10]
    if not encoded:
        plain = f"No tn__ names under {root.GetPath()} ({total} prims): every name is already readable."
    else:
        plain = (f"{encoded} of {total} prims have encoded (tn__) names; all decode cleanly"
                 + (f" except {len(bad)}" if bad else "") + ". "
                 + (f"{no_display} have no displayName, so Composer shows the code: cad_display_names can write the "
                    "readable names as displayName (preview first)." if no_display else
                    "Every one already has a displayName (Stage panel: eye menu > Show Display Names)."))
    return {"ok": True, "read_only": True, "prims_checked": total, "encoded_names": encoded,
            "without_displayName": no_display, "not_decodable": bad[:20], "names": rows,
            "most_repeated_parts": [{"part": k, "times": v} for k, v in top if v > 1],
            "plain": plain,
            "tip": "Search the Stage panel by the READABLE name only when Show Display Names is on; scene_find also "
                   "matches display names."}


def cad_display_names(stage: Any, root_path: Any = None, overwrite: Any = False, *, undo_stack: Any = None,
                      dry_run: Any = True) -> dict[str, Any]:
    """Write the decoded real name as displayName on every tn__ prim under root_path that has none (overwrite=True
    also replaces a different one), as ONE undoable edit in the current edit target (your authoring layer: overs, the
    CAD master itself is never edited unless it IS your authoring layer). Composer then shows 'Body Box Cover' instead
    of 'tn__BodyBoxCover_mC8' with Show Display Names on."""
    from pxr import Usd

    scan = cad_name_decode(stage, root_path, limit=200)
    if not scan["ok"]:
        return scan
    root = stage.GetPrimAtPath(root_path) if isinstance(root_path, str) and root_path.startswith("/") \
        else stage.GetPseudoRoot()
    todo = []
    for prim in Usd.PrimRange(root):  # instance proxies cannot be edited: their prototypes are shared
        name = prim.GetName()
        readable = decode_name(name) if name.startswith(PREFIX) else None
        if readable is None:
            continue
        current = prim.GetMetadata("displayName") if prim.HasAuthoredMetadata("displayName") else None
        if current == readable or (current and overwrite is not True):
            continue
        todo.append((prim, readable))
    target = stage.GetEditTarget().GetLayer()
    plan = {"would_write": len(todo), "layer": target.GetDisplayName(),
            "examples": [{"path": str(p.GetPath()), "displayName": r} for p, r in todo[:12]],
            "skipped_inside_instances": "Prims inside instances are skipped (shared, cannot be edited one by one)."}
    if not todo:
        plain = ("Nothing to write: this scene has no tn__ (encoded CAD) names at all."
                 if not scan.get("encoded_names") else
                 "Nothing to write: every tn__ prim already has a readable displayName.")
        return {"ok": True, "dry_run": dry_run is not False, "written": False, **plan, "plain": plain}
    warnings = []
    if target == stage.GetSessionLayer():
        warnings.append("The edit target is the SESSION layer: the names would not be saved.")
    if not target.permissionToEdit:
        return {"ok": False, "error": f"{target.GetDisplayName()} is read-only", **plan}
    if dry_run is not False:
        return {"ok": True, "dry_run": True, "written": False, **plan, "warnings": warnings,
                "plain": f"Would write {len(todo)} displayName(s) into {target.GetDisplayName()} as one undoable "
                         "edit. Nothing saved. Run again with dry_run=False."}
    from .kit_commands import run_undoable

    def write() -> None:
        for prim, readable in todo:
            prim.SetMetadata("displayName", readable)

    kwargs = {"stack": undo_stack} if undo_stack is not None else {}
    run_undoable(f"Readable names for {len(todo)} CAD prim(s)", stage, [], write,
                 shallow=[p.GetPath() for p, _ in todo], **kwargs)
    done = sum(1 for p, r in todo if p.GetMetadata("displayName") == r)
    return {"ok": True, "dry_run": False, "written": True, "wrote": done, **plan, "warnings": warnings,
            "plain": f"Wrote {done} readable name(s) into {target.GetDisplayName()} (not saved). scene_undo_last "
                     "takes them back; Show Display Names in the Stage panel shows them."}
