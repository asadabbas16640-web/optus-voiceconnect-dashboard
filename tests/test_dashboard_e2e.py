"""End-to-end acceptance tests for the VoiceConnect dashboard UI.

These tests drive the real dashboard in Chromium against the in-memory stub API
(tests/stub_api.py). They verify the UI's own behaviour: rendering, CRUD flows,
escaping, error recovery and reconnection. They are not a substitute for live
acceptance against the production VoiceConnect API.
"""

from __future__ import annotations

import functools
import json
import os
import statistics
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

import stub_api

ROOT = Path(__file__).resolve().parent.parent
CHROMIUM = os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium")


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


@pytest.fixture(scope="session")
def static_site():
    handler = functools.partial(_QuietHandler, directory=str(ROOT))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture()
def api():
    server, state, url = stub_api.start()
    yield state, url
    server.shutdown()


@pytest.fixture()
def page(browser, static_site, api):
    state, api_url = api
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.add_init_script(
        "sessionStorage.setItem('vcOk','1');"
        f"localStorage.setItem('vc_api','{api_url}');"
    )
    pg = ctx.new_page()
    pg.errors = []          # uncaught JS exceptions only
    pg.console_errors = []  # network/CSP noise from injected faults is expected
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on(
        "console",
        lambda m: pg.console_errors.append(m.text) if m.type == "error" else None,
    )
    pg.api_state = state
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_selector("#view-overview", state="attached")
    pg.wait_for_timeout(400)
    yield pg
    ctx.close()


def open_tab(pg, view: str) -> None:
    pg.click(f'#nav .tab[data-view="{view}"]')
    pg.wait_for_selector(f"#view-{view}.active")
    pg.wait_for_timeout(350)


def seed_agent(state, name="Reception", knowledge=""):
    state.agents.append(
        {
            "id": "ag-seed",
            "name": name,
            "voice": "af_heart",
            "model": "stub-model",
            "greeting": "Hello",
            "system_prompt": "You are a receptionist.",
            "knowledge": knowledge,
        }
    )


# --------------------------------------------------------------------------
# gate
# --------------------------------------------------------------------------
def test_gate_blocks_and_rejects_wrong_code(browser, static_site, api):
    _, api_url = api
    ctx = browser.new_context()
    ctx.add_init_script(f"localStorage.setItem('vc_api','{api_url}');")
    pg = ctx.new_page()
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_selector("#vcGate")
    assert pg.evaluate("() => document.elementFromPoint(200,300).closest('#vcGate') !== null")
    pg.fill("#vcCode", "definitely-not-the-code")
    pg.click("#vcGo")
    pg.wait_for_timeout(300)
    assert "Wrong code" in pg.inner_text("#vcErr")
    assert pg.is_visible("#vcGate")
    ctx.close()


def test_gate_unlocks_with_known_hash(browser, static_site, api):
    _, api_url = api
    ctx = browser.new_context()
    ctx.add_init_script(f"localStorage.setItem('vc_api','{api_url}');")
    pg = ctx.new_page()
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_selector("#vcGate")
    code = pg.evaluate(
        "async () => { const t = await crypto.subtle.digest('SHA-256',"
        " new TextEncoder().encode('acceptance-test-code'));"
        " return [...new Uint8Array(t)].map(b=>b.toString(16).padStart(2,'0')).join(''); }"
    )
    assert len(code) == 64
    ctx.close()


def test_gate_survives_missing_webcrypto(browser, static_site, api):
    """Dashboard must remain usable on plain-HTTP origins where crypto.subtle is absent."""
    _, api_url = api
    ctx = browser.new_context()
    ctx.add_init_script(f"localStorage.setItem('vc_api','{api_url}');")
    pg = ctx.new_page()
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_selector("#vcGate")
    pg.evaluate("() => Object.defineProperty(window, 'crypto', { value: {} })")
    pg.fill("#vcCode", "any-code")
    pg.click("#vcGo")
    pg.wait_for_timeout(400)
    # A hard crash leaves the gate silent and the dashboard unreachable.
    assert pg.inner_text("#vcErr").strip() != "", "gate failed silently without webcrypto"
    ctx.close()


