# OPTUS VoiceConnect — public dashboard
Static OPTUS VoiceConnect management dashboard (UI only). The live API and all backend code remain private in the optus-voiceconnect repo. Set the API Base inside the dashboard to point at your VoiceConnect API instance.

## Verification

The dashboard is covered by a browser-driven acceptance suite that runs the real UI in
Chromium against an in-memory test double of the API contract (`tests/stub_api.py`).

```bash
pip install -r requirements-dev.txt
python3 -m pytest tests -q
```

Against the real backend (needs a checkout of `asads046-cell/optus-voiceconnect`; skipped when
absent). Set `VC_BACKEND_REPO` if it is not a sibling directory:

```bash
VC_BACKEND_REPO=/path/to/optus-voiceconnect python3 -m pytest tests/test_backend_integration.py -q
```

Accessibility: `tests/test_accessibility.py` runs axe-core (WCAG 2.1 A/AA) over all eight views
and fails on any serious or critical violation. axe-core is vendored at `tests/vendor/axe.min.js`
(MIT, 4.14.1), so the audit needs no network access. The report is written to
`tests/accessibility_report.json`.

Latency and resource measurements:

```bash
python3 tests/measure_latency.py --flow chat --samples 30 --backend-delay-ms 300
```

API contract and acceptance scoring:

```bash
python3 tools/contract.py extract --out contract/dashboard-api-contract.json
python3 tools/contract.py probe --base-url http://localhost:8120   # read-only by default
python3 tools/score.py
```

Current status, defects fixed, open security findings and the list of requirements that cannot be
verified without the private backend are recorded in [ACCEPTANCE_REGISTER.md](ACCEPTANCE_REGISTER.md).
Scores are generated from [requirements.json](requirements.json) into
[acceptance-score.md](acceptance-score.md) by `tools/score.py`.
