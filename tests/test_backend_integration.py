"""Integration test: the dashboard against the real VoiceConnect backend.

The other dashboard tests use an in-memory stub. This module runs the actual FastAPI
application from the backend checkout, with a real SQLite database in a temp directory and
a synthetic service token, and drives the real dashboard in Chromium against it. That is
what proves the client/server authentication contract rather than only the client half.

Synthetic data only: a throwaway database, a generated token, no production credentials.

Backend location: $VC_BACKEND_REPO, else a sibling checkout ../optus-voiceconnect.
Tests are skipped when the backend is not present.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
CHROMIUM = os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium")
BACKEND = Path(os.environ.get("VC_BACKEND_REPO", ROOT.parent / "optus-voiceconnect"))
TOKEN = "synthetic-service-token-" + os.urandom(6).hex()


def free_port() -> int:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def backend():
    app = BACKEND / "backend" / "app.py"
    if not app.exists():
        pytest.skip(f"backend not available at {app}")
    workdir = Path(tempfile.mkdtemp(prefix="vc_backend_int_"))
    (workdir / "backend").mkdir()
    (workdir / "frontend").mkdir()
    (workdir / "backend" / "app.py").write_bytes(app.read_bytes())
    port = free_port()
    env = dict(os.environ)
    env.update({
        "VC_PORT": str(port),
        "VC_HOST": "127.0.0.1",
        "VC_API_TOKEN": TOKEN,
        "VC_ENGINE_URL": "http://127.0.0.1:9",     # engine calls are not under test
        "VC_CORS_ORIGINS": "*",
    })
    proc = subprocess.Popen([sys.executable, str(workdir / "backend" / "app.py")],
                            cwd=str(workdir), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/health", timeout=1) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.3)
    else:
        proc.terminate()
        pytest.fail("backend did not start")
    yield {"base": base, "proc": proc, "workdir": workdir}
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="session")
def static_site():
    import functools
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0),
                                 functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox"])
        yield b
        b.close()


def open_dashboard(browser, static_site, api_base, token=None):
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    script = ("sessionStorage.setItem('vcOk','1');"
              f"localStorage.setItem('vc_api','{api_base}');")
    if token is not None:
        script += f"sessionStorage.setItem('vc_token','{token}');"
    ctx.add_init_script(script)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_selector("#view-overview", state="attached")
    return ctx, pg


def test_backend_rejects_requests_without_a_token(backend):
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(backend["base"] + "/agents", timeout=5)
    assert err.value.code == 401


def test_backend_accepts_the_service_token(backend):
    req = urllib.request.Request(backend["base"] + "/agents",
                                 headers={"Authorization": "Bearer " + TOKEN})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200
        agents = json.loads(r.read())
        assert isinstance(agents, list), agents      # the app seeds demo agents on first run


def test_dashboard_reads_from_the_real_backend(browser, static_site, backend):
    ctx, pg = open_dashboard(browser, static_site, backend["base"], TOKEN)
    try:
        pg.wait_for_timeout(1500)
        pill = pg.inner_text("#healthPill").lower()
        assert pill.startswith("healthy"), pill   # the suffix names the LLM mode, not reachability
        assert "token" in pg.inner_text("#tokenState").lower()
        assert not pg.errors, pg.errors
    finally:
        ctx.close()


def test_dashboard_creates_an_agent_through_the_real_api(browser, static_site, backend):
    ctx, pg = open_dashboard(browser, static_site, backend["base"], TOKEN)
    try:
        pg.click('#nav .tab[data-view="agents"]')
        pg.wait_for_selector("#view-agents.active")
        pg.fill("#agName", "Integration Reception")
        pg.fill("#agGreeting", "Hello, OPTUS integration test.")
        pg.fill("#agPrompt", "You are a receptionist.")
        pg.click("text=Save Agent")
        pg.wait_for_timeout(1200)
        req = urllib.request.Request(backend["base"] + "/agents",
                                     headers={"Authorization": "Bearer " + TOKEN})
        with urllib.request.urlopen(req, timeout=5) as r:
            agents = json.loads(r.read())
        assert any(a["name"] == "Integration Reception" for a in agents), \
            (agents, pg.inner_text("#toasts"))
    finally:
        ctx.close()


def test_dashboard_without_a_token_is_refused(browser, static_site, backend):
    ctx, pg = open_dashboard(browser, static_site, backend["base"], None)
    try:
        pg.wait_for_timeout(1500)
        pill = pg.inner_text("#healthPill").lower()
        assert "unauthor" in pill or "offline" in pill or "token" in pill, pill
        assert "Loading" in pg.inner_text("#agentList") or pg.inner_text("#agentList").strip() == "", \
            "agent list rendered without credentials"
    finally:
        ctx.close()


def test_dashboard_with_a_wrong_token_is_refused(browser, static_site, backend):
    ctx, pg = open_dashboard(browser, static_site, backend["base"], "definitely-wrong")
    try:
        pg.wait_for_timeout(1500)
        pill = pg.inner_text("#healthPill").lower()
        assert "unauthor" in pill or "offline" in pill, pill
    finally:
        ctx.close()