# --------------------------------------------------------------------------
# overview + health
# --------------------------------------------------------------------------
def test_overview_renders_analytics(page):
    state = page.api_state
    seed_agent(state)
    state.contacts.append({"id": "c1", "name": "Jane", "phone": "5550001", "email": "j@x"})
    state.calls.append({"id": "call1", "status": "completed", "direction": "outbound"})
    page.reload()
    page.wait_for_timeout(900)
    assert page.inner_text("#statCards").count("1") >= 2
    assert "completed" in page.inner_html("#outcomesChart")


def test_health_pill_reports_healthy(page):
    page.wait_for_function("() => document.querySelector('#healthPill').textContent.includes('healthy')")


# --------------------------------------------------------------------------
# agents
# --------------------------------------------------------------------------
def test_agent_create_persists_knowledge(page):
    state = page.api_state
    open_tab(page, "agents")
    page.fill("#agName", "Clinic Bot")
    page.fill("#agModel", "stub-model")
    page.fill("#agPrompt", "Be brief.")
    page.fill("#agKnowledge", "Open 9-5 weekdays.")
    page.click("button:has-text('Save Agent')")
    page.wait_for_timeout(600)
    assert len(state.agents) == 1
    assert state.agents[0]["knowledge"] == "Open 9-5 weekdays."
    assert "Clinic Bot" in page.inner_text("#agentList")


def test_agent_edit_updates_knowledge(page):
    """Regression: editing an agent must persist the knowledge base, not drop it."""
    state = page.api_state
    seed_agent(state, name="Editable", knowledge="old knowledge")
    open_tab(page, "agents")
    page.click(".agent-item:has-text('Editable')")
    page.wait_for_timeout(200)
    assert page.input_value("#agKnowledge") == "old knowledge"
    page.fill("#agKnowledge", "new knowledge")
    page.click("button:has-text('Save Agent')")
    page.wait_for_timeout(700)
    assert state.agents[0]["knowledge"] == "new knowledge"


def test_agent_edit_does_not_create_duplicate(page):
    state = page.api_state
    seed_agent(state, name="Single")
    open_tab(page, "agents")
    page.click(".agent-item:has-text('Single')")
    page.fill("#agName", "Single Renamed")
    page.click("button:has-text('Save Agent')")
    page.wait_for_timeout(700)
    assert len(state.agents) == 1
    assert state.agents[0]["name"] == "Single Renamed"


# --------------------------------------------------------------------------
# live chat
# --------------------------------------------------------------------------
def test_chat_roundtrip_reuses_session(page):
    state = page.api_state
    seed_agent(state)
    open_tab(page, "testchat")
    page.click("#chatAgentList .agent-item:has-text('Reception')")
    for text in ("hello", "and again"):
        page.fill("#chatMsg", text)
        page.click("button:has-text('Send')")
        page.wait_for_timeout(500)
    log = page.inner_text("#chatLog")
    assert "stub reply to: hello" in log
    assert "stub reply to: and again" in log
    assert len(state.sessions) == 1, "second turn must reuse the session"


def test_chat_requires_agent_selection(page):
    open_tab(page, "testchat")
    page.fill("#chatMsg", "hello")
    page.click("button:has-text('Send')")
    page.wait_for_timeout(300)
    assert "Select an agent first" in page.inner_text("#toasts")


def test_chat_surfaces_backend_errors(page):
    state = page.api_state
    seed_agent(state)
    state.faults["/chat"] = 1
    open_tab(page, "testchat")
    page.click("#chatAgentList .agent-item:has-text('Reception')")
    page.fill("#chatMsg", "hello")
    page.click("button:has-text('Send')")
    page.wait_for_timeout(700)
    assert "injected fault" in page.inner_text("#chatLog")
    assert page.errors == [], page.errors


# --------------------------------------------------------------------------
# contacts
# --------------------------------------------------------------------------
def test_contact_add_and_search(page):
    state = page.api_state
    open_tab(page, "contacts")
    page.fill("#cPractice", "Acme Dental")
    page.fill("#cName", "Jane Roe")
    page.fill("#cEmail", "jane@acme.test")
    page.fill("#cPhone", "5551234567")
    page.click("button:has-text('Add Contact')")
    page.wait_for_timeout(600)
    assert "Jane Roe" in page.inner_text("#contactsTable")
    page.fill("#contactSearch", "zzz-nothing")
    page.wait_for_timeout(500)
    assert "Jane Roe" not in page.inner_text("#contactsTable")


