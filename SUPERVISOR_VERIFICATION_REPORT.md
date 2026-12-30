# Supervisor verification report — 2026-12-30 (second run)

Scope: independently re-run and check the completion pass recorded in register v6, close anything
that could still be closed without owner credentials, and report what is genuinely verified.
Nothing was merged, deployed or purchased.

Repositories and branches:

| Repository | Branch | PR |
| --- | --- | --- |
| `asads046-cell/optus-voiceconnect` | `completion/backend-hardening-2026-12-30` | #2 (draft) |
| `asadabbas16640-web/optus-voiceconnect-dashboard` | `completion/dashboard-hardening-acceptance` | #1 (draft) |

Commits added by this pass: backend `78e9502`, `860daf6`, `00f40dc`; dashboard `4ff77d5`.
Previous heads, kept as rollback points: backend `b32a227`, dashboard `b15f183`.

## 1. Completion percentage

| | Value | How it was obtained |
| --- | --- | --- |
| Initial (as reported) | 95.7 % — 33.5 / 35 | `python tools/score.py --check`, register v6 |
| Final (this pass) | 95.7 % — 33.5 / 35 | same tool, register v7 |

The percentage did not move because the three remaining items need owner credentials, not code.
What moved is the evidence behind the number: several counts in the previous report were wrong,
and one product defect plus three deployment defects were found by re-running things properly.

Counts that were corrected:

| Claim | Reality | Where |
| --- | --- | --- |
| Backend harness 121/121 | **127/127** — the legacy suite's 6 checks were printed and then left out of the total | `tests/run_harness.py` |
| Dashboard 33 passed + 6 integration | **39 passed in one command** — three modules each opened their own Playwright | `tests/conftest.py` |
| JS contract 6/6 | **5/5** — the file has five checks | `engine/tests/test_dashboard_api.js` |

## 2. Requirements acceptance register

`requirements.json` v7, 35 requirements: **32 PASS, 3 PARTIAL, 0 FAIL, 0 BLOCKED.**

The three PARTIALs and their exact blockers:

| ID | Requirement | Verified here | Blocked on |
| --- | --- | --- | --- |
| B-09 | Telephony / SIP media path | Config, consent checks, turn controller, simulated audio path | An approved SIP trunk (Asterisk config is written; no credentials) |
| B-10 | Google Meet join, listen, speak | Join/lobby/captions/chat/leave (11/11), bidirectional WebRTC audio with recognition at both ends (7/7), OS capture leg via a PulseAudio virtual microphone in Chromium (7/7) | An authorised meeting link and a signed-in Google profile — or a Workspace tenant for the Media API |
| B-11 | Oracle Cloud deployment compatibility | Compose/nginx/systemd artifacts, resource envelope, zero-cost sizing | OCI tenancy credentials to measure free-tier capacity |

## 3. Features completed and defects corrected in this pass

Product defect (fixed):

* **Partial transcripts were silently lost.** `StreamingStt` ran a background thread that called
  `poll()` every 50 ms to drive the partial cadence, and `poll()` drains the event queue — so the
  worker's output was handed to a thread that threw it away. It reproduced as 2 failures in 5 runs
  of `test_streaming_stt_emits_partials_while_the_caller_is_still_talking`, and under CPU load the
  caller saw no partials at all for a 3.4 s utterance. The scheduler now calls `_maybe_kick()`,
  which only decides whether a partial is due; draining belongs to the caller. The cadence also
  advances only on a partial the caller actually sees, and partials wait for 600 ms of audio
  instead of 250 ms of silence-shaped audio. 6/6 repeats pass.

Deployment defects (fixed):

* **nginx would not have started in the compose deployment.** Compose mounts
  `deploy/nginx/https.conf` into `conf.d/`, so that fragment is the entire configuration the
  container runs — and it used `limit_req zone=api` while the zone was declared only in
  `nginx.conf`, which compose never loads. nginx refuses to start (`zero size shared memory zone
  "api"`). The zone now lives in the fragment.
* **A booting backend killed nginx.** `proxy_pass http://voiceconnect:8120/` resolves once at
  start-up, so nginx exited when the container was not up yet. Upstreams now resolve through
  Docker's DNS per request: the proxy answers 502 while the backend is down and recovers by
  itself.
* **Deprecated HTTP/2 syntax and a missing health route.** `listen 443 ssl http2` is deprecated
  (nginx 1.26.3 warns: `the "listen ... http2" directive is deprecated, use the "http2"
  directive instead`); the config now uses `listen 443 ssl` plus `http2 on`, and proxies
  `/health`. The worker `user` is left to the distribution default because naming `nginx` fails
  on Debian and naming `www-data` fails on the official image.

Test-infrastructure defects (fixed): the three duplicate Playwright fixtures, the harness's
dropped legacy suite and its hardcoded `/opt/data` path, and `validate_tls.py`'s dependence on
crossplane and on host-owned certificate permissions (it now stages throwaway certs and loads the
config with the real binary).

## 4. Latency, measured

Host: 4 vCPU x86-64 container, no GPU. Pipeline: faster-whisper `base.en` int8 → llama.cpp
Qwen2.5-0.5B-Instruct Q4_K_M → Kokoro ONNX TTS. Command:

```
LLM_BASE_URL=http://127.0.0.1:8080/v1 python engine/tests/benchmark_load.py \
    --concurrency 1 --turns 8 --soak-seconds 90
```

| Measure | Before (earlier run, same host class) | After (this pass) |
| --- | --- | --- |
| End-to-end turn p50 | 1619.9 ms | **1402 ms** |
| End-to-end turn p95 | 2314.9 ms | **2314 ms** |
| End-to-end turn p99 | 2314.9 ms | **2314 ms** |
| Soak p50 / p95 / p99 | 1566.9 / 2337.7 / 2817.9 ms | **1410 / 2159 / 2173 ms** |
| RSS across the soak | 1376.6 → 1378.0 MB | **1371.8 → 1372.9 MB** |

Stage p50s: STT 668 ms, LLM first token 125 ms, TTS first chunk 590 ms. Target was 1–2.5 s; every
percentile measured is inside it. Honest caveat: p95 is flat between the two runs, so the p50 gain
should be read as one distribution measured twice, not as an optimisation. Artifact:
`engine/tests/load_results.json` — check its `llm` field before quoting it, because
`benchmark_load.py` silently falls back to a deterministic stub when `LLM_BASE_URL` is unset (that
happened on the first attempt in this pass, and the 70 ms "LLM" in that file was the tell).

## 5. Test results

| Suite | Passed | Failed | Skipped | Blocked |
| --- | --- | --- | --- | --- |
| Backend harness, 9 suites (`tests/run_harness.py`) | 127 | 0 | 0 | 0 |
| Dashboard (`python -m pytest tests -q`, one run) | 39 | 0 | 0 | 0 |
| nginx runtime (`validate_nginx_runtime.py`) | 15 | 0 | 0 | 0 |
| TLS (`validate_tls.py`) | 12 | 0 | 0 | 0 |
| Meet participant (`integrations/meet/selftest.js`) | 11 | 0 | 0 | 0 |
| Meet bidirectional audio (`webrtc_selftest.js`) | 7 | 0 | 0 | 0 |
| Virtual microphone (`validate_virtual_mic.py`) | 7 | 0 | 0 | 0 |
| Dashboard API contract (JS) | 5 | 0 | 0 | 0 |
| Dashboard in Chromium (`dashboard_browser_check.py`) | 8 | 0 | 0 | 0 |
| Telephony against a live trunk | — | — | — | blocked: no SIP credentials |
| Live Google Meet call | — | — | — | blocked: no authorised meeting, no signed-in profile |
| OCI deployment and capacity | — | — | — | blocked: no tenancy credentials |

## 6. Google Meet evidence

Proven: the bot joins a Meet-shaped call, handles the lobby, reads captions, posts chat and leaves
(11/11); audio crosses a real WebRTC peer connection in both directions and is recognised at the
far end (7/7, 123 ms audio-path latency); and Chromium enumerates, selects and captures from a
PulseAudio virtual microphone non-silently with echo cancellation, noise suppression and AGC on
(7/7, peak 0.647).

Not proven: a live call in a real meeting. That needs an authorised meeting link and a signed-in
Google profile in this environment, or a Workspace tenant for the Media API. Commands are in
`integrations/meet/README.md`.

## 7. Security and infrastructure readiness

* `pip-audit -r requirements.txt`: no known vulnerabilities.
* TLS 1.3 negotiated with a verified chain and hostname; an untrusted client is rejected; HSTS,
  CSP `frame-ancestors 'none'`, `nosniff`, referrer policy all served by nginx.
* Unauthenticated POST through the proxy returns 401 (auth is enforced at the app, not the edge).
* Rate limiting on `/api/` with a zone defined where compose actually loads it.
* No credentials in the tree; no paid service introduced; every dependency in this pass is
  free and open source (llama-cpp-python, sse-starlette, starlette-context, pydantic-settings,
  pip-audit were installed locally for measurement and are not added to `requirements.txt`).

## 8. Rollback

Nothing was merged or deployed. To undo this pass only:

```
# backend
git checkout completion/backend-hardening-2026-12-30
git revert --no-edit 00f40dc 860daf6 78e9502     # or: git reset --hard b32a227 (then force-push)
# dashboard
git checkout completion/dashboard-hardening-acceptance
git revert --no-edit 4ff77d5                      # or: git reset --hard b15f183
```

The nginx changes are additive (zone location, resolver, `/health`, `http2 on`, worker user); the
previous fragment is recoverable from `b32a227`. No data migrations were run.

## 9. Remaining owner-only actions

1. **PULSAI reconciliation** — the export `e788583` and the three newer production files are not
   reachable from this environment (no Windows host, no bundle in the workspace). Provide the
   files or a bundle and they can be reconciled in one pass.
2. **Google Meet** — an authorised meeting link plus a signed-in Chrome profile (or a Workspace
   tenant and OAuth client for the Media API).
3. **Telephony** — approved SIP trunk credentials to run the Asterisk path end to end.
4. **Oracle Cloud** — tenancy credentials to confirm the free-tier capacity claim rather than
   reason about it from published limits.
5. **Merge and deploy approval** — both PRs remain drafts; merging or deploying to production was
   explicitly out of scope.
