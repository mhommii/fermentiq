"""Upload safety: only real PDFs, a page limit, and a time limit on parsing."""

import importlib.util
import multiprocessing.spawn
import sys
import threading
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fpdf import FPDF

from fermentiq.checks import run_checks
from fermentiq.safe_parse import (MAX_PAGES, MAX_PARALLEL, UNREADABLE, UploadRejected, check_pdf_bytes,
                                  parse_upload, run_in_child)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "sample_batch_record.pdf"


def blank_pdf(pages):
    pdf = FPDF()
    for _ in range(pages):
        pdf.add_page()
    return bytes(pdf.output())


def test_sample_parses_through_the_safe_path():
    record = parse_upload(SAMPLE.read_bytes(), "sample.pdf")
    assert record.process["used"].sum() == 9
    assert run_checks(record)["severity"].value_counts().to_dict() == {"critical": 4, "major": 10, "minor": 12}


def test_not_a_pdf_is_rejected():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000
    with pytest.raises(UploadRejected, match="isn't a PDF"):
        parse_upload(png, "photo.pdf")
    with pytest.raises(UploadRejected, match="isn't a PDF"):
        check_pdf_bytes(b"")


def test_too_many_pages_is_rejected():
    with pytest.raises(UploadRejected, match=f"{MAX_PAGES + 1} pages; the limit is {MAX_PAGES}"):
        parse_upload(blank_pdf(MAX_PAGES + 1), "huge.pdf")


def test_a_pdf_of_the_wrong_form_gets_a_plain_reason():
    with pytest.raises(UploadRejected, match="doesn't look like a BioFlo 120 batch record"):
        parse_upload(blank_pdf(2), "other.pdf")


def test_library_errors_stay_generic():
    # a library ValueError can quote bytes from the file; visitors must only see the generic message
    with pytest.raises(UploadRejected) as error:
        run_in_child(int, "secret-bytes-from-the-file", timeout_s=20)
    assert str(error.value) == f"{UNREADABLE}. Error code: ValueError"  # the type name only, never the text


def test_memory_hungry_parse_is_stopped():
    with pytest.raises(UploadRejected) as error:
        run_in_child(bytearray, 2 * 1024 ** 3, timeout_s=20)  # 2 GB, over the 1 GB of growth allowed
    assert str(error.value) == f"{UNREADABLE}. Error code: memory"


def test_memory_cap_is_on_top_of_start_up_size():
    # a machine where numpy reserves lots of address space at start-up must still parse normal files:
    # 300 MB (plus its copy for sending back) fits in the 1 GB of growth however big the child already is
    assert len(run_in_child(bytearray, 300 * 1024 ** 2, timeout_s=20)) == 300 * 1024 ** 2


def test_slow_parse_is_stopped():
    start = time.monotonic()
    with pytest.raises(UploadRejected, match="took too long"):
        run_in_child(time.sleep, 30, timeout_s=1)
    assert time.monotonic() - start < 10


@pytest.mark.parametrize("child_does, reason", [("raise SystemExit(1)", "Error code: crash"),
                                                ("import time; time.sleep(30)", "took too long")])
def test_a_reader_that_never_takes_the_file_is_not_waited_for(monkeypatch, child_does, reason):
    # The child dies, or hangs, before it reads anything. A real file is bigger than the 64 KB a pipe can hold.
    monkeypatch.setattr(multiprocessing.spawn, "get_command_line", lambda **kwargs: [sys.executable, "-c", child_does])
    answers = []

    def upload():
        for _ in range(MAX_PARALLEL + 1):  # one more than there are places: each must be free again for the next visitor
            try:
                run_in_child(len, b"0" * 700_000, timeout_s=1, queue_wait_s=0)
            except UploadRejected as error:
                answers.append(str(error))

    visitor = threading.Thread(target=upload, daemon=True)  # so that waiting without end fails this test only
    visitor.start()
    visitor.join(20)
    assert len(answers) == MAX_PARALLEL + 1
    assert all(reason in answer for answer in answers)


def test_production_config_keeps_browser_protections_on():
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    assert config["server"]["enableXsrfProtection"] is True
    assert config["server"]["enableCORS"] is True
    assert config["client"]["showErrorDetails"] == "none"


def test_parallel_parses_are_capped(monkeypatch):
    import fermentiq.safe_parse as sp
    monkeypatch.setattr(sp, "_slots", threading.BoundedSemaphore(1))
    sp._slots.acquire()  # someone else is parsing
    try:
        with pytest.raises(UploadRejected, match="busy"):
            run_in_child(time.sleep, 0, timeout_s=5, queue_wait_s=0.2)
    finally:
        sp._slots.release()
    assert run_in_child(abs, -3, timeout_s=20) == 3  # the slot is free again


def test_reading_works_where_memory_cannot_be_capped(monkeypatch):
    # Windows has no `resource` module: the app must still start there, and read a record
    monkeypatch.setitem(sys.modules, "resource", None)
    spec = importlib.util.find_spec("fermentiq.safe_parse")
    windows = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(windows)
    sent = []
    file = SimpleNamespace(recv=lambda: (SAMPLE.read_bytes(), "sample.pdf", MAX_PAGES))
    answer = SimpleNamespace(send=sent.append, close=lambda: None)
    windows._child_main(file, answer, windows._parse_in_child, 1024 ** 3)
    status, record = sent[0]
    assert status == "ok" and record.process["used"].sum() == 9
