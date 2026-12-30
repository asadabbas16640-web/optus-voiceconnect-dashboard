> **2026-12-30 update.** A full completion session followed this handover. See
> `FINAL_ACCEPTANCE_REPORT.md` for the measured results, the register at v5 (88.6 %),
> backend PR `asads046-cell/optus-voiceconnect#2` and the remaining owner-only actions.
> The sections below describe the state before that session and remain accurate for it.

# OpenHands handover — OPTUS VoiceConnect

Prepared 2026-12-29 from verified evidence only. Anything that could not be verified is listed as
such rather than described.

## 1. Exact refs

| Item | Value |
| --- | --- |
| Dashboard repository | `asadabbas16640-web/optus-voiceconnect-dashboard` |
| Base branch | `master` @ `24160f3` |
| **Recovery / continuation branch** | **`completion/dashboard-hardening-acceptance`** |
| **Select this commit** | **see the branch tip; latest is the commit that added this file** |
| Draft PR | #1 (draft, unmerged, nothing deployed) |
| Test command | `python3 -m pytest tests -q` → 30 passed |
| Backend repository (access granted 2026-12-30) | `asads046-cell/optus-voiceconnect` @ `18d30f2` — 77 commits, 90 files, private |

The branch is one linear history on top of `master`:

```
776b45d  Harden dashboard: 12 defects fixed, first acceptance suite
8a3fd40  Fail closed on auth errors; contract tooling; generated scoring
7e5e07a  Read-only backend recovery inventory tool
5acd3c2  Same-origin API base; register refreshed to 30 tests
(this)   Repository correction, evidence-backed baseline, handover
```

## 2. What could not be recovered

Recorded because the recovery request named these specifically.

| Named in the request | Verified finding |
| --- | --- |
| `/opt/data/workspace/voiceconnect-recovery-20261229/` | **Does not exist.** `/opt` is empty |
| `Export-Production.ps1` | **Not present anywhere on disk** |
| Host `PULSAI` | **No access.** No SSH keys, no `known_hosts`, no host entry |
| Remote main `18d30f2` | **Not found** in any repository visible here (HTTP 422/404) |
| Local development `e788583` | **Not found** in any repository visible here (HTTP 422/404) |
| `asads046-cell/optus-voiceconnect` | **Recovered 2026-12-30** — cloned, 74/74 harness reproduced |
| Prior conversations / workspaces | **None.** The OpenHands account holds exactly one conversation, created 2026-12-29T18:23:28Z |
| Oracle Cloud / Cloudflare credentials | **None configured** (`secrets_store.provider_tokens` is empty; no `oci`, no `cloudflared`) |

Consequence: the three-way reconciliation and the isolated recovery branches in the private
repository could not be performed. Nothing was overwritten, because nothing was reachable.

## 3. Architecture of what exists

A single static file, `index.html` (~46 KB), no build step, no dependencies, no framework.

- **Views**: Overview, Agents, Live Test Chat, Contacts, Campaigns, Call History, Appointments, Settings.
- **State**: `state = {agents, selAgent, chatAgent, chatSession, selCampaign, emergency}`; one
  `session_id` per conversation, reused across turns.
- **Transport**: `api(path, {method, body})` over `fetch`, optional bearer token from
  `sessionStorage`, 15 s abort timeout, one retry for idempotent GETs, health poll every 10 s.
- **API base**: `localStorage.vc_api`; **empty means same origin**, which is the deployment shape the
  live host needs.
- **Gate**: client-side SHA-256 access code (`sessionStorage.vcOk`). Cosmetic — see S1.

## 4. API contract (the only record of backend behaviour)

`contract/dashboard-api-contract.json` — 28 endpoints, extracted from the UI's own call sites.

```
GET    /health                     GET    /analytics          GET    /agents
GET    /contacts  /contacts?q=     POST   /contacts  /contacts/import
GET    /campaigns                 POST   /campaigns          GET|POST /campaigns/{id}/queue
GET    /queue/{id}/outcome (POST) POST   /chat               GET    /calls
GET    /appointments              POST   /appointments       GET    /sessions/{id}/transcript
GET    /costs                     GET    /settings/{id}      PUT    /settings/{id}
GET    /webhooks                  POST   /webhooks           POST   /usage
POST   /emergency-stop            POST   /consent/opt-out    PUT    /agents/{id}
PUT    /agents/{id}/knowledge     POST   /agents
```

Probe the real backend against it, read-only:

```bash
python tools/contract.py probe --base-url https://<backend-host>
```

Mutating calls are skipped unless `--allow-writes` is passed, so this cannot change production data.

## 5. Deployment configuration, without secrets

| Setting | Value |
| --- | --- |
| Live hostname | `voiceconnect.optus-technologies.com` (Cloudflare-proxied, Cloudflare Access protected, team `gentle-mud-0b6a.cloudflareaccess.com`) |
| Required shape | Dashboard and API same-origin, or both HTTPS (S3) |
| API base | leave blank in the UI for same-origin |
| Auth | bearer token entered in Settings → API Access; stored in `sessionStorage` only |
| No secrets in repo | verified: no keys, tokens or passwords in any tracked file |

