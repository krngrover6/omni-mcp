"""unity_configurator_read: the user's Unity VR car configurator catalog -> USD configurator menus.

Project 3 of the Mercedes interviewer's advice (2026-11-07): remake the Unity "BMW M4 G82 VR Car Configurator" in
Omniverse, with paint / wheels as USD variantSets. The Unity project keeps its menus as ScriptableObject assets:
Assets/**/Catalog_*.asset lists option assets by GUID (paints, rims, calipers, interiors...), each option asset has
displayName, price and colours (PaintOption: pigment/flake/clear coat; MaterialOption: tweaks such as M_Rim
_BaseColor). This module reads those YAML files (no Unity needed) and returns the menus plus ready arguments for
configurator_build. Read-only.

Colours: Unity colour fields hold sRGB numbers (what the colour picker shows); USD shading inputs expect linear, so
both are returned and the configurator arguments use the linear ones.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

DEFAULT_PROJECT = Path.home() / "Documents" / "GitHub" / "vr-car-configurator"
_GUID = re.compile(r"guid:\s*([0-9a-f]{32})")
_COLOUR = re.compile(r"\{r:\s*([-\d.eE]+),\s*g:\s*([-\d.eE]+),\s*b:\s*([-\d.eE]+)")
_PAINT_KINDS = {0: "solid", 1: "metallic", 2: "pearl", 3: "matte"}


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _colour(text: str) -> list[float] | None:
    m = _COLOUR.search(text or "")
    return [round(float(v), 4) for v in m.groups()] if m else None


def _fields(text: str) -> dict[str, str]:
    """Top-level 'key: value' lines of a Unity MonoBehaviour asset (two-space indent)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^  ([A-Za-z_]\w*):\s?(.*)$", line)
        if m:
            out.setdefault(m.group(1), m.group(2).strip())
    return out


def _tweaks(text: str) -> list[dict[str, Any]]:
    tweaks, current = [], None
    for line in text.splitlines():
        m = re.match(r"^  - material:\s*(\S+)", line)
        if m:
            current = {"material": m.group(1)}
            tweaks.append(current)
            continue
        if current is not None:
            m = re.match(r"^    (property|isColour|colour|value):\s*(.*)$", line)
            if m:
                current[m.group(1)] = m.group(2).strip()
            elif not line.startswith("    "):
                current = None
    return tweaks


