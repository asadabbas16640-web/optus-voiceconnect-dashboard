"""Inventory the private VoiceConnect backend so its prior work can be recovered.

Read-only: it calls the GitHub API and never writes to the repository. It records
branches, commits, pull requests, issues, workflows, releases, deployments and the
markers that reveal which implementation is the latest working one (AGENTS.md,
tests, Dockerfile, IaC, CI). Output is a markdown recovery report.

Usage:
    GITHUB_TOKEN=... python tools/recover_backend.py
    GITHUB_TOKEN=... python tools/recover_backend.py --repo owner/name --out backend-recovery.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://api.github.com"
DEFAULT_REPO = "asadabbas16640-web/optus-voiceconnect"
MARKERS = [
    "AGENTS.md",
    ".agents",
    "README.md",
    "Dockerfile",
    "docker-compose.yml",
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "tests",
    ".github/workflows",
    "deploy",
    "infra",
    "terraform",
    "k8s",
    "Makefile",
]


def call(path: str, token: str):
    request = urllib.request.Request(f"{API}{path}")
    request.add_header("Accept", "application/vnd.github+json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            detail = json.loads(body).get("message", body[:120])
        except json.JSONDecodeError:
            detail = body[:120]
        return exc.code, {"error": detail}
    except (urllib.error.URLError, TimeoutError) as exc:
        return 0, {"error": str(exc)}


def collect(repo: str, token: str) -> dict:
    out: dict = {"repo": repo, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    status, meta = call(f"/repos/{repo}", token)
    out["repository"] = {"status": status, "data": meta if status != 200 else {
        k: meta.get(k) for k in ("full_name", "private", "default_branch", "pushed_at", "size",
                                 "description", "archived", "open_issues_count")
    }}
    if status != 200:
        out["reachable"] = False
        return out
    out["reachable"] = True

    status, branches = call(f"/repos/{repo}/branches?per_page=100", token)
    out["branches"] = {"status": status, "names": [b["name"] for b in branches] if isinstance(branches, list) else branches}

    status, commits = call(f"/repos/{repo}/commits?per_page=30", token)
    out["recent_commits"] = {"status": status, "items": [
        {"sha": c["sha"][:8], "date": c["commit"]["author"]["date"], "author": c["commit"]["author"]["name"],
         "message": c["commit"]["message"].splitlines()[0]}
        for c in commits
    ] if isinstance(commits, list) else commits}

    status, prs = call(f"/repos/{repo}/pulls?state=all&per_page=50", token)
    out["pull_requests"] = {"status": status, "items": [
        {"number": p["number"], "state": p["state"], "draft": p.get("draft"), "title": p["title"],
         "head": p["head"]["ref"], "base": p["base"]["ref"], "merged": p.get("merged_at")}
        for p in prs
    ] if isinstance(prs, list) else prs}

    status, issues = call(f"/repos/{repo}/issues?state=all&per_page=50", token)
    out["issues"] = {"status": status, "count": len(issues) if isinstance(issues, list) else issues}

    status, workflows = call(f"/repos/{repo}/actions/workflows", token)
    out["workflows"] = {"status": status, "items": [w["name"] for w in workflows.get("workflows", [])] if isinstance(workflows, dict) else workflows}

    status, runs = call(f"/repos/{repo}/actions/runs?per_page=10", token)
    out["workflow_runs"] = {"status": status, "items": [
        {"name": r["name"], "branch": r.get("head_branch"), "conclusion": r.get("conclusion"),
         "created_at": r.get("created_at")}
        for r in runs.get("workflow_runs", [])
    ] if isinstance(runs, dict) else runs}

    status, releases = call(f"/repos/{repo}/releases?per_page=10", token)
    out["releases"] = {"status": status, "items": [r["tag_name"] for r in releases] if isinstance(releases, list) else releases}

    status, deployments = call(f"/repos/{repo}/deployments?per_page=10", token)
    out["deployments"] = {"status": status, "count": len(deployments) if isinstance(deployments, list) else deployments}

    status, tree = call(f"/repos/{repo}/git/trees/{out['repository']['data']['default_branch']}?recursive=1", token)
    paths = [t["path"] for t in tree.get("tree", [])] if isinstance(tree, dict) and "tree" in tree else []
    out["markers"] = {"status": status, "present": [m for m in MARKERS if any(p == m or p.startswith(m + "/") for p in paths)],
                      "file_count": len(paths)}
    return out


def render(report: dict) -> str:
    lines = [f"# Backend recovery report — {report['repo']}", "", f"Generated {report['generated_at']} (read-only).", ""]
    if not report.get("reachable"):
        repo = report["repository"]
        lines += [
            "## Not reachable",
            "",
            f"GitHub API returned **{repo['status']}**: `{repo['data'].get('error', '')}`",
            "",
            "No inventory was possible. Nothing was inferred about the contents of this repository.",
            "",
            "## What to do when access is granted",
            "",
            "```bash",
            "GITHUB_TOKEN=... python tools/recover_backend.py",
            "python tools/contract.py probe --base-url https://<backend-host>   # read-only",
            "```",
        ]
        return "\n".join(lines) + "\n"

    r = report["repository"]["data"]
    lines += [
        "## Repository",
        "",
        f"- default branch: `{r['default_branch']}`",
        f"- last push: {r['pushed_at']}",
        f"- private: {r['private']}, archived: {r['archived']}, size: {r['size']} KB",
        "",
        "## Branches",
        "",
        ", ".join(f"`{b}`" for b in report["branches"]["names"]) or "none",
        "",
        "## Recent commits",
        "",
        "| SHA | Date | Author | Message |",
        "| --- | --- | --- | --- |",
    ]
    for c in report["recent_commits"]["items"]:
        lines.append(f"| `{c['sha']}` | {c['date']} | {c['author']} | {c['message']} |")
    lines += ["", "## Pull requests", "", "| # | State | Head → Base | Title |", "| --- | --- | --- | --- |"]
    for p in report["pull_requests"]["items"]:
        state = "merged" if p["merged"] else ("draft" if p["draft"] else p["state"])
        lines.append(f"| {p['number']} | {state} | `{p['head']}` → `{p['base']}` | {p['title']} |")
    lines += [
        "",
        "## Automation and delivery",
        "",
        f"- workflows: {', '.join(report['workflows']['items']) or 'none'}",
        f"- releases: {', '.join(report['releases']['items']) or 'none'}",
        f"- deployments recorded: {report['deployments']['count']}",
        f"- open/closed issues: {report['issues']['count']}",
        "",
        "## Implementation markers on the default branch",
        "",
        f"- present: {', '.join(f'`{m}`' for m in report['markers']['present']) or 'none'}",
        f"- files in tree: {report['markers']['file_count']}",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--out", default="backend-recovery.md")
    parser.add_argument("--json", default="")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "")
    report = collect(args.repo, token)
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(report, handle, indent=2)
    with open(args.out, "w") as handle:
        handle.write(render(report))
    print(render(report))
    return 0 if report.get("reachable") else 1


if __name__ == "__main__":
    sys.exit(main())