## 6. Test evidence

```
$ python3 -m pytest tests -q
30 passed
```

Coverage: gate (3), overview/health (3), agents (3), chat (4), contacts (2), campaigns/queue (1),
calls/appointments/settings (5), injection (2), reliability (2), latency budget (1), token auth (1),
multi-session (1), contract parity (1), same-origin (1).

Latency, UI layer, 30 samples per cell (`tests/latency_report.json`):

| Flow | Backend delay | Cold | P50 | P95 | P99 |
| --- | --- | --- | --- | --- | --- |
| overview (before) | 0 ms | 32.4 | 66.6 | 67.1 | 67.2 |
| overview (after) | 0 ms | 31.7 | 66.6 | 67.6 | 67.6 |
| chat turn | 0 ms | 53.4 | 66.6 | 67.3 | 73.2 |
| chat turn | 300 ms | 55.6 | 350.0 | 351.4 | 354.0 |
| chat turn | 900 ms | 53.7 | 950.0 | 955.4 | 966.4 |

**No voice latency measurement exists.** STT, TTS, the LLM turn and the media path are not in this
repository, so the 1–2.5 s target is unmeasured and must not be quoted from this document.

## 6a. Frontend state reconciliation

Three frontend states are claimed to exist. Here is what can actually be compared:

| State | sha256 of the file | Verdict |
| --- | --- | --- |
| `master` (`24160f3`) `index.html` | `b750c5ef3ae42c66d560afbf32830e235e57eee392dd7ddbf752bd826f5b0592` | original |
| `asads046-cell/optus-voiceconnect-dashboard` `master` `index.html` | `b750c5ef3ae42c66d560afbf32830e235e57eee392dd7ddbf752bd826f5b0592` | **byte-identical to `master`** — a mirror, not a newer version |
| This branch `index.html` | `ce709e227c9c4049868dd236d8183c68f7b0d7001b5374a6e662d453f9663f53` | hardening candidate |
| Live `dashboard.html` | not retrievable (Cloudflare Access) | **unknown** |

Rules that follow from this:

1. **Do not merge this branch over the live dashboard.** The live file is behind Cloudflare Access
   and has not been read; it may contain features this branch does not.
2. Before any merge, fetch the live `dashboard.html` and diff it against this branch. If the live
   file has features the branch lacks, rebase the branch onto the live file and re-run the suite.
3. `README.md` is identical across `master` and the mirror (`b63f8e2a…`), so nothing was lost there.
4. The backend contract could not be reconciled: `asads046-cell/optus-voiceconnect` is 404. The
   28-endpoint contract in this repository remains the only record of what the API must provide.

## 7. Existing agent instructions

There are none. The repository contains no `AGENTS.md`, no `.agents/`, no `.cursorrules` and no
`docs/`. Nothing was inherited, so nothing was overwritten. If the private backend has its own
`AGENTS.md`, it should be reviewed before any agent works there.

## 8. Unresolved requirements

| ID | Requirement | Status |
| --- | --- | --- |
| S1 | The access gate is a client-side hash — not an access control | Open, needs server-side identity |
| S2 | Webhook secret is sent in the query string | Open, needs the backend wire contract |
| S3 | Dashboard/API must be same-origin or both HTTPS | Deployment decision |
| D-11 | Real backend auth scheme unverified | Blocked on repository access |
| B-01…B-15 | All backend, voice, Meet and cloud requirements | Not assessable from this environment |

## 9. Rollback checkpoints

| Checkpoint | How to return to it |
| --- | --- |
| Pre-hardening dashboard | `git checkout master -- index.html` (`master` = `24160f3`) |
| First hardened state | `git checkout 776b45d` |
| Latest state | `git checkout completion/dashboard-hardening-acceptance` |
| Offline copies | `/workspace/artifacts/*.bundle` and `*.patch` |
| Drop everything | delete the branch; `master` was never touched |

No migrations, no schema changes, no infrastructure, no deployment: rollback is a file checkout.

## 10. Exact next action

1. Select branch **`completion/dashboard-hardening-acceptance`** in
   `asadabbas16640-web/optus-voiceconnect-dashboard` and run `python3 -m pytest tests -q` (30 passed).
2. Grant this GitHub App installation access to **`asads046-cell/optus-voiceconnect`**
   (log in as that account → Settings → Applications → the OpenHands app → Repository access).
3. Then: `python tools/recover_backend.py` → `python tools/contract.py probe --base-url <host>` →
   `python tools/score.py` to re-baseline with the backend in scope.

Step 2 is done: access was granted on 2026-12-30 and the backend verified at `18d30f2`.
The next step is the port described in `RECONCILIATION.md` — five fixes onto the live
`frontend/dashboard.html`, not a merge of this branch.