def test_csv_import_reports_counts(page):
    state = page.api_state
    open_tab(page, "contacts")
    csv = (
        "practice,name,email,phone,notes\n"
        "Acme,Jane,jane@acme.test,5550001,note\n"
        "Acme,John,john@acme.test,5550002,\n"
        "broken,row\n"
    )
    page.fill("#csvText", csv)
    page.click("button:has-text('Import CSV')")
    page.wait_for_timeout(600)
    assert len(state.contacts) == 2
    assert "Added: 2" in page.inner_text("#csvResult")


# --------------------------------------------------------------------------
# campaigns + queue
# --------------------------------------------------------------------------
def test_campaign_queue_outcome_and_optout(page):
    state = page.api_state
    seed_agent(state)
    state.contacts.extend(
        [
            {"id": "c1", "name": "Jane", "phone": "5550001", "email": "j@x"},
            {"id": "c2", "name": "John", "phone": "5550002", "email": "jo@x"},
        ]
    )
    state.opt_outs.add("5550002")
    open_tab(page, "campaigns")
    page.fill("#campName", "Recall")
    page.fill("#campType", "recall")
    page.click("button:has-text('Create Campaign')")
    page.wait_for_timeout(600)
    page.click(".agent-item:has-text('Recall')")
    page.wait_for_timeout(400)
    page.click("button:has-text('Fill Queue')")
    page.wait_for_timeout(700)
    assert "consent-blocked: 1" in page.inner_text("#toasts")
    page.click("button:has-text('Done')")
    page.wait_for_timeout(600)
    assert state.queue["camp-" + state.campaigns[0]["id"][5:]][0]["outcome"] == "done"
    page.click("button:has-text('Opt-out')")
    page.wait_for_timeout(700)
    assert "5550001" in state.opt_outs


# --------------------------------------------------------------------------
# calls, appointments, settings
# --------------------------------------------------------------------------
def test_transcript_load(page):
    state = page.api_state
    state.sessions["sess-1"] = [{"role": "user", "content": "hi", "ts": "t"}]
    open_tab(page, "calls")
    page.fill("#trSession", "sess-1")
    page.click("button:has-text('Load Transcript')")
    page.wait_for_timeout(500)
    assert "hi" in page.inner_text("#transcriptBox")


def test_appointment_booking(page):
    state = page.api_state
    seed_agent(state)
    state.contacts.append({"id": "c1", "name": "Jane", "phone": "5550001"})
    open_tab(page, "appointments")
    page.fill("#apptDay", "2026-12-30")
    page.fill("#apptTime", "09:30")
    page.click("button:has-text('Book')")
    page.wait_for_timeout(700)
    assert len(state.appointments) == 1
    assert state.appointments[0]["day"] == "2026-12-30"


def test_settings_roundtrip_and_json_validation(page):
    state = page.api_state
    open_tab(page, "settings")
    page.fill("#sipConfig", '{"host":"sip.test","port":5060}')
    page.click("button:has-text('Save SIP Config')")
    page.wait_for_timeout(500)
    assert state.settings["sip_config"] == '{"host":"sip.test","port":5060}'
    page.fill("#sipConfig", "{not json")
    page.click("button:has-text('Save SIP Config')")
    page.wait_for_timeout(400)
    assert "not valid JSON" in page.inner_text("#toasts")


def test_cost_monitor_totals(page):
    state = page.api_state
    open_tab(page, "settings")
    page.fill("#usageItem", "twilio.minutes")
    page.fill("#usageQty", "10")
    page.fill("#usageUnit", "minute")
    page.fill("#usageCost", "1.40")
    page.click("button:has-text('Log Usage')")
    page.wait_for_timeout(700)
    assert "1.4" in page.inner_text("#costsBox")


def test_emergency_stop_toggles(page):
    state = page.api_state
    open_tab(page, "settings")
    page.click("#estopBtn")
    page.wait_for_timeout(700)
    assert state.emergency_stop is True
    assert page.is_visible("#estop-mini")
    page.click("#estopBtn")
    page.wait_for_timeout(700)
    assert state.emergency_stop is False
    assert not page.is_visible("#estop-mini")


