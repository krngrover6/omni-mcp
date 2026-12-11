"""guide_cards: question + Answer box pairs from reading guides."""
from __future__ import annotations

import tempfile
from pathlib import Path

from omniverse_scene_mcp import guide_cards as g

PAGE = """<html><body>
<div class="box say"><b class="t">Say it back</b> A sentence with no answer box after it.</div>
<div class="box say"><b class="t">Guess first</b> How many prototypes for <code>4</code> boxes? A) 1, B) 4.</div>
<div class="box ans"><b class="t">Answer</b> A) 1.<br>They share it.</div>
<p>text</p>
<div class="box exam"><b class="t">Guess first</b> Which is read-only: the proxy or the top prim?</div>
<div class="box ans"><b class="t">Answer</b> The proxy &amp; its children.</div>
</body></html>"""


def test_pairs_skip_unanswered_boxes_and_accept_exam_boxes():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "19_Test_Guide.html").write_text(PAGE, encoding="utf-8")
        (Path(tmp) / "_19_template.html").write_text(PAGE, encoding="utf-8")  # templates are not guides
        listing = g.guide_cards(guides_root=tmp)
        assert listing["total"] == 2 and listing["guides"][0]["guide"] == 19
        r = g.guide_cards(19, guides_root=tmp)
        assert r["tag"] == "guide-19" and r["cards"] == 2 and "next_step" in r
        first, second = r["preview"]
        assert first["front"] == "How many prototypes for 4 boxes? A) 1, B) 4."
        assert first["back"] == "A) 1. They share it."
        assert second["back"] == "The proxy & its children."
        assert not g.guide_cards("nothing", guides_root=tmp)["ok"]
