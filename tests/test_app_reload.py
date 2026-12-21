"""After a deploy the server may still hold the previous fermentiq modules; app.py must load the new code."""

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture(autouse=True)
def keep_loaded_modules():
    """app.py may drop and re-import the fermentiq modules; put the originals back for the other tests."""
    saved = {name: module for name, module in sys.modules.items() if name.split(".")[0] == "fermentiq"}
    yield
    for name in [n for n in sys.modules if n.split(".")[0] == "fermentiq"]:
        del sys.modules[name]
    sys.modules.update(saved)


def test_app_reloads_stale_package_modules():
    import fermentiq
    import fermentiq.report as report

    # pretend the server still holds an older report.py, from before sort_by_sample existed
    stale_function = report.sort_by_sample
    del report.sort_by_sample
    fermentiq.code_stamp = ("an older deploy",)
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        assert not app.exception, app.exception
        assert app.button(key="try_sample").label == "Try the sample record"  # the landing page rendered
    finally:
        report.sort_by_sample = stale_function


def test_sample_record_runs_in_the_app():
    app = AppTest.from_file(str(APP), default_timeout=120).run()
    app.button(key="try_sample").click().run()
    assert not app.exception, app.exception
    assert any("Needs review" in e.value for e in app.error)  # the verdict banner, on the same page


def test_landing_page_has_the_upload_box_in_the_main_area():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception, app.exception
    submit = app.button(key="submit")
    assert submit.label == "Submit your report"
    assert submit.disabled  # nothing to submit until a PDF is chosen
    assert not app.sidebar.button  # nothing to upload or start from in the side menu any more


def test_check_another_record_goes_back_to_the_landing_page():
    app = AppTest.from_file(str(APP), default_timeout=120).run()
    app.button(key="try_sample").click().run()
    app.button(key="check_another").click().run()
    assert not app.exception, app.exception
    assert app.button(key="submit").label == "Submit your report"
    assert not app.session_state["submitted"]
