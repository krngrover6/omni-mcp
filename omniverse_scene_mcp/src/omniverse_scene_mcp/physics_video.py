"""Helpers for physics_to_video: turn the PNG frames into an animated GIF and a flip-book page.

Why (cloth car-cover reveal, 2026-10-31; rain-on-car project): Movie Capture renders its own timeline and does NOT
run physics, so the cloth froze. physics_to_video (router tool) steps PhysX itself, takes one viewport screenshot
per step and saves the frames; these helpers then build:
- an animated GIF (Pillow; this laptop has none in the router's Python, so the copy bundled with Isaac Sim 6.1 is
  used: extscache/omni.kit.pip_archive-*/pip_prebundle, a cp312 build like the router's Python);
- flipbook.html, a self-contained page that plays the PNGs at the chosen speed (always works, no library).
An MP4 needs ffmpeg, which is not installed: the result says how to make one from the PNGs if wanted.
"""

from __future__ import annotations

import glob
import html
import os
import sys
from pathlib import Path
from typing import Any

from .kit_index import newest_folder

_WS = Path(__file__).resolve().parents[3]
_ISAAC = _WS / newest_folder(_WS, "isaacsim-", "isaacsim-6.1.0") / "extscache"


def pillow() -> Any:
    try:
        from PIL import Image  # noqa: PLC0415

        return Image
    except ImportError:
        pass
    for folder in sorted(glob.glob(str(_ISAAC / "omni.kit.pip_archive-*" / "pip_prebundle"))):
        if folder not in sys.path:
            sys.path.append(folder)  # appended: never shadows the router's own packages
        try:
            from PIL import Image  # noqa: PLC0415

            return Image
        except ImportError:
            continue
    return None


def make_gif(frames: list[str], out_path: str, fps: float = 20.0, max_width: int = 640) -> dict[str, Any]:
    image_module = pillow()
    if image_module is None:
        return {"ok": False, "error": "Pillow is not available (neither installed nor in the Isaac folder)"}
    images = []
    for path in frames:
        with image_module.open(path) as img:
            img = img.convert("RGB")
            if img.width > max_width:
                img = img.resize((max_width, round(img.height * max_width / img.width)))
            images.append(img.convert("P", palette=image_module.Palette.ADAPTIVE, colors=128))
    if not images:
        return {"ok": False, "error": "no frames"}
    images[0].save(out_path, save_all=True, append_images=images[1:], duration=round(1000 / max(fps, 1)), loop=0,
                   optimize=True)
    return {"ok": True, "path": out_path, "frames": len(images), "size_mb": round(os.path.getsize(out_path) / 1e6, 2)}


def flipbook_html(frames: list[str], out_path: str, fps: float = 20.0, title: str = "Physics run") -> str:
    names = [os.path.basename(f) for f in frames]
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{background:#111;color:#ddd;font:14px sans-serif;text-align:center}}img{{max-width:96vw}}</style></head>
<body><h3>{html.escape(title)}</h3><img id="f" src="{names[0] if names else ''}"><p>
<button onclick="p=!p">play / pause</button> <input id="s" type="range" min="0" max="{max(len(names) - 1, 0)}" value="0"
oninput="i=+this.value;show()"> <span id="n"></span></p>
<script>const n={names!r};let i=0,p=true;const f=document.getElementById('f'),s=document.getElementById('s');
function show(){{f.src=n[i];s.value=i;document.getElementById('n').textContent=(i+1)+' / '+n.length}}
setInterval(()=>{{if(p&&n.length){{i=(i+1)%n.length;show()}}}},{round(1000 / max(fps, 1))});show();</script>
</body></html>"""
    Path(out_path).write_text(page, encoding="utf-8")
    return out_path
