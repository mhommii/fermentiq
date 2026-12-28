import sys

import pytest


@pytest.fixture
def keep_loaded_modules():
    """app.py may drop and re-import the fermentiq modules; put the originals back for the other tests."""
    saved = {name: module for name, module in sys.modules.items() if name.split(".")[0] == "fermentiq"}
    yield
    for name in [n for n in sys.modules if n.split(".")[0] == "fermentiq"]:
        del sys.modules[name]
    sys.modules.update(saved)