def _unity_text(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    # Unity escapes non-ASCII in double-quoted YAML: "Coup\xE9"
    return re.sub(r"\\x([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), text)


def _option(path: Path) -> dict[str, Any]:
    text = _unity_text(path.read_bytes())
    f = _fields(text)
    opt: dict[str, Any] = {"file": path.stem, "name": f.get("displayName", "").strip('"') or path.stem,
                           "detail": f.get("detail", "").strip('"'), "price": int(float(f.get("price") or 0))}
    if "pigment" in f:  # PaintOption
        opt["color_srgb"] = _colour(f["pigment"])
        kind = int(float(f.get("kind") or 0))
        opt["finish"] = _PAINT_KINDS.get(kind, str(kind))
        flake = float(f.get("flakeAmount") or 0)
        opt["metallic"] = round(min(1.0, flake * 1.6), 2) if opt["finish"] in ("metallic", "pearl") else 0.0
        smooth = float(f.get("clearCoatSmoothness") or f.get("sheenSmoothness") or 0.5)
        opt["roughness"] = 0.6 if opt["finish"] == "matte" else round(max(0.05, 1 - smooth), 2)
    else:  # MaterialOption: the first _BaseColor tweak is the colour; _Metallic its metal value
        tweaks = _tweaks(text)
        base = next((t for t in tweaks if t.get("property") == "_BaseColor"), None)
        opt["color_srgb"] = _colour(base.get("colour", "")) if base else _colour(f.get("swatch", ""))
        opt["material"] = base.get("material") if base else None
        metal = next((t for t in tweaks if t.get("property") == "_Metallic"), None)
        opt["metallic"] = round(float(metal.get("value") or 0), 2) if metal else 0.0
        opt["roughness"] = 0.35
    if opt.get("color_srgb"):
        opt["color"] = [round(_srgb_to_linear(c), 4) for c in opt["color_srgb"]]
    return opt


def _usd_name(name: str) -> str:
    import unicodedata

    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    token = re.sub(r"\W+", "_", plain).strip("_")
    return token if token and not token[0].isdigit() else f"_{token}"


def unity_configurator_read(project: str = "", catalog: str = "", brief: Any = True) -> dict[str, Any]:
    """Read the Unity car configurator's catalog (default: Documents/GitHub/vr-car-configurator): every menu
    (paints, rims, calipers, interiors, ...) with option names, prices, sRGB + linear colours and the defaults, plus
    configurator_args for configurator_build (paints -> a paint variantSet). brief=False adds every option's
    detail (finish, metallic, material). Read-only; Unity not needed."""
    root = Path(project) if project else DEFAULT_PROJECT
    if not (root / "Assets").is_dir():
        return {"ok": False, "error": f"No Unity project (Assets folder) at {root}"}
    catalogs = [Path(catalog)] if catalog else sorted(root.glob("Assets/**/Catalog_*.asset"))
    if not catalogs or not catalogs[0].is_file():
        return {"ok": False, "error": "No Catalog_*.asset found under Assets (give catalog=<path>)"}
    by_guid: dict[str, Path] = {}
    for meta in catalogs[0].parent.rglob("*.asset.meta"):
        m = _GUID.search(meta.read_text(encoding="utf-8", errors="replace"))
        if m:
            by_guid[m.group(1)] = meta.with_suffix("")
    text = _unity_text(catalogs[0].read_bytes())
    menus: dict[str, list[dict[str, Any]]] = {}
    defaults: dict[str, int] = {}
    current = None
    missing = []
    for line in text.splitlines():
        m = re.match(r"^  (\w+):\s*$", line)
        if m:
            current = m.group(1)
            continue
        m = re.match(r"^  - \{fileID: \d+, guid: ([0-9a-f]{32})", line)
        if m and current:
            path = by_guid.get(m.group(1))
            if path is None or not path.is_file():
                missing.append(f"{current}: {m.group(1)}")
                continue
            menus.setdefault(current, []).append(_option(path))
            continue
        m = re.match(r"^  default(\w+):\s*(-?\d+)", line)
        if m:
            defaults[m.group(1).lower()] = int(m.group(2))
        elif not line.startswith("  - "):
            current = None if re.match(r"^  \w+:", line) else current
    fields = _fields(text)
    summary = {menu: [o["name"] for o in options] for menu, options in menus.items()}
    chosen = {}
    for menu, options in menus.items():
        key = next((k for k in defaults if menu.lower().startswith(k)), None)
        if key is not None and 0 <= defaults[key] < len(options):
            chosen[menu] = options[defaults[key]]["name"]
    paints = menus.get("paints", [])
    args = {"paints": [{"name": _usd_name(p["name"]), "color": p["color"], "metallic": p["metallic"],
                        "roughness": p["roughness"]} for p in paints if p.get("color")]}
    if "paints" in chosen:
        args["select"] = {"paint": _usd_name(chosen["paints"])}
    # Colour menus that tint one material in Unity (rims -> M_Rim, calipers -> M_Caliper, interiors -> seat trim):
    # each becomes its own USD colour menu with configurator_build(menu=...), bound on those parts.
    more: dict[str, Any] = {}
    for menu, options in menus.items():
        if menu == "paints" or not options or not all(o.get("material") and o.get("color") for o in options):
            continue
        if "glass" in str(options[0]["material"]).lower():
            continue  # window tints need a glass material (OmniGlass), not an opaque OmniPBR colour
        name = _usd_name(menu.rstrip("s").lower()) + "_color"
        more[menu] = {"menu": name, "unity_material": options[0]["material"],
                      "paints": [{"name": _usd_name(o["name"]), "color": o["color"], "metallic": o["metallic"],
                                  "roughness": o["roughness"]} for o in options]}
        if menu in chosen:
            more[menu]["select"] = {name: _usd_name(chosen[menu])}
    return {"ok": True, "read_only": True, "catalog": str(catalogs[0]), "model": fields.get("modelName", "").strip('"'),
            "base_price": int(float(fields.get("basePrice") or 0)), "menus": summary, "defaults": chosen,
            **({} if brief is not False else {"options": menus}), "missing_options": missing, "configurator_args": args,
            "more_menus": more if brief is False else {
                m: {"menu": x["menu"], "unity_material": x["unity_material"], "options": len(x["paints"])}
                for m, x in more.items()},
            "next_step": "configurator_build(prim_path=<car>, paint_targets=[<body mesh paths>], **configurator_args) "
                         "previews the paint menu. Rims/calipers/interiors: brief=False gives more_menus with full "
                         "arguments; run configurator_build once per menu with those parts as paint_targets.",
            "colour_note": "Unity colour fields are sRGB; 'color' is converted to linear for USD shading."}
