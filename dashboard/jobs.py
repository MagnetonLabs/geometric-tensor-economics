"""Read-only project job monitor."""

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODEX = Path.home() / ".codex"
STALE = 600
ARTIFACTS = {
    "root": (
        "Research note",
        ["experiments/protocol.md", "benchmarks/report.md", "paper/main.pdf"],
    ),
    "simulation": ("Other", ["src/gte_ade/backtest.py", "benchmarks/report.md"]),
    "analytics": ("Other", ["dashboard/research.py"]),
    "monitor": ("Other", ["dashboard/jobs.py"]),
    "rotation": ("Lean proof", ["lean/Rotation.lean"]),
    "foundations": ("Lean proof", ["lean/GTE.lean"]),
    "feeds": ("Research note", ["docs/feeds.md"]),
    "economic_theory": ("Paper section", ["paper/sections/economics.tex"]),
}
DESIGNS = ["Clocks", "Geometry", "Accounting", "Statistics", "Provenance"]
REVIEW = re.compile(r"([a-zA-Z0-9_-]+)-(claude-code|agy)-review-round-([0-9]+)\.md")
MARKERS = {
    "task_started": "Running",
    "task_complete": "Completed",
    "turn_aborted": "Blocked",
    "turn_failed": "Failed",
}


@lru_cache(maxsize=128)
def lifecycle(path, version):
    """Use mtime and length in the cache key so idle transcripts are scanned once."""
    state, start, end = "Unknown", None, None
    with path.open("rb") as stream:
        for line in stream:
            if b'"event_msg"' not in line or not any(
                key.encode() in line for key in MARKERS
            ):
                continue
            try:
                record = json.loads(line)
                if record["type"] != "event_msg":
                    continue
                marker = MARKERS[record["payload"]["type"]]
                stamp = datetime.fromisoformat(
                    record["timestamp"].replace("Z", "+00:00")
                ).timestamp()
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            state = marker
            if state == "Running":
                start, end = stamp, None
            else:
                end = stamp
    return state, start, end


def snapshot():
    now = time.time()
    jobs, files = [], {}

    def add(ident, label, model, effort, state, kind, start, seen, paths):
        if state == "Running" and now - seen > STALE:
            state = "Unknown"
        terminal = state in ("Completed", "Blocked", "Failed")
        until = now if state == "Running" else seen
        detail = ("Ended " if terminal else "Seen ") + time.strftime(
            "%H:%M:%S", time.localtime(seen)
        )
        links = []
        for relative in paths:
            path = ROOT / relative
            if path.is_file() and path.resolve() == path and path.stat().st_size:
                files[f"/results/{ident}/{len(links)}"] = path
                links.append(path.name)
        jobs.append(
            dict(
                id=ident,
                label=label,
                model=model,
                effort=effort,
                state=state,
                kind=kind,
                detail=detail,
                links=links,
                elapsed=max(0, int(until - start)),
            )
        )

    db = sqlite3.connect(
        (CODEX / "state_5.sqlite").as_uri() + "?mode=ro", uri=True, timeout=1
    )
    try:
        rows = db.execute(
            """SELECT id,agent_path,model,reasoning_effort,created_at,updated_at,rollout_path
                             FROM threads WHERE cwd=? ORDER BY created_at DESC,id""",
            (str(ROOT),),
        ).fetchall()
    finally:
        db.close()
    for thread, agent, model, effort, created, updated, rollout in rows:
        name = (agent or "/root").split("/")[-1]
        kind, paths = ARTIFACTS.get(name, ("Other", []))
        state, start, end, seen = "Unknown", None, None, updated
        try:
            path = Path(rollout).resolve()
            if CODEX / "sessions" in path.parents and path.name.startswith("rollout-"):
                info = path.stat()
                seen = info.st_mtime
                state, start, end = lifecycle(path, (info.st_mtime_ns, info.st_size))
        except (OSError, TypeError):
            pass
        add(
            hashlib.sha256(thread.encode()).hexdigest()[:16],
            name,
            model,
            effort,
            state,
            kind,
            start or created,
            end or seen,
            paths,
        )

    for path in sorted((ROOT / "reviews").glob("*.md")):
        design = re.fullmatch(r"design-([1-5])\.md", path.name)
        review = REVIEW.fullmatch(path.name)
        if not (design or review) or path.resolve() != path or not path.is_file():
            continue
        stat = path.stat()
        if design:
            label = DESIGNS[int(design[1]) - 1] + " · design"
            model, kind = "Claude Opus 5.5", "Design review"
            state = "Completed" if stat.st_size else "Unknown"
        else:
            label = review[1].replace("-", " ") + " · round " + review[3]
            model, kind = (
                ("AGY", "Science review")
                if review[2] == "agy"
                else ("Claude Opus 5.5", "Code review")
            )
            verdict = path.read_text(errors="replace").strip().splitlines()
            state = "Running"
            if verdict:
                state = (
                    "Completed"
                    if verdict[-1].strip() in ("VERDICT: PASS", "VERDICT: PUBLISHABLE")
                    else "Blocked"
                )
        add(
            path.stem,
            label,
            model,
            "",
            state,
            kind,
            getattr(stat, "st_birthtime", stat.st_mtime),
            stat.st_mtime,
            [path.relative_to(ROOT)],
        )
    passed = {}
    for job in jobs:
        review = REVIEW.fullmatch(job["id"] + ".md")
        if review and job["state"] == "Completed":
            group = review[1], review[2]
            passed[group] = max(passed.get(group, 0), int(review[3]))
    for job in jobs:
        review = REVIEW.fullmatch(job["id"] + ".md")
        if review and job["state"] == "Blocked":
            later = passed.get((review[1], review[2]), 0)
            if later > int(review[3]):
                job["state"] = "Superseded"
                job["summary"] = f"Round {later} passed after this attempt."
    return jobs, files


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in ("localhost:8766", "127.0.0.1:8766"):
            return self.send_error(403)
        if self.path in ("/", "/index.html"):
            data = Path(__file__).with_name("index.html").read_bytes()
            mime = "text/html"
        elif self.path == "/api/jobs" or self.path.startswith("/results/"):
            try:
                jobs, files = snapshot()
            except (sqlite3.Error, OSError, TypeError, ValueError):
                return self.send_error(503)
            if self.path == "/api/jobs":
                data = json.dumps(jobs).encode()
                mime = "application/json"
            elif self.path in files:
                path = files[self.path]
                mime = "application/pdf" if path.suffix == ".pdf" else "text/plain"
                data = path.read_bytes()
            else:
                return self.send_error(404)
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header(
            "Content-Type",
            mime + ("; charset=utf-8" if mime.startswith("text") else ""),
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8766), Handler).serve_forever()
