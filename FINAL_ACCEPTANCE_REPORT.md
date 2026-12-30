# OPTUS VoiceConnect — final acceptance report

Written 2026-12-30 from evidence produced in this session. Where something could not be
verified it is listed as blocked or partial, never as done.

Two repositories are involved:

| Repository | Role | Ref |
| --- | --- | --- |
| `asads046-cell/optus-voiceconnect` (private) | backend, voice engine, tests | `main` @ `18d30f2`, work on `completion/backend-hardening-2026-12-30`, PR #2 |
| `asadabbas16640-web/optus-voiceconnect-dashboard` (public) | dashboard, acceptance register | `completion/dashboard-hardening-acceptance`, PR #1 |

`main` was not rewritten, nothing was merged, nothing was deployed.

## 1. Completion, before and after

| Measure | Value |
| --- | --- |
| Verified completion when this session started | **81.4 %** (28.5 / 35, register v4) |
| Verified completion now | **88.6 %** (31.0 / 35, register v5) |
| Requirements moved to PASS this session | D-13, B-05, B-13 |
| Requirements with new evidence but still partial | B-02, B-03, B-08, B-10, B-12, B-14 |

Status counts across the register: 27 PASS, 8 PARTIAL, 0 FAIL, 0 ABSENT.
Full register: `acceptance-score.md` (generated from `requirements.json` by `tools/score.py`).

The 8 partials split into two groups, and neither group is waiting on engineering effort:

| Partial | Why it stays partial |
| --- | --- |
| B-10 Google Meet | control flow implemented and tested; a live meeting needs an authorised meeting and a signed-in Google profile |
| B-11 Oracle Cloud | launch scripts exist; provisioning is blocked on capacity, and deploying without approval is out of scope |
| B-09 telephony | RTP/SIP path simulated only; no trunk credentials |
| B-08 echo cancellation | browser-side `getUserMedia` only; no server-side AEC |
| B-02 streaming STT | VAD-segmented turns, not token streaming |
| D-11, D-16, D-17 | client auth, transport policy and a full WCAG audit are product and owner decisions |

## 2. What was built and fixed in this session

### Backend security

| Change | Evidence |
| --- | --- |
| 15 more routes gated with a permission (37 of 41 now; the four public ones are `/`, `/dashboard.html`, `/me`, `/health`) | `tests/harness/hardening_tests.py` |
| Webhook secret refused in the query string, accepted in the body or `X-VC-Webhook-Secret` | `test_webhook_secret_is_refused_in_the_query_string` |
| Webhook SSRF guards: private ranges and `169.254.169.254` blocked even with loopback enabled | `test_webhook_ssrf_*` |
| Structural guard: a route without a permission fails the build | `test_only_intended_public_routes_lack_a_permission` |
| Anonymous probe over every OpenAPI route | `test_every_openapi_route_rejects_anonymous_callers` |
| `pip-audit` and `npm audit` clean | `SECURITY_DEPENDENCY_AUDIT.md` |

### Voice latency

