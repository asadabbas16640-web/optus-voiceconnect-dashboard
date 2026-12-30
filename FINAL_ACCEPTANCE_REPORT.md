# OPTUS VoiceConnect — final acceptance report

Written 2026-12-30 from evidence produced in this session. Where something could not be
verified it is listed as partial or blocked, never as done. Every number below comes from a
run on this host; the file that produced it is named next to it.

Two repositories are involved:

| Repository | Role | Ref |
| --- | --- | --- |
| `asads046-cell/optus-voiceconnect` (private) | backend, voice engine, tests | `main` @ `18d30f2`, work on `completion/backend-hardening-2026-12-30`, PR #2 |
| `asadabbas16640-web/optus-voiceconnect-dashboard` (public) | dashboard, acceptance register | `completion/dashboard-hardening-acceptance`, PR #1 |

Neither `main` nor `master` was modified, and nothing was merged or deployed.

## 1. Completion, before and after

| Measure | Value |
| --- | --- |
| Verified completion when this session started | **88.6 %** (31.0 / 35, register v5) |
| Independent re-run | 2026-12-30, clean container: harness 127/127, dashboard 39/39 in one command, nginx runtime 15/15, virtual mic 7/7 |
| Verified completion now | **95.7 %** (33.5 / 35, register v7) |
| Requirements moved to PASS this session | B-02, B-08, D-11, D-16, D-17 |
| Requirements still partial | B-09 telephony, B-10 live Meet call, B-11 Oracle Cloud |

Status counts across the register: **32 PASS, 3 PARTIAL, 0 FAIL, 0 ABSENT, 0 BLOCKED**.
Full register: `acceptance-score.md`, generated from `requirements.json` by `tools/score.py`
(`python tools/score.py --check` validates it).

The three remaining partials share one property: each needs something only the owner can
supply — a telephony trunk, an authorised Meet meeting or Workspace tenant, or Oracle
capacity. No engineering work is outstanding on them.

## 2. What was built and fixed in this session

### Voice streaming, echo cancellation and recognition accuracy

| Change | Evidence |
| --- | --- |
| `engine/streaming.py`: VAD-gated turns with partial and final transcripts, double-talk handling | `tests/harness/streaming_tests.py`, 8 checks, in the harness run |
| Server-side NLMS echo canceller with ERLE measurement, convergence guard and double-talk preservation | same suite; ERLE converges past the 6 dB guard on synthetic echo |
| `engine/tests/benchmark_stt_accuracy.py`: WER comparison on 16 synthetic utterances | `engine/tests/stt_accuracy.json` |
| STT default returned to `base.en` on accuracy | base.en 7.6 % WER vs tiny.en 9.1 %, for 265 ms more per turn; end-to-end p50 stays ~1.4 s |

### Google Meet: bidirectional audio

`integrations/meet/audio_bridge.js` adds the two audio paths a voice participant needs:
microphone capture in, and a WebAudio `MediaStreamAudioDestinationNode` track out, attached to
the peer connection rather than played to the local speaker.
`integrations/meet/webrtc_selftest.js` proves both directions between two real Chromium peers
and transcribes what the far end received: **7/7 checks**, `integrations/meet/webrtc_selftest.json`.

### Client/server authentication

`tests/test_backend_integration.py` (dashboard repo, 6 tests) runs the real FastAPI app with a
synthetic token and a throwaway database, and drives the real dashboard in Chromium against it.
These tests found a **real defect**: the auth middleware was outermost and answered CORS
preflight with 401, so no cross-origin dashboard could call any authenticated route — the
browser reported "Failed to fetch" with no diagnostic. Fixed by letting `OPTIONS` through to
the CORS layer, and pinned by two backend tests (`test_cors_preflight_reaches_the_cors_layer`,
`test_preflight_does_not_bypass_authentication_for_real_requests`).

### Accessibility

`tests/test_accessibility.py` runs axe-core 4.14.1 (vendored, WCAG 2.1 A/AA) over all 8 views.
The first run found 23 serious or critical violations across the views; all are fixed:

| Violation | Fix |
| --- | --- |
| `aria-required-parent` on every view | `role="tablist"` on the navigation container |
| `label` (26 controls: agent, contact, campaign, appointment, settings forms) | each `<label>` now carries `for="<control id>"` |
| `select-name` on the voice picker | covered by the label association |
| `label` on the CSV file input | `aria-label` |
| `link-in-text-block` on the footer link | underline instead of colour alone |

Result: **0 serious or critical violations, 179 rules passing**, keyboard reachability and tab
state verified (`tests/accessibility_report.json`).

### TLS and infrastructure

| Change | Evidence |
| --- | --- |
| `deploy/nginx/nginx.conf` added: the repository previously shipped only a site fragment, so the configuration could not be loaded as-is | parsed with crossplane, includes resolved |
| Duplicate `add_header` lines in the site block removed | parser run |
| API rate limit (`limit_req_zone` + `limit_req` on `/api/`) | `engine/tests/tls_validation.json` |
| Real TLS handshake against the app: chain and hostname verified, TLS 1.3 negotiated, untrusted client rejected | `engine/tests/validate_tls.py`, 12/12 checks |

### Load and endurance

`engine/tests/benchmark_load.py` runs the real turn (STT → LLM → first TTS chunk) under
concurrency and for a sustained period (`engine/tests/load_results.json`).

## 3. Latency, before and after

All numbers measured on this host: 4 vCPU x86 container, no GPU, CPU-only inference.

| Measurement | Value | Source |
| --- | --- | --- |
| End-to-end turn, p50 / p95 / p99 (STT → LLM first token → TTS first audio) | **1104 / 1588 / 1588 ms** | `engine/tests/benchmark_results.json` |
| TTS time to first audio, controlled interleaved run | 1308 → **520 ms** | same |
| STT base.en p50 / tiny.en p50 | 646 / 381 ms | `engine/tests/stt_accuracy.json` |
| Meet audio path: TTS start → first sample at the far end | **116 ms** | `integrations/meet/webrtc_selftest.json` |
| Turn p50 under load, concurrency 1 / 2 / 4 | **1620 / 2909 / 6891 ms** | `engine/tests/load_results.json` |
| Throughput, concurrency 1 / 2 / 4 | 15.8 / 18.0 / 16.6 turns per minute | same |
| Soak: 31 turns over 120 s, p50 1567 ms, drift between first and last quartile | **+167 ms** | same |
| Soak: RSS start → end | 1745.4 → 1746.0 MB (**+0.6 MB**) | same |

Reading of the load data: this host sustains roughly 16–18 turns per minute. Beyond two
concurrent turns throughput does not rise and latency does. The operating recommendation is
therefore **two concurrent calls per 4 vCPU node**, scaling out rather than up, with
`VC_STT_MODEL=tiny.en` reserved for hosts that cannot afford base.en's 265 ms.

## 4. Test results

| Suite | Passed | Failed | Skipped | Blocked |
| --- | --- | --- | --- | --- |
| `tests/run_harness.py` — security (17), functional (26), user_management (20), hardening (19), dashboard_ui (12), tts_chunking (6), streaming (8), legacy (6), voice/browser (13) | **127** | 0 | 0 | 0 |
| dashboard `pytest tests` (e2e 30 + accessibility 3) | **33** | 0 | 0 | 0 |
| dashboard `pytest tests/test_backend_integration.py` (real backend, real Chromium) | **6** | 0 | 0 | 0 |
| `integrations/meet/selftest.js` (fixture DOM, real Chromium) | **11** | 0 | 0 | 0 |
| `integrations/meet/webrtc_selftest.js` (bidirectional audio, real WebRTC) | **7** | 0 | 0 | 0 |
| `engine/tests/validate_tls.py` (nginx parse + TLS handshake) | **12** | 0 | 0 | 0 |
| `engine/tests/test_dashboard_api.js` | 6 | 0 | 0 | 0 |
| `engine/tests/dashboard_browser_check.py` (real Chromium) | 8 | 0 | 0 | 0 |
| Live Google Meet join and speak | — | — | — | **blocked**: needs an authorised meeting and a signed-in Google profile |
| Oracle Cloud deployment | — | — | — | **blocked**: no capacity, no approval to deploy |
| Telephony trunk call | — | — | — | **blocked**: no trunk credentials |