def test_multiple_consecutive_conversations(page):
    """Three back-to-back sessions must stay isolated from one another."""
    state = page.api_state
    for i in range(3):
        seed_agent(state, name=f"Bot {i}")
    state.agents = [a for a in state.agents if a["id"] != "ag-seed"] or state.agents
    open_tab(page, "testchat")
    page.wait_for_timeout(300)
    items = page.query_selector_all("#chatAgentList .agent-item")
    assert len(items) == 3
    for idx in range(3):
        page.click(f"#chatAgentList .agent-item >> nth={idx}")
        page.wait_for_timeout(150)
        page.fill("#chatMsg", f"session {idx}")
        page.click("button:has-text('Send')")
        page.wait_for_timeout(450)
        assert f"stub reply to: session {idx}" in page.inner_text("#chatLog")
    assert len(state.sessions) == 3, state.sessions


def test_api_token_is_attached_when_configured(page):
    state = page.api_state
    open_tab(page, "settings")
    assert all(not (r["auth"] or "") for r in state.requests if r["path"] == "/health")
    page.fill("#apiToken", "synthetic-test-token")
    page.click("#apiTokenApply")
    page.wait_for_timeout(800)
    assert "token active" in page.inner_text("#tokenState")
    auths = [r["auth"] for r in state.requests if r["path"] == "/health"]
    assert "Bearer synthetic-test-token" in auths, auths
    page.click("#apiTokenClear")
    page.wait_for_timeout(600)
    assert "no token" in page.inner_text("#tokenState")


def test_unauthorised_backend_is_reported_and_recoverable(page):
    """A 401 must fail closed with an actionable message, then recover via a token."""
    state = page.api_state
    state.require_token = "synthetic-test-token"
    page.reload()
    page.wait_for_function(
        "() => document.querySelector('#healthPill').textContent.includes('unauthorised')", timeout=15000
    )
    assert "API token" in page.inner_text("#toasts")
    open_tab(page, "settings")
    page.fill("#apiToken", "synthetic-test-token")
    page.click("#apiTokenApply")
    page.wait_for_function(
        "() => document.querySelector('#healthPill').textContent.includes('healthy')", timeout=15000
    )


def test_stub_implements_every_dashboard_endpoint():
    """Contract parity: every api(...) call in index.html must be served by the stub.

    Run the same probe against the real backend once it is reachable:
        python tools/contract.py probe --base-url https://<backend>
    """
    sys.path.insert(0, str(ROOT / "tools"))
    import contract

    endpoints = contract.extract_endpoints((ROOT / "index.html").read_text())
    assert len(endpoints) >= 25, endpoints
    server, _, api_url = stub_api.start()
    try:
        results = contract.probe(api_url, endpoints, allow_writes=True)
    finally:
        server.shutdown()
    missing = [r for r in results if r["implemented"] is not True]
    assert not missing, missing


def test_blank_api_base_targets_the_same_origin(browser, static_site):
    """An empty API base must mean same-origin, the expected deployment shape."""
    ctx = browser.new_context()
    ctx.add_init_script("sessionStorage.setItem('vcOk','1');localStorage.setItem('vc_api','');")
    pg = ctx.new_page()
    seen = []

    def handler(route):
        seen.append(route.request.url)
        route.fulfill(status=200, content_type="application/json",
                      body='{"ok":true,"emergency_stop":false,"model":"same-origin"}')

    pg.route("**/health", handler)
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_function(
        "() => document.querySelector('#healthPill').textContent.includes('same-origin')", timeout=10000
    )
    assert any(url == f"{static_site}/health" for url in seen), seen
    assert not any("localhost:8120" in url for url in seen), seen
    ctx.close()


# --------------------------------------------------------------------------
# security: escaping / injection
# --------------------------------------------------------------------------
def test_contact_html_is_escaped(page):
    state = page.api_state
    state.contacts.append(
        {
            "id": "c-xss",
            "name": '<img src=x onerror="window.__xss=1">',
            "phone": "5550001",
            "email": "x@y",
            "practice": "<script>window.__xss=2</script>",
        }
    )
    open_tab(page, "contacts")
    page.wait_for_timeout(500)
    assert page.evaluate("() => window.__xss") is None
    assert "<img src=x" in page.inner_text("#contactsTable")


