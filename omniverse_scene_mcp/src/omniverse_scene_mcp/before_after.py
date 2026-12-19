"""before_after helpers: one page that shows a viewport picture before and after an edit, where in the picture it
changed, and the .usda lines the edit wrote (each explained). The router tools before_after_start / before_after_finish
take the pictures and call click_snapshot / click_changes; this module only words and builds the page (testable
without an app). Good for learning ("what did that click really do?") and for showing a change to someone else.
"""
from __future__ import annotations

import html
import os
from typing import Any

_ROWS = ("top", "upper middle", "lower middle", "bottom")
_COLUMNS = ("left", "centre-left", "centre-right", "right")


def where_changed(regions: list[dict[str, Any]], changed_percent: float | None) -> str:
    """Plain words for render_compare's 4x4 regions: where in the picture most pixels changed."""
    if not changed_percent:
        return "The two pictures are identical: the edit does not show from this camera (hidden by a stronger " \
               "layer, outside the view, or invisible)."
    ranked = sorted(regions, key=lambda r: r.get("changed_percent", 0), reverse=True)
    strong = [r for r in ranked if r.get("changed_percent", 0) >= max(5.0, ranked[0]["changed_percent"] / 2)]
    if not strong:  # a tiny change (seen 2026-12-19: 0.06%) passes no 5% bar: name the areas that changed most
        strong = [r for r in ranked if r.get("changed_percent", 0) > 0][:3]
    if not strong:
        return f"{changed_percent:.1f}% of the pixels changed, spread too thinly to point at one area."
    places = [f"{_ROWS[r['row']]} {_COLUMNS[r['column']]}" for r in strong[:3]]
    spread = "all over the picture" if len(strong) >= 10 else "mostly at the " + ", ".join(places)
    return f"{changed_percent:.1f}% of the pixels changed, {spread}."


def _lines(changes: dict[str, Any] | None) -> list[str]:
    rows = []
    for layer in (changes or {}).get("changes", []):
        rows.append(f"<h3>{html.escape(str(layer.get('layer')))}"
                    f"{' (not saved yet)' if layer.get('dirty') else ''}</h3>")
        if layer.get("means"):
            rows.append(f"<p>{html.escape(str(layer['means']))}</p>")
        items = []
        for line in layer.get("lines", []):
            sign = "+" if line.get("change") == "added" else "-"
            means = f"<span class='means'>{html.escape(str(line['means']))}</span>" if line.get("means") else ""
            items.append(f"<li><code>{sign} {html.escape(str(line.get('text', '')).strip())}</code>{means}</li>")
        if items:
            rows.append("<ul>" + "".join(items) + "</ul>")
    return rows or ["<p>No layer text changed since the first picture.</p>"]


def page_html(before: str, after: str, title: str, where: str, changes: dict[str, Any] | None) -> str:
    """The comparison page; image paths are made relative to the page's folder."""
    rel_before, rel_after = os.path.basename(before), os.path.basename(after)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 24px; max-width: 1400px; }}
.pair {{ display: flex; gap: 16px; flex-wrap: wrap; }}
figure {{ margin: 0; flex: 1 1 480px; }}
figure img {{ width: 100%; border: 1px solid #999; }}
figcaption {{ font-weight: bold; margin-bottom: 4px; }}
code {{ font-size: 13px; }}
li {{ margin: 4px 0; }}
.means {{ display: block; margin-left: 16px; font-size: 13px; }}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p>{html.escape(where)}</p>
<div class="pair">
<figure><figcaption>Before</figcaption><img src="{html.escape(rel_before)}" alt="viewport before the edit"></figure>
<figure><figcaption>After</figcaption><img src="{html.escape(rel_after)}" alt="viewport after the edit"></figure>
</div>
<h2>What the edit wrote (per layer)</h2>
{''.join(_lines(changes))}
</body></html>
"""
