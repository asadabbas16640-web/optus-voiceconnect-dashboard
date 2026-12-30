# Dashboard reconciliation — PR #1 vs the live dashboard

Verified 2026-12-30 against `asads046-cell/optus-voiceconnect` @ `18d30f2`.

## Verdict

**The live dashboard is newer than PR #1. Do not merge PR #1 as a replacement.**

| File | Size | Views | Endpoints called | sha256 |
| --- | --- | --- | --- | --- |
| `optus-voiceconnect/frontend/dashboard.html` (live source) | 58,051 B | **9** (incl. `users`) | 31 | `b492f804…9f54` |
| This PR's `index.html` | 45,914 B | 8 | 27 | `ce709e22…3f53` |
| `master` `index.html` (original public) | 38,862 B | 8 | 27 | `b750c5ef…0592` |

The live file carries user management with least-privilege roles (`/users`, `/users/audit`, `POST /users`,
`PUT /users`), added in `eda1394` and `06850fd`. This branch predates those commits entirely. Merging it
would delete the User Management view.

## Status of this branch's 12 fixes against the live file

| # | Fix | Status in live dashboard |
| --- | --- | --- |
| 1 | Knowledge saved on agent save | **Already correct** — `PUT /agents/{id}` writes `knowledge`; create path also calls `PUT /knowledge` |
| 2 | Inline `onclick` built from API data | **Partially mitigated** — ids pass through `esc()`, still inline handlers |
| 3 | Chat could not load agents | **Already correct** — `testchat: renderChatAgents` in the nav loader |
| 4 | Appointments agent dropdown empty | **Already correct** — `loadApptOptions()` in the nav loader |
| 5 | `crypto.subtle` crash on plain HTTP | **Not applicable** — the hash gate is gone; access is enforced by Cloudflare Access |
| 6 | Health never refreshed | **Still needed** — `pingHealth()` runs only on boot and on Settings |
| 7 | `Content-Type` on every GET | **Still present** — `api()` always sets it (minor same-origin) |
| 8 | No request timeout | **Still needed** — no `AbortController` in `api()` |
| 9 | `queueOutcome(id, state, btn)` shadows `state` | **Still needed** — line 607 |
| 10 | Dead statement `&&0;` | Already gone |
| 11 | No bearer token support | **Already correct** — global fetch wrapper injects `Authorization: Bearer` from `window.__tk` |
| 12 | No CSP, no favicon, no a11y | **Still needed** — 0 `aria-*`, 0 `role="tab"`, 0 `aria-live`, no CSP, no favicon |

Net: **6 of 12 are already fixed in live**, **5 remain genuine** (6, 7, 8, 9, 12), 1 no longer applies.
Port the five onto `frontend/dashboard.html`; do not port the whole file.

## Contract reconciliation

`contract/backend-routes.json` (41 routes parsed from `backend/app.py` @ `18d30f2`) versus
`contract/live-frontend-contract.json` (31 endpoint calls parsed from the live dashboard):

- **0 dashboard calls have no matching backend route.** Frontend and backend are in sync.
- 10 backend routes the dashboard does not call: `/`, `/dashboard.html`, `/me`, `/chat/stream`
  (called via `EventSource`, not `api()`), `/consent/{phone}`, `/stt`, `/tts/file`, `POST /calls`,
  `/users/{email}/activate`, `/users/{email}/deactivate`.
- This branch's own contract (`contract/dashboard-api-contract.json`, 27 endpoints) was **stale** by
  4 user-management endpoints. That file is kept for the public dashboard; the live contract is the
  reference.

## Backend verification performed

```
$ python tests/run_harness.py
security 15/15 · functional 26/26 · user_management 20/20 · voice 13/13 · legacy 6/6
Summary: 74/74 passed, 0 failed
```

Run against a clone at `18d30f2` with a temp database, stub LLM and stub voice engine. `requirements.txt`
omits `pyjwt`, which the app imports — install it before running the harness.

## Merge rule

1. Never merge this branch into `master` as-is.
2. Take the live `frontend/dashboard.html` (from `asads046-cell/optus-voiceconnect` @ `18d30f2`) as the base.
3. Apply the five remaining fixes from this branch on top.
4. Re-run both suites: `pytest tests -q` here (30) and `python tests/run_harness.py` there (74).