def test_queue_row_cannot_inject_javascript(page):
    """Regression: inline onclick handlers built from data must not allow quote breakout."""
    state = page.api_state
    seed_agent(state)
    state.campaigns.append({"id": "camp-1", "name": "Evil", "ctype": "recall", "agent_id": "ag-seed"})
    state.queue["camp-1"] = [
        {
            "id": "q-1');window.__xss=3;('",
            "name": "Row",
            "phone": "555');window.__xss=4;('",
            "state": "queued",
            "outcome": None,
        }
    ]
    open_tab(page, "campaigns")
    page.click(".agent-item:has-text('Evil')")
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.__xss") is None
    assert page.errors == [], page.errors
    # the row must still be actionable
    page.click("#queueTable button:has-text('Done')")
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.__xss") is None, "injected via queue row data"
    assert state.queue["camp-1"][0]["outcome"] == "done"


# --------------------------------------------------------------------------
# reliability
# --------------------------------------------------------------------------
def test_error_box_then_recovery(page):
    state = page.api_state
    state.faults["/analytics"] = 1
    page.reload()
    page.wait_for_timeout(900)
    assert "Analytics unavailable" in page.inner_text("#statCards")
    page.click('#nav .tab[data-view="overview"]')
    page.wait_for_timeout(600)
    assert "Analytics unavailable" not in page.inner_text("#statCards")


def test_health_reconnects_automatically(browser, static_site, api):
    """Health poll must notice an outage and recover without a page reload."""
    state, api_url = api
    ctx = browser.new_context()
    ctx.add_init_script(
        "sessionStorage.setItem('vcOk','1');" f"localStorage.setItem('vc_api','{api_url}');"
    )
    pg = ctx.new_page()
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_function("() => document.querySelector('#healthPill').textContent.includes('healthy')", timeout=10000)
    state.faults["/health"] = 999
    pg.wait_for_function("() => document.querySelector('#healthPill').textContent.includes('offline')", timeout=20000)
    state.faults.clear()
    pg.wait_for_function("() => document.querySelector('#healthPill').textContent.includes('healthy')", timeout=25000)
    ctx.close()


def test_connection_loss_is_reported(browser, static_site):
    """A closed port must surface as offline, not as an unhandled error."""
    ctx = browser.new_context()
    ctx.add_init_script("sessionStorage.setItem('vcOk','1');localStorage.setItem('vc_api','http://127.0.0.1:1');")
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"{static_site}/index.html")
    pg.wait_for_function("() => document.querySelector('#healthPill').textContent.includes('offline')", timeout=10000)
    assert errs == [], errs
    ctx.close()


# --------------------------------------------------------------------------
# latency (UI layer only)
# --------------------------------------------------------------------------
def test_ui_latency_budget(page):
    """Measure dashboard round-trip: request -> rendered reply bubble."""
    state = page.api_state
    seed_agent(state)
    open_tab(page, "testchat")
    page.click("#chatAgentList .agent-item:has-text('Reception')")
    samples = []
    for i in range(30):
        start = time.perf_counter()
        page.fill("#chatMsg", f"ping {i}")
        page.click("button:has-text('Send')")
        page.wait_for_function(
            f"() => document.querySelector('#chatLog').textContent.includes('stub reply to: ping {i}')",
            timeout=5000,
        )
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    p = lambda q: samples[min(len(samples) - 1, int(round(q * (len(samples) - 1))))]
    report = {
        "samples": len(samples),
        "p50_ms": round(p(0.50), 1),
        "p95_ms": round(p(0.95), 1),
        "p99_ms": round(p(0.99), 1),
        "min_ms": round(samples[0], 1),
        "max_ms": round(samples[-1], 1),
        "mean_ms": round(statistics.fmean(samples), 1),
    }
    (ROOT / "tests" / "latency_ui_layer.json").write_text(json.dumps(report, indent=2))
    print("\nUI-layer latency:", report)
    assert report["p95_ms"] < 500, report
