"""The landing page's 3D picture: only real results, nothing from outside, calm for people who turn motion off."""

import re
from copy import deepcopy
from pathlib import Path

import pytest

from fermentiq.checks import run_checks
from fermentiq.hero import PEN, hero_html, picture_facts
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def review():
    record = parse_record(ROOT / "samples" / "sample_batch_record.pdf")
    return record, run_checks(record), analyze(record)


@pytest.fixture(scope="module")
def picture(review):
    return hero_html(picture_facts(*review))


def test_picture_loads_only_the_apps_own_fonts(picture):
    # no outside fonts, scripts, images or links: nothing about the visitor leaves the app
    assert not re.search(r"(src|href)\s*=", picture)
    assert "http" not in picture and "@import" not in picture
    files = re.findall(r"url\(([^)]*)\)", picture)
    assert files and all(name.startswith("app/static/fonts/") for name in files)
    assert all((ROOT / name.removeprefix("app/")).exists() for name in files)


def test_picture_respects_reduce_motion(picture):
    assert "prefers-reduced-motion: reduce" in picture
    assert "animation: none" in picture


def test_every_sheet_has_a_name_and_a_button(picture):
    assert picture.count("<button") == picture.count("<section") == 4
    assert picture.count("<section") == len(re.findall(r'<section [^>]*aria-label="[^"]+"', picture))


def test_numbers_in_the_picture_come_from_the_review(review, picture):
    _, findings, kin = review
    assert f"{len(findings)} findings" in picture
    for severity, count in findings["severity"].value_counts().items():
        assert f"<b>{count}</b> {severity}" in picture
    assert f"{kin['mu_max']['mu_max_per_h']:.2f} h⁻¹" in picture
    assert f"{kin['mu_max']['doubling_time_min']:.0f} min" in picture


def test_the_handwritten_correction_is_a_real_one(review):
    fix = picture_facts(*review)["fix"]
    tube_with_pellet, tube = (float(weight) for weight in fix["sum"].split(" − "))
    assert fix["correct"] == f"{tube_with_pellet - tube:.4f} g"
    assert fix["recorded"] != fix["correct"]
    assert fix["sample"] == 3  # not sample 2: its weights give less than nothing, so there is no right number to write
    assert set("0123456789.") <= set(PEN)  # every digit can be written


def test_picture_survives_a_record_without_problems_and_hostile_text(review):
    record, findings, kin = deepcopy(review[0]), review[1], review[2]
    assert "Pass" in hero_html(picture_facts(record, findings.iloc[:0], kin))
    script = "<script>alert(1)</script>"
    record.header.update(organism=script, equipment=script)
    record.signatures["operator"] = script
    record.pellets["raw_tube_g"] = script
    assert "<script>alert" not in hero_html(picture_facts(record, findings, kin))