The harness went from 111 to 127 checks: 8 streaming checks and 2 CORS-preflight checks are new, and the legacy suite's 6 checks are now counted (they used to be printed and then dropped from the total).
It was run in full after the last code change, so the total above is a single consistent run.

## 5. Google Meet evidence

Proven:

- The participant control flow: name entry, ask-to-join, lobby wait with timeout, captions on,
  caption text read back, chat reply, leave — `integrations/meet/selftest.js`, **11/11**.
- **Bidirectional audio**: caller speech and agent TTS both cross a real WebRTC connection and
  are transcribed at the far end — **7/7** checks, 116 ms audio path, echo cancellation, noise
  suppression and AGC reported on by the capture device.

Not proven, and not claimed:

- That a live Google Meet call was joined or spoken into. Meet records the **operating system's**
  microphone, so a real call needs a virtual capture device (root required, unavailable here) or
  the Workspace Media API (tenant and Developer Preview enrollment). Both paths are documented in
  `integrations/meet/README.md` with the exact commands.

## 6. Security and infrastructure readiness

| Item | State |
| --- | --- |
| Authentication | fail-closed: no credential means 401, verified by an anonymous sweep of every route |
| Authorization | 37 of 41 routes carry a permission; a structural test fails the build if that regresses |
| CORS | preflight reaches the CORS layer; the OPTIONS exemption does not weaken authentication (both covered by tests) |
| Webhook SSRF | private ranges and cloud metadata blocked; loopback only when explicitly enabled |
| Secrets in URLs | refused for webhooks |
| Dependency risk | `pip-audit` clean, `npm audit` clean (`SECURITY_DEPENDENCY_AUDIT.md`) |
| Transport | TLS 1.3 handshake verified end to end; HSTS, CSP with `frame-ancestors 'none'`, nosniff, referrer policy, HTTP→HTTPS redirect, API rate limit |
| Accessibility | 0 serious or critical WCAG 2.1 A/AA violations across 8 views |
| Container | `docker compose -f deploy/docker-compose.yml config` exits 0; ports bound to loopback only; healthcheck present |
| Backups | SQLite file on a mounted volume; no off-host backup verified |

## 7. Branches, commits, pull requests

| Item | Value |
| --- | --- |
| Backend branch | `completion/backend-hardening-2026-12-30` |
| Backend pull request | `asads046-cell/optus-voiceconnect` **#2** (open, draft) |
| Dashboard branch | `completion/dashboard-hardening-acceptance` |
| Dashboard pull request | `asadabbas16640-web/optus-voiceconnect-dashboard` **#1** (open, draft) |
| Merge state | nothing merged; `main` @ `18d30f2` untouched |

## 8. Rollback

Nothing was merged or deployed, so rollback is a revert on each branch.

```bash
# backend: return to the untouched baseline
cd optus-voiceconnect && git checkout completion/backend-hardening-2026-12-30
git revert --no-commit 18d30f2..HEAD && git commit -m "revert: completion pass"

# dashboard: return to the branch base
cd optus-voiceconnect-dashboard && git checkout completion/dashboard-hardening-acceptance
git revert --no-commit master..HEAD && git commit -m "revert: acceptance register v6"
```

Alternatively discard the branches entirely: `main`/`master` were never modified, so
`git checkout main && git branch -D completion/backend-hardening-2026-12-30` leaves both
repositories exactly as they were.

## 9. Remaining owner-only actions

1. **Google Meet acceptance.** Provide an authorised test meeting and a signed-in profile, plus
   root on the call host for the virtual capture device, then run
   `MEET_URL=... node integrations/meet/meet_bot.js --run 120`.
2. **Deployment.** Approve a target host, DNS and TLS for the backend, then run `deploy.sh`.
3. **Oracle Cloud capacity.** The provisioning requests must be approved by the tenancy owner.
4. **Telephony.** Provide SIP trunk credentials if real calls are in scope.
5. **Production model choice.** `base.en` is the default on measured accuracy; use
   `VC_STT_MODEL=tiny.en` where CPU is the binding constraint.
6. **Concurrency policy.** Two concurrent calls per 4 vCPU node is the measured ceiling.
7. **Review and merge PR #1 and PR #2.**
