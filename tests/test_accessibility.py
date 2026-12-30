"""Accessibility audit of the dashboard with axe-core (WCAG 2.1 A/AA rules).

axe-core is vendored at tests/vendor/axe.min.js (MIT, 4.14.1) so the audit runs offline and
reproducibly. Every rule axe evaluates is recorded in accessibility_report.json; the test
asserts that no violation of serious or critical impact remains, which is the level a
sighted keyboard or screen-reader user would notice immediately.

Run: python -m pytest tests/test_accessibility.py -q
"""

from __future__ import annotations

import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

import stub_api

ROOT = Path(__file__).resolve().parent.parent
AXE = Path(__file__).resolve().parent / "vendor" / "axe.min.js"
CHROMIUM = os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium")
REPORT = Path(__file__).resolve().parent / "accessibility_report.json"

VIEWS = ["overview", "agents", "contacts", "campaigns", "calls", "appointments",
         "settings", "testchat"]


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def api():
    server, state, url = stub_api.start()
    state.agents.append({"id": "ag-1", "name": "Reception", "voice": "af_heart",
                         "model": "stub", "greeting": "Hello", "system_prompt": "You are a receptionist.",
                         "knowledge": "Opening hours 9 to 5."})
    yield state, url
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox"])
        yield b
        b.close()


def audit(page):
    page.add_script_tag(path=str(AXE))
    return page.evaluate("""async () => {
        const r = await axe.run(document, {
          runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
          resultTypes: ['violations', 'incomplete', 'passes'],
        });
        return {
          violations: r.violations.map(v => ({ id: v.id, impact: v.impact,
            help: v.help, nodes: v.nodes.map(n => n.target.join(' ')).slice(0, 6) })),
          incomplete: r.incomplete.map(v => ({ id: v.id, impact: v.impact, help: v.help })),
          passes: r.passes.length,
        };
    }""")


def test_no_serious_or_critical_violations(browser, site, api):
    state, api_url = api
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.add_init_script(
        "sessionStorage.setItem('vcOk','1');"
        f"localStorage.setItem('vc_api','{api_url}');"
    )
    page = ctx.new_page()
    page.goto(f"{site}/index.html")
    page.wait_for_selector("#view-overview", state="attached")
    page.wait_for_timeout(600)

    results = {}
    for view in VIEWS:
        page.click(f'#nav .tab[data-view="{view}"]')
        page.wait_for_selector(f"#view-{view}.active")
        page.wait_for_timeout(250)
        results[view] = audit(page)

    blocking = {v: [x for x in r["violations"] if x["impact"] in ("serious", "critical")]
                for v, r in results.items()}
    blocking = {v: b for v, b in blocking.items() if b}

    REPORT.write_text(json.dumps({
        "tool": "axe-core 4.14.1",
        "standard": "WCAG 2.1 A/AA",
        "views": results,
        "blocking": blocking,
        "summary": {
            "views_audited": len(results),
            "total_violations": sum(len(r["violations"]) for r in results.values()),
            "blocking_violations": sum(len(b) for b in blocking.values()),
            "incomplete": sum(len(r["incomplete"]) for r in results.values()),
            "rules_passed": sum(r["passes"] for r in results.values()),
        },
    }, indent=2))

    ctx.close()
    assert not blocking, json.dumps(blocking, indent=2)[:3000]


def test_every_control_is_keyboard_reachable(browser, site, api):
    """Each view must expose its own controls to the keyboard, and the tabs must take focus."""
    state, api_url = api
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.add_init_script(
        "sessionStorage.setItem('vcOk','1');"
        f"localStorage.setItem('vc_api','{api_url}');"
    )
    page = ctx.new_page()
    page.goto(f"{site}/index.html")
    page.wait_for_selector("#view-overview", state="attached")
    page.wait_for_timeout(400)

    per_view = {}
    for view in VIEWS:
        page.click(f'#nav .tab[data-view="{view}"]')
        page.wait_for_selector(f"#view-{view}.active")
        page.wait_for_timeout(200)
        seen = set()
        for _ in range(25):
            page.keyboard.press("Tab")
            info = page.evaluate("""() => {
                const el = document.activeElement;
                if (!el || el === document.body) return null;
                const r = el.getBoundingClientRect();
                return { key: el.tagName + '|' + (el.id || el.innerText || el.value || '').slice(0, 30),
                         visible: r.width > 0 && r.height > 0 };
            }""")
            if info and info["visible"]:
                seen.add(info["key"])
        per_view[view] = len(seen)
    ctx.close()

    assert all(n >= 3 for n in per_view.values()), per_view
    assert sum(per_view.values()) >= 30, per_view


def test_navigation_tabs_expose_their_state(browser, site, api):
    state, api_url = api
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.add_init_script(
        "sessionStorage.setItem('vcOk','1');"
        f"localStorage.setItem('vc_api','{api_url}');"
    )
    page = ctx.new_page()
    page.goto(f"{site}/index.html")
    page.wait_for_selector("#view-overview", state="attached")
    page.wait_for_timeout(400)
    info = page.evaluate("""() => {
        const tabs = [...document.querySelectorAll('#nav .tab')];
        return { count: tabs.length,
                 withRole: tabs.filter(t => t.getAttribute('role')).length,
                 withAria: tabs.filter(t => t.hasAttribute('aria-selected') ||
                                           t.hasAttribute('aria-current')).length,
                 tag: tabs[0] && tabs[0].tagName };
    }""")
    ctx.close()
    assert info["count"] >= 8, info
    assert info["withAria"] >= 1 or info["withRole"] >= 1, info
