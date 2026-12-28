"""app.py must always run the code that is deployed, for every visitor, also when several arrive at once."""

import asyncio
import http.client
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.testing.v1 import AppTest
from tornado.websocket import websocket_connect

APP = Path(__file__).resolve().parents[1] / "app.py"
VISITORS = 8


def test_app_reloads_stale_package_modules(keep_loaded_modules):
    # after a deploy the server may still hold the previous fermentiq modules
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


def test_the_process_that_reads_a_pdf_does_not_run_the_app_again():
    # that process is a fresh Python which imports app.py under another name
    code = "import runpy, sys; runpy.run_path('app.py', run_name='__mp_main__'); sys.exit('streamlit' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=APP.parent).returncode == 0


async def visit(port):
    """Open the app once, the way a browser does. Returns how many errors it showed and the labels of the buttons."""
    page = await websocket_connect(f"ws://localhost:{port}/_stcore/stream", subprotocols=["streamlit"])
    hello = BackMsg()
    hello.rerun_script.query_string = ""
    await page.write_message(hello.SerializeToString(), binary=True)
    errors, buttons = 0, []
    while True:
        message = ForwardMsg.FromString(await page.read_message())
        element = message.delta.new_element
        if element.WhichOneof("type") == "exception":
            errors += 1
        elif element.WhichOneof("type") == "button":
            buttons.append(element.button.label)
        if message.WhichOneof("type") == "script_finished":
            page.close()
            return errors, buttons


async def visit_together(port):
    return await asyncio.wait_for(asyncio.gather(*(visit(port) for _ in range(VISITORS))), timeout=60)


def slow_copy(folder):
    """The app with code that takes a moment to load, as on a server that has just started."""
    for name in ("app.py", "fermentiq", "samples", "static", ".streamlit"):
        source = APP.parent / name
        if source.exists():
            (shutil.copytree if source.is_dir() else shutil.copy)(source, folder / name)
    with open(folder / "fermentiq" / "__init__.py", "a") as code:
        code.write("\nimport time\ntime.sleep(0.5)\n")
    return folder / "app.py"


def is_up(port):
    try:
        connection = http.client.HTTPConnection("localhost", port, timeout=2)
        connection.request("GET", "/_stcore/health")
        return connection.getresponse().status == 200
    except OSError:
        return False


def test_visitors_who_arrive_together_all_get_the_page(tmp_path):
    app = slow_copy(tmp_path)
    with socket.socket() as free:
        free.bind(("localhost", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", str(app), "--server.headless=true", f"--server.port={port}",
         "--server.fileWatcherType=none"], cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 40
        while not is_up(port):
            assert server.poll() is None and time.monotonic() < deadline, "the server didn't start"
            time.sleep(0.1)
        for errors, buttons in asyncio.run(visit_together(port)):  # nobody has loaded the code before them
            assert not errors
            assert "Try the sample record" in buttons
    finally:
        server.kill()
        server.wait()
