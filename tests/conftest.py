import os
import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))

CHROMIUM = os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium")


@pytest.fixture(scope="session")
def browser():
    """One Chromium for the whole run.

    Playwright's sync API installs its dispatcher loop on the calling thread, so a second
    sync_playwright() started while the first is still open raises "Sync API inside the
    asyncio loop". Every module used to declare its own copy of this fixture, which broke
    the combined run.
    """
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox"])
        yield b
        b.close()
