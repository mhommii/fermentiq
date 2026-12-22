"""The app's own colors must match the landing page's 3D picture, so it reads as one dark page."""

import tomllib
from pathlib import Path

from fermentiq.hero import HERO_HTML
from fermentiq.style import THEMES

CONFIG = tomllib.loads((Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml").read_text())["theme"]


def test_app_is_dark_like_the_landing_picture():
    assert CONFIG["base"] == "dark"
    assert CONFIG["backgroundColor"] in HERO_HTML  # no light frame around the 3D picture


def test_app_uses_the_modern_report_palette():
    modern = THEMES["modern"]
    assert CONFIG["backgroundColor"] == modern.page
    assert CONFIG["secondaryBackgroundColor"] == modern.surface
    assert CONFIG["textColor"] == modern.ink
