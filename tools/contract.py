"""Extract the HTTP contract the dashboard consumes and probe a server against it.

The dashboard is the only client of the VoiceConnect API that exists in this
repository, so its `api(...)` call sites are the authoritative record of the
endpoints it needs. This tool turns those call sites into a machine-readable
contract, and can probe any server (the test double, or the real backend once it
is reachable) to report which endpoints it implements.

Usage:
    python tools/contract.py extract --out contract/dashboard-api-contract.json
    python tools/contract.py probe --base-url http://127.0.0.1:8120
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALL = "api("
METHOD_RE = re.compile(r"method\s*:\s*'(GET|POST|PUT|DELETE|PATCH)'")
PLACEHOLDER = "{id}"


def _split_top_level(expr: str) -> list[str]:
    """Split a JS expression on '+' outside of string literals."""
    parts, buf, quote, depth = [], "", None, 0
    for ch in expr:
        if quote:
            buf += ch
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
            buf += ch
        elif ch in "([{":
            depth += 1
            buf += ch
        elif ch in ")]}":
            depth -= 1
            buf += ch
        elif ch == "+" and depth == 0:
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


def _normalise(expr: str) -> tuple[str, bool]:
    """Turn a JS path expression into a path template; report if it is dynamic."""
    dynamic = False
    out = ""
    for part in _split_top_level(expr):
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "'\"":
            out += part[1:-1]
        elif "?" in part:
            dynamic = True
            out += "?q=" + PLACEHOLDER
        else:
            dynamic = True
            out += PLACEHOLDER
    return out, dynamic


def _first_argument(text: str, start: int) -> str:
    """Return the first argument of the call whose '(' ends at `start`."""
    depth, i, quote = 1, start + 1, None
    begin = start + 1
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return text[begin:i]
        elif ch == "," and depth == 1:
            return text[begin:i]
        i += 1
    raise ValueError("unbalanced call")


def extract_endpoints(html: str) -> list[dict]:
    found: dict[tuple[str, str], dict] = {}
    for match in re.finditer(re.escape(CALL), html):
        open_paren = match.end() - 1
        try:
            arg = _first_argument(html, open_paren)
        except ValueError:
            continue
        if not arg.strip():
            continue
        path, dynamic = _normalise(arg)
        if not path.startswith("/"):
            continue
        call_text = html[open_paren : open_paren + 400]
        method_match = METHOD_RE.search(call_text)
        method = method_match.group(1) if method_match else "GET"
        line = html[: match.start()].count("\n") + 1
        key = (method, path)
        if key not in found:
            found[key] = {
                "method": method,
                "path": path,
                "dynamic": dynamic,
                "first_seen_line": line,
            }
    return sorted(found.values(), key=lambda e: (e["path"], e["method"]))


MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def probe(
    base_url: str, endpoints: list[dict], token: str | None = None, allow_writes: bool = False
) -> list[dict]:
    """Probe a server for each endpoint. Mutating calls are skipped unless allowed,
    so pointing this at a real backend cannot create or change records."""
    base = base_url.rstrip("/")
    results = []
    for endpoint in endpoints:
        if endpoint["method"] in MUTATING and not allow_writes:
            results.append(
                {
                    **endpoint,
                    "probe_status": None,
                    "probe_detail": "skipped: mutating call, pass --allow-writes",
                    "implemented": None,
                }
            )
            continue
        url = base + endpoint["path"].replace(PLACEHOLDER, "probe-id")
        data = b"{}" if endpoint["method"] in {"POST", "PUT", "PATCH"} else None
        request = urllib.request.Request(url, data=data, method=endpoint["method"])
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status, detail = response.status, ""
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read().decode(errors="replace")
            try:
                detail = json.loads(raw).get("detail", "")
            except (json.JSONDecodeError, AttributeError):
                detail = raw[:120]
        except (urllib.error.URLError, TimeoutError) as exc:
            status, detail = 0, str(exc)
        # A 404 whose body names no resource means the route itself is missing.
        # Heuristic: FastAPI's bare "Not Found" and this project's "no route: ..." both
        # mean "unimplemented"; any other 404 is treated as "route exists, record missing".
        text = str(detail).strip().lower()
        missing = status == 404 and (text == "not found" or text.startswith("no route"))
        results.append({**endpoint, "probe_status": status, "probe_detail": detail, "implemented": not missing})
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["extract", "probe"])
    parser.add_argument("--html", default=str(ROOT / "index.html"))
    parser.add_argument("--out", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--token", default="")
    parser.add_argument("--allow-writes", action="store_true")
    args = parser.parse_args()

    endpoints = extract_endpoints(Path(args.html).read_text())

    if args.command == "extract":
        payload = {
            "source": "index.html",
            "generated_by": "tools/contract.py",
            "note": "Endpoints the dashboard calls. {id} marks a dynamic path segment.",
            "endpoint_count": len(endpoints),
            "endpoints": endpoints,
        }
        text = json.dumps(payload, indent=2)
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n")
            print(f"wrote {out} ({len(endpoints)} endpoints)")
        else:
            print(text)
        return 0

    if not args.base_url:
        print("--base-url is required for probe", file=sys.stderr)
        return 2
    results = probe(args.base_url, endpoints, args.token or None, args.allow_writes)
    implemented = sum(1 for r in results if r["implemented"])
    skipped = sum(1 for r in results if r["implemented"] is None)
    print(json.dumps({"base_url": args.base_url, "total": len(results), "implemented": implemented,
                      "skipped": skipped, "results": results}, indent=2))
    return 0 if implemented + skipped == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
