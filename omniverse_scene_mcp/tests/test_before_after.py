"""before_after: plain words for where the picture changed, and a page with both pictures and the explained lines."""

from __future__ import annotations

from omniverse_scene_mcp import before_after


def test_where_changed_words():
    assert "identical" in before_after.where_changed([], 0)
    regions = [{"row": 0, "column": 0, "changed_percent": 40.0}, {"row": 3, "column": 3, "changed_percent": 1.0}]
    text = before_after.where_changed(regions, 3.2)
    assert text.startswith("3.2%") and "top left" in text and "bottom right" not in text
    everywhere = [{"row": r, "column": c, "changed_percent": 50.0} for r in range(4) for c in range(4)]
    assert "all over" in before_after.where_changed(everywhere, 50.0)


def test_page_lists_lines_and_escapes():
    changes = {"changes": [{"layer": "day04_layout.usda", "dirty": True, "lines": [
        {"change": "added", "text": '    double radius = 90', "means": "radius of the <sphere>"},
        {"change": "removed", "text": "    double radius = 30"}]}]}
    page = before_after.page_html("C:/x/before.png", "C:/x/after.png", "Before / after: ball", "3% changed", changes)
    assert 'src="before.png"' in page and 'src="after.png"' in page
    assert "+ double radius = 90" in page and "- double radius = 30" in page and "(not saved yet)" in page
    assert "&lt;sphere&gt;" in page and "<sphere>" not in page
    assert "No layer text changed" in before_after.page_html("b.png", "a.png", "t", "w", None)
