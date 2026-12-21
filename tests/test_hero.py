"""The landing page's 3D picture must stay self-contained and calm for people who turn motion off."""

import re

from fermentiq.hero import HERO_HTML, hero_html


def test_hero_loads_nothing_from_outside():
    # no outside fonts, scripts, images or links: nothing about the visitor leaves the app
    assert not re.search(r"(src|href)\s*=", HERO_HTML)
    assert "http" not in HERO_HTML and "@import" not in HERO_HTML and "url(" not in HERO_HTML


def test_hero_respects_reduce_motion():
    assert "prefers-reduced-motion: reduce" in HERO_HTML
    assert "animation: none" in HERO_HTML


def test_hero_has_real_buttons_and_a_text_description():
    assert HERO_HTML.count("<button") == 2
    assert 'role="img"' in HERO_HTML and "aria-label=" in HERO_HTML
    assert hero_html() == HERO_HTML
