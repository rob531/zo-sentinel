"""Both dispute forms say, next to the explanation field, that the explanation is public."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("page,field", [("dispute_view.html", "why"), ("app/static/app.html", "dexp")])
def test_explanation_field_carries_the_public_notice(page, field):
    html = (ROOT / page).read_text(encoding="utf-8")
    tag = re.search(rf'<(?:textarea|input) id="{field}"[^>]*>', html).group(0)
    hint = re.search(r'aria-describedby="([^"]+)"', tag).group(1)
    text = re.search(rf'id="{hint}">([^<]+)<', html).group(1)
    assert "Your explanation will be public" in text