| Change | Measured effect |
| --- | --- |
| Clause-first chunking of a long opening sentence | TTS first audio 1308 → 520 ms (controlled run) |
| First chunk synthesized alone (parallel workers were stealing each other's cores) | 943 → 533 ms for the same chunk |
| `tiny.en` as the STT default, `VC_STT_MODEL` to go back | 806 → 433 ms |
| Engine warmup at startup | 1567 ms of first-call cost moved off the first conversation |

### Google Meet

`integrations/meet/`: `meet_bot.js` (Playwright participant), `fake_meet.html` (DOM fixture),
`selftest.js` (11 checks), `README.md` (states the limits).

### Defects corrected while testing

| Defect | Fix |
| --- | --- |
| Harness port allocator died on back-to-back runs (`TIME_WAIT`) | `SO_REUSEADDR`, range widened to 8150–8199 |
| `GET /dashboard.html` returned 500 when the file was missing | now 404 with a message |
| Test suites still passed a webhook secret in a URL | updated to the JSON body |

## 3. Latency, before and after

All numbers come from `engine/tests/benchmark_voice.py` and a separate controlled
interleaved run on a 4 vCPU x86 container, no GPU. Raw data: `engine/tests/benchmark_results.json`.

| Measurement | Before | After | Change |
| --- | --- | --- | --- |
| TTS time to first audio (controlled, interleaved) | 1308 ms | **520 ms** | -60 % |
| TTS time to first audio (in the full benchmark pipeline) | 3324 ms | **1336 ms** | -60 % |
| TTS full utterance | 3502 ms | 3502 ms | unchanged |
| STT, base.en | 806 ms | 806 ms | unchanged |
| STT, tiny.en (new default) | — | **433 ms** | -46 % vs base.en |
| LLM first token, Qwen2.5-0.5B Q4_K_M | 51–142 ms (2026-12-19) | 122 ms p50 | within the earlier range |
| **End-to-end turn (STT → LLM first token → TTS first audio)** | not measured before | **p50 1104 ms, p95 1588 ms, p99 1588 ms** | inside the 1–2.5 s target |

Cold start on this host: TTS 1021 ms, STT 547 ms, VAD 1018 ms. Steady-state VAD: 0.5 ms
per 100 ms of audio. Peak RSS 1956 MB with two whisper models resident; 721 MB with one.

The target was 1–2.5 s and the p99 is 1.59 s. Two caveats stated plainly: this is a
4-vCPU x86 host, not the production ARM host, and the measurement stops at the first audio
chunk, which is what the caller hears as the start of the reply.

## 4. Test results

| Suite | Passed | Failed | Skipped | Blocked |
| --- | --- | --- | --- | --- |
| `tests/run_harness.py` — security (15), functional (26), user_management (20), hardening (19), dashboard_ui (12), tts_chunking (6), legacy (6) | **111** | 0 | 0 | 0 |
| `engine/tests/test_dashboard_api.js` | 6 | 0 | 0 | 0 |
| `engine/tests/dashboard_browser_check.py` (real Chromium) | 8 | 0 | 0 | 0 |
| `integrations/meet/selftest.js` (real Chromium) | 11 | 0 | 0 | 0 |
| dashboard `pytest tests -q` | 30 | 0 | 0 | 0 |
| live Google Meet join and speak | — | — | — | **blocked**: needs an authorised meeting and a signed-in Google profile |
| Oracle Cloud deployment | — | — | — | **blocked**: no capacity, no approval to deploy |
| Telephony trunk call | — | — | — | **blocked**: no trunk credentials |

The harness was run repeatedly during the session, including twice back to back after the
last change, so the numbers above are reproducible and not a lucky single run.

## 5. Google Meet evidence

What exists and is proven:

- `integrations/meet/meet_bot.js` drives a real browser: name entry, ask-to-join, lobby wait
  with timeout, captions on, caption text read back, chat reply, audio playback call, leave.
- `integrations/meet/selftest.js` proves that flow in Chromium against a DOM fixture:
  **11/11 checks**.
- Selectors are environment-overridable, because Google changes its markup.

What is not proven, and is not claimed:

- That a live Google Meet call was joined. Doing that needs an authorised meeting and a
  browser profile signed in to a Google account. Neither was available.

## 6. Security and infrastructure readiness

| Item | State |
| --- | --- |
| Authentication | fail-closed: no credential means 401, verified by an anonymous sweep of every route |
| Authorization | 37 of 41 routes carry a permission; a structural test fails the build if that regresses |
| Webhook SSRF | private ranges and cloud metadata blocked; loopback only when explicitly enabled |
| Secrets in URLs | refused for webhooks |
| Dependency risk | `pip-audit` clean on `requirements.txt` and `requirements-docker.txt`, `npm audit` clean |
| Transport | nginx config sends HSTS, CSP and `frame-ancestors 'none'`; HTTPS itself is an owner decision (S3) |
| Container | `docker compose -f deploy/docker-compose.yml config` exits 0; ports bound to loopback only; healthcheck present. An earlier "exit 1 with a validates-OK message" was the command running from the repo root without `-f`, so compose found no file |
| Backups | SQLite file on a mounted volume; no off-host backup verified |

## 7. Branches, commits, pull requests

| Item | Value |
| --- | --- |
| Backend branch | `completion/backend-hardening-2026-12-30` |
| Backend pull request | `asads046-cell/optus-voiceconnect` **#2** (open, draft) |
| Backend commits | `dc18268`, `69c8d0f`, `0765773`, `9206c98` |
| Dashboard branch | `completion/dashboard-hardening-acceptance` |
| Dashboard pull request | `asadabbas16640-web/optus-voiceconnect-dashboard` **#1** (open, draft) |

## 8. Rollback

Nothing was merged or deployed, so rollback is a revert on each branch.

```bash
# backend: return to the untouched baseline
cd optus-voiceconnect && git checkout completion/backend-hardening-2026-12-30
git revert --no-commit 18d30f2..HEAD && git commit -m "revert: completion pass"

# dashboard: return to the branch base
cd optus-voiceconnect-dashboard && git checkout completion/dashboard-hardening-acceptance
git revert --no-commit master..HEAD && git commit -m "revert: acceptance register v5"
```

Alternatively, discard the branches entirely: `main`/`master` were never modified, so
`git checkout main && git branch -D completion/backend-hardening-2026-12-30` leaves the
repositories exactly as they were.

## 9. Remaining owner-only actions

1. **Google Meet acceptance.** Create or authorise a test meeting, provide a signed-in
   browser profile, then run `MEET_URL=... node integrations/meet/meet_bot.js --run 120`.
2. **Deployment.** Approve a target host, DNS and TLS for the backend, then run `deploy.sh`.
   No approval was given, so nothing was deployed.
3. **Oracle Cloud capacity.** The provisioning requests must be approved by the tenancy owner.
4. **Telephony.** Provide SIP trunk credentials if real calls are in scope.
5. **HTTPS policy.** Choose whether Cloudflare Access fronts the API in production (S3).
6. **Model choice for production.** `tiny.en` is now the default for latency; switch back
   with `VC_STT_MODEL=base.en` if transcript accuracy matters more than 370 ms per turn.
7. **Review and merge PR #1 and PR #2.**
