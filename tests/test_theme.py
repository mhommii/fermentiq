"""The app's own look: one dark page, readable text, and only fonts and the name in the public folder."""

import tomllib
from pathlib import Path

import pytest

from fermentiq.exports import SEVERITY_COLORS
from fermentiq.hero import TEMPLATE
from fermentiq.live_charts import PAGE
from fermentiq.style import THEMES

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
THEME = CONFIG["theme"]


def contrast(a, b):
    """WCAG contrast between two colors: 4.5 is the least for normal text."""
    def light(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_app_is_dark_like_the_landing_picture():
    assert THEME["base"] == "dark"
    assert THEME["backgroundColor"] in TEMPLATE.template  # no light frame around the 3D picture


def test_app_uses_the_modern_report_palette():
    modern = THEMES["modern"]
    assert THEME["backgroundColor"] == PAGE
    assert THEME["secondaryBackgroundColor"] == modern.surface
    assert THEME["textColor"] == modern.ink


def test_text_and_open_tabs_are_readable():
    for color in (THEME["textColor"], THEME["primaryColor"], THEME["linkColor"]):  # primary: open tab, chosen filter
        for behind in (THEME["backgroundColor"], THEME["secondaryBackgroundColor"]):
            assert contrast(color, behind) >= 4.5


@pytest.mark.parametrize("look", THEMES.values(), ids=THEMES.keys())
def test_every_look_of_the_report_is_readable(look):
    for color in (look.ink, look.ink_secondary, look.pen):
        assert contrast(color, look.surface) >= 4.5, color
    for color in (look.paper_ink, look.paper_pen):
        assert contrast(color, look.paper) >= 4.5, color
    for color in (*look.status.values(), look.muted):  # marks, boxes to tick and lines to sign on: 3 is the least
        assert contrast(color, look.surface) >= 3, color


def test_the_severities_in_the_excel_file_are_readable():
    assert all(contrast(f"#{color}", "#ffffff") >= 4.5 for color in SEVERITY_COLORS.values())


def test_fonts_are_served_by_the_app():
    assert CONFIG["server"]["enableStaticServing"]
    for face in THEME["fontFaces"]:
        assert face["url"].startswith("app/static/")
        assert (ROOT / face["url"].removeprefix("app/")).exists()


def test_public_folder_holds_only_fonts_the_name_and_the_sample():
    # everything in static/ can be opened by anyone, so nothing else belongs there. The sample is public already.
    files = {str(path.relative_to(ROOT / "static")) for path in (ROOT / "static").rglob("*") if path.is_file()}
    others = {name for name in files if not name.endswith(".woff2")}
    assert others == {"wordmark.svg", "fonts/OFL.txt", "sample_batch_record.pdf"}
