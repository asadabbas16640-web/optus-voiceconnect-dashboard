"""Measure dashboard interaction latency, JS heap and CPU time.

Scope: browser-side round-trip for a single chat turn (input -> request ->
rendered reply). This is the UI layer only; it says nothing about speech-to-text,
LLM or text-to-speech latency in the VoiceConnect backend.

Usage:
    python tests/measure_latency.py --page /index.html --samples 30 \
        --backend-delay-ms 300 --label after --out tests/latency_report.json
"""

from __future__ import annotations

import argparse
import functools
import json
import statistics
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stub_api  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def run(page_path: str, samples: int, backend_delay_ms: int, settle_ms: int, flow: str = "chat") -> dict:
    page_file = Path(page_path).resolve()
    site_dir = page_file.parent
    url_path = "/" + page_file.name
    handler = functools.partial(_Quiet, directory=str(site_dir))
    site = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=site.serve_forever, daemon=True).start()

    server, state, api_url = stub_api.start()
    state.latency_ms = backend_delay_ms
    state.agents.append(
        {
            "id": "ag-1",
            "name": "Bench",
            "voice": "af_heart",
            "model": "stub",
            "greeting": "hi",
            "system_prompt": "",
            "knowledge": "",
        }
    )

    timings: list[float] = []
    metrics: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 950})
        ctx.add_init_script(
            "sessionStorage.setItem('vcOk','1');" f"localStorage.setItem('vc_api','{api_url}');"
        )
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        cdp.send("Performance.enable")
        page.goto(f"http://127.0.0.1:{site.server_address[1]}{url_path}")
        page.wait_for_selector("#view-overview", state="attached")

        if flow == "chat":
            page.click('#nav .tab[data-view="testchat"]')
            page.wait_for_timeout(settle_ms)
            page.click("#chatAgentList .agent-item")
            page.wait_for_timeout(200)
            cold_start = time.perf_counter()
            page.fill("#chatMsg", "cold start")
            page.click("button:has-text('Send')")
            page.wait_for_function(
                "() => document.querySelector('#chatLog').textContent.includes('cold start')"
            )
            cold_ms = round((time.perf_counter() - cold_start) * 1000, 1)
            for i in range(samples):
                start = time.perf_counter()
                page.fill("#chatMsg", f"ping {i}")
                page.click("button:has-text('Send')")
                page.wait_for_function(
                    f"() => document.querySelector('#chatLog').textContent.includes('stub reply to: ping {i}')",
                    timeout=15000,
                )
                timings.append((time.perf_counter() - start) * 1000)
        else:
            # overview refresh: analytics fetch -> stat card repaint. Each sample
            # adds an agent so the expected number is unique and the wait cannot
            # be satisfied by stale DOM.
            page.wait_for_timeout(settle_ms)

            def expected_cards(n: int) -> str:
                return (
                    "() => { const c = document.querySelectorAll('#statCards .stat .num');"
                    f" return c.length > 0 && c[0].textContent.trim() === '{n}'; }}"
                )

            state.agents.append({"id": "ag-cold", "name": "cold", "voice": "af_heart"})
            cold_start = time.perf_counter()
            page.click('#nav .tab[data-view="overview"]')
            page.wait_for_function(expected_cards(1), timeout=15000)
            cold_ms = round((time.perf_counter() - cold_start) * 1000, 1)
            for _ in range(samples):
                state.agents.append({"id": f"ag-{len(state.agents)}", "name": "x", "voice": "af_heart"})
                expected = len(state.agents)
                start = time.perf_counter()
                page.click('#nav .tab[data-view="overview"]')
                page.wait_for_function(expected_cards(expected), timeout=15000)
                timings.append((time.perf_counter() - start) * 1000)
        raw = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
        metrics = {
            "js_heap_used_mb": round(raw.get("JSHeapUsedSize", 0) / 1048576, 2),
            "js_heap_total_mb": round(raw.get("JSHeapTotalSize", 0) / 1048576, 2),
            "dom_nodes": int(raw.get("Nodes", 0)),
            "js_event_listeners": int(raw.get("JSEventListeners", 0)),
            "task_duration_s": round(raw.get("TaskDuration", 0), 3),
            "layout_count": int(raw.get("LayoutCount", 0)),
        }
        browser.close()

    server.shutdown()
    site.shutdown()

    return {
        "page": page_path,
        "flow": flow,
        "backend_delay_ms": backend_delay_ms,
        "samples": len(timings),
        "cold_start_ms": cold_ms,
        "p50_ms": percentile(timings, 0.50),
        "p95_ms": percentile(timings, 0.95),
        "p99_ms": percentile(timings, 0.99),
        "min_ms": round(min(timings), 1),
        "max_ms": round(max(timings), 1),
        "mean_ms": round(statistics.fmean(timings), 1),
        "stdev_ms": round(statistics.pstdev(timings), 1),
        "browser_metrics": metrics,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", default=str(ROOT / "index.html"))
    ap.add_argument("--flow", choices=["chat", "overview"], default="chat")
    ap.add_argument("--samples", type=int, default=30)
    ap.add_argument("--backend-delay-ms", type=int, default=0)
    ap.add_argument("--settle-ms", type=int, default=800)
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    result = run(args.page, args.samples, args.backend_delay_ms, args.settle_ms, args.flow)
    result["label"] = args.label
    print(json.dumps(result, indent=2))
    if args.out:
        path = Path(args.out)
        existing = json.loads(path.read_text()) if path.exists() and path.stat().st_size else []
        if isinstance(existing, dict):
            existing = [existing]
        existing.append(result)
        path.write_text(json.dumps(existing, indent=2))


if __name__ == "__main__":
    main()
