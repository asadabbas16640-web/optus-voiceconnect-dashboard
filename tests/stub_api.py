"""In-memory test double for the OPTUS VoiceConnect API.

Test scaffolding only. It implements the endpoint contract the dashboard
consumes so the UI can be exercised end-to-end with synthetic data. It is not
the production backend and must never be deployed.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _find(rows: list[dict], row_id: str) -> dict:
    for row in rows:
        if row["id"] == row_id:
            return row
    raise KeyError(row_id)


class StubState:
    def __init__(self) -> None:
        self.agents: list[dict] = []
        self.contacts: list[dict] = []
        self.campaigns: list[dict] = []
        self.queue: dict[str, list[dict]] = {}
        self.calls: list[dict] = []
        self.appointments: list[dict] = []
        self.settings: dict[str, str] = {}
        self.webhooks: list[dict] = []
        self.usage: list[dict] = []
        self.opt_outs: set[str] = set()
        self.sessions: dict[str, list[dict]] = {}
        self.emergency_stop = False
        self.require_token: str | None = None
        self.requests: list[dict] = []
        self.faults: dict[str, int] = {}
        self.latency_ms = 0
        self.lock = threading.Lock()

    def record(self, method: str, path: str, query: dict, body, auth: str | None = None) -> None:
        with self.lock:
            self.requests.append(
                {
                    "method": method,
                    "path": path,
                    "query": query,
                    "body": body,
                    "auth": auth,
                    "at": _now(),
                }
            )

    def take_fault(self, path: str) -> int | None:
        with self.lock:
            remaining = self.faults.get(path, 0)
            if remaining:
                self.faults[path] = remaining - 1
                return 500
            return None


class _Handler(BaseHTTPRequestHandler):
    state: StubState
    protocol_version = "HTTP/1.1"
    # Avoid Nagle + delayed-ACK stalls on loopback, which otherwise add ~50 ms
    # to small keep-alive responses and pollute latency measurements.
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args):  # noqa: A003 - silence default stderr logging
        pass

    # ---- plumbing -------------------------------------------------------
    def _send(self, code: int, payload) -> None:
        raw = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def do_OPTIONS(self):  # noqa: N802
        self._send(204, None)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw.decode()

    # ---- routing --------------------------------------------------------
    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self):  # noqa: N802
        self._dispatch("PUT")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        body = self._body() if method in {"POST", "PUT"} else None
        st = self.state
        st.record(method, path, query, body, self.headers.get("Authorization"))

        if st.require_token and not path.startswith("/__stub/"):
            if self.headers.get("Authorization") != f"Bearer {st.require_token}":
                self._send(401, {"detail": "missing or invalid token"})
                return

        if st.latency_ms:
            time.sleep(st.latency_ms / 1000)

        fault = st.take_fault(path)
        if fault:
            self._send(fault, {"detail": "injected fault"})
            return

        try:
            payload = self._route(method, path, query, body)
        except KeyError as exc:
            detail = f"no route: {exc}" if str(exc).startswith("/") else f"not found: {exc}"
            self._send(404, {"detail": detail})
            return
        except ValueError as exc:
            self._send(400, {"detail": str(exc)})
            return
        except Exception as exc:  # keep the server alive for the rest of a probe
            self._send(500, {"detail": f"stub error: {type(exc).__name__}: {exc}"})
            return
        self._send(200, payload)

    def _route(self, method: str, path: str, q: dict, body):
        st = self.state
        parts = [p for p in path.split("/") if p]

        if path == "/__stub/requests":
            return st.requests
        if path == "/__stub/reset":
            st.__init__()
            return {"ok": True}
        if path == "/__stub/faults":
            st.faults = dict(body or {})
            return {"ok": True}
        if path == "/__stub/latency":
            st.latency_ms = int((body or {}).get("ms", 0))
            return {"ok": True}

        if path == "/health":
            return {"ok": True, "emergency_stop": st.emergency_stop, "model": "stub-model"}

        if path == "/emergency-stop" and method == "POST":
            st.emergency_stop = q.get("on", "false").lower() in {"1", "true", "yes"}
            return {"ok": True, "emergency_stop": st.emergency_stop}

        if path == "/analytics":
            outcomes: dict[str, int] = {}
            for call in st.calls:
                outcomes[call["status"]] = outcomes.get(call["status"], 0) + 1
            return {
                "agents": len(st.agents),
                "contacts": len(st.contacts),
                "calls": len(st.calls),
                "appointments": len(st.appointments),
                "opt_outs": len(st.opt_outs),
                "queued": sum(len(v) for v in st.queue.values()),
                "outcomes": outcomes,
            }

        if path == "/agents":
            if method == "GET":
                return st.agents
            if method == "POST":
                agent = {
                    "id": "ag-" + uuid.uuid4().hex[:8],
                    "name": (body or {}).get("name") or "Untitled",
                    "voice": (body or {}).get("voice") or "af_heart",
                    "model": (body or {}).get("model") or "",
                    "greeting": (body or {}).get("greeting") or "",
                    "system_prompt": (body or {}).get("system_prompt") or "",
                    "knowledge": "",
                }
                st.agents.append(agent)
                return agent
        if len(parts) == 3 and parts[0] == "agents" and parts[2] == "knowledge" and method == "PUT":
            agent = _find(st.agents, parts[1])
            agent["knowledge"] = (body or {}).get("knowledge", "")
            return agent
        if len(parts) == 2 and parts[0] == "agents" and method == "PUT":
            agent = _find(st.agents, parts[1])
            agent.update({k: v for k, v in (body or {}).items() if k in agent and k != "knowledge"})
            return agent

        if path == "/chat" and method == "POST":
            data = body or {}
            sid = data.get("session_id") or "sess-" + uuid.uuid4().hex[:8]
            turn = {"role": "user", "content": data.get("message", ""), "ts": _now()}
            reply = f"stub reply to: {data.get('message', '')}"
            st.sessions.setdefault(sid, []).extend([turn, {"role": "assistant", "content": reply, "ts": _now()}])
            return {"session_id": sid, "reply": reply, "tools_executed": []}

        if path == "/contacts":
            if method == "GET":
                needle = (q.get("q") or "").lower()
                if not needle:
                    return st.contacts
                return [
                    c
                    for c in st.contacts
                    if needle in json.dumps(c).lower()
                ]
            if method == "POST":
                data = body or {}
                if not (data.get("phone") or data.get("email")):
                    raise ValueError("phone or email required")
                contact = {"id": "c-" + uuid.uuid4().hex[:8], **data}
                st.contacts.append(contact)
                return contact
        if path == "/contacts/import" and method == "POST":
            csv = (body or {}).get("csv") or ""
            added = skipped = 0
            lines = [ln for ln in csv.strip().splitlines()]
            for line in lines[1:]:
                cells = [c.strip() for c in line.split(",")]
                if len(cells) < 4:
                    skipped += 1
                    continue
                practice, name, email, phone = cells[:4]
                notes = cells[4] if len(cells) > 4 else ""
                if any(c.get("email") == email and c.get("phone") == phone for c in st.contacts):
                    skipped += 1
                    continue
                st.contacts.append(
                    {
                        "id": "c-" + uuid.uuid4().hex[:8],
                        "practice": practice,
                        "name": name,
                        "email": email,
                        "phone": phone,
                        "notes": notes,
                    }
                )
                added += 1
            return {"added": added, "skipped_duplicates": skipped}

        if path == "/consent/opt-out" and method == "POST":
            st.opt_outs.add(q.get("phone", ""))
            return {"ok": True}

        if path == "/campaigns":
            if method == "GET":
                return st.campaigns
            if method == "POST":
                data = body or {}
                campaign = {
                    "id": "camp-" + uuid.uuid4().hex[:6],
                    "name": data.get("name") or "Untitled",
                    "agent_id": data.get("agent_id"),
                    "ctype": data.get("ctype") or "",
                }
                st.campaigns.append(campaign)
                st.queue.setdefault(campaign["id"], [])
                return campaign

        if len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "queue":
            cid = parts[1]
            if method == "GET":
                return st.queue.get(cid, [])
            if method == "POST":
                rows = st.queue.setdefault(cid, [])
                queued = blocked = 0
                for contact in st.contacts:
                    if contact.get("phone") in st.opt_outs:
                        blocked += 1
                        continue
                    if any(r.get("phone") == contact.get("phone") for r in rows):
                        continue
                    rows.append(
                        {
                            "id": "q-" + uuid.uuid4().hex[:6],
                            "name": contact.get("name"),
                            "phone": contact.get("phone"),
                            "state": "queued",
                            "outcome": None,
                        }
                    )
                    queued += 1
                return {"queued": queued, "skipped_consent_blocked": blocked}

        if len(parts) == 3 and parts[0] == "queue" and parts[2] == "outcome" and method == "POST":
            data = body or {}
            for rows in st.queue.values():
                for row in rows:
                    if row["id"] == parts[1]:
                        row["state"] = data.get("state", row["state"])
                        row["outcome"] = data.get("outcome")
                        st.calls.append(
                            {
                                "id": "call-" + uuid.uuid4().hex[:6],
                                "direction": "outbound",
                                "agent_id": data.get("agent_id") or "",
                                "lead": row.get("name"),
                                "status": "completed" if data.get("state") == "done" else "pending",
                                "created_at": _now(),
                            }
                        )
                        return row
            raise KeyError(parts[1])

        if path == "/calls":
            return st.calls

        if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "transcript":
            return st.sessions.get(parts[1], [])

        if path == "/appointments":
            if method == "GET":
                return st.appointments
            if method == "POST":
                data = body or {}
                appt = {"id": "appt-" + uuid.uuid4().hex[:6], **data}
                st.appointments.append(appt)
                return appt

        if len(parts) == 2 and parts[0] == "settings":
            key = parts[1]
            if method == "GET":
                return {"value": st.settings.get(key, "")}
            if method == "PUT":
                st.settings[key] = (body or {}).get("value", "")
                return {"ok": True}

        if path == "/webhooks":
            if method == "GET":
                return st.webhooks
            if method == "POST":
                hook = {"url": q.get("url", ""), "events": q.get("events", ""), "secret": q.get("secret", "")}
                st.webhooks.append(hook)
                return hook

        if path == "/usage" and method == "POST":
            item = {
                "item": q.get("item", ""),
                "qty": q.get("qty", ""),
                "unit": q.get("unit", ""),
                "est": q.get("est_cost", ""),
            }
            st.usage.append(item)
            return item

        if path == "/costs":
            total = 0.0
            for row in st.usage:
                try:
                    total += float(row.get("est") or 0)
                except ValueError:
                    pass
            return {"items": st.usage, "total_est": round(total, 2)}

        raise KeyError(path)


def start(port: int = 0) -> tuple[ThreadingHTTPServer, StubState, str]:
    state = StubState()
    handler = type("BoundHandler", (_Handler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, state, f"http://127.0.0.1:{server.server_address[1]}"


if __name__ == "__main__":
    import sys

    requested = int(sys.argv[1]) if len(sys.argv) > 1 else 8120
    srv, _, url = start(requested)
    print(f"stub API listening on {url}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
