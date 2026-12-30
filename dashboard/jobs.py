"""Read-only project job monitor."""

import hashlib
import json
import os
import re
import sqlite3
import stat as filestat
import time
from contextlib import closing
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
        [
            "docs/information-plan.md",
            "docs/defects.md",
            "docs/information-quality.md",
            "paper/main.pdf",
            "paper/v2/main.pdf",
        ],
    ),
    "simulation": ("Other", ["src/gte_ade/backtest.py", "benchmarks/report.md"]),
    "analytics": ("Other", ["dashboard/research.py"]),
    "monitor": ("Other", ["dashboard/jobs.py"]),
    "rotation": ("Lean proof", ["lean/Rotation.lean"]),
    "foundations": ("Lean proof", ["lean/GTE.lean"]),
    "feeds": ("Research note", ["docs/feeds.md"]),
    "economic_theory": ("Paper section", ["paper/sections/economics.tex"]),
    "v2_lean": ("Lean proof", ["lean/Directed.lean", "lean/V2.md"]),
    "alpha_forecast": ("Research note", ["benchmarks/validation/README.md"]),
    "validation_feeds": ("Other", ["src/gte_ade/validation_data.py"]),
    "exp_ui": ("Other", ["website/components/Experiment.tsx"]),
    "paper_html": ("Other", ["website/components/Reader.tsx"]),
    "source_registry": ("Research note", ["docs/source-registry.md"]),
    "registry_ui": ("Other", ["website/components/SourceExplorer.tsx"]),
    "provenance": ("Research note", ["docs/provenance.md", "docs/receipt-overlap.md"]),
    "tape_quality": ("Research note", ["docs/v2-quality.md"]),
    "v2_predict": ("Research note", ["docs/v2-predict.md"]),
    "v2_execution": ("Research note", ["docs/v2-execution.md"]),
    "v2_replay": ("Research note", ["docs/v2-replay.md"]),
    "v2_rest": ("Research note", ["benchmarks/books/README.md"]),
    "v2_reproduce": ("Research note", ["docs/v2-reproduce.md", "docs/public-check.md"]),
    "v2_news": ("Research note", ["docs/v2-news.md"]),
    "v2_synthetic": ("Research note", ["docs/v2-synthetic.md"]),
    "v2_statistics": ("Research note", ["docs/v2-statistics.md"]),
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


def capture_state(now):
    """Track each recording by its own file metadata and completion marker only."""
    for stem, run, receipt, step in (
        ("replication", "second", "recorded.json", "Later window · stress test"),
        ("holdout", "first", "recorded.json", "Primary evaluation"),
        ("development", "first", "development-quality.json", "Development"),
    ):
        tape = ROOT / "data/raw/v2" / (stem + ".jsonl.gz")
        if tape.resolve() != tape or not tape.is_file():
            continue
        info = tape.stat()
        start = getattr(info, "st_birthtime", info.st_mtime)
        marker = ROOT / "benchmarks/v2" / run / receipt
        if marker.resolve() == marker and marker.is_file() and marker.stat().st_size:
            state = "Completed"
            caption = (
                "Recording closed. Check the research report for quality and results."
            )
        elif info.st_size and 0 <= now - info.st_mtime <= 60:
            state = "Running"
            caption = "Recent writes to the private recording. No performance shown."
        else:
            state = "Unknown"
            caption = "No recent write or completion record."
        yield stem, step, state, start, info.st_mtime, caption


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

    for stem, step, state, start, seen, caption in capture_state(now):
        add(
            "measure-" + stem,
            step + " · BTC/USD recording",
            "GTE-ADE",
            "WebSocket",
            state,
            "Recording",
            start,
            seen,
            [
                "docs/v2-stream.md",
                "experiments/information-protocol.md",
                "experiments/v2-repeat.md",
            ],
        )
        jobs[-1]["summary"] = caption
    try:
        uri = (CODEX / "state_5.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            rows = db.execute(
                """SELECT id,agent_path,model,reasoning_effort,created_at,updated_at,rollout_path
                                 FROM threads WHERE cwd=? ORDER BY created_at DESC,id""",
                (str(ROOT),),
            ).fetchall()
    except sqlite3.Error:
        rows = []
        add(
            "threads",
            "Agent history unavailable",
            "Codex",
            "",
            "Unknown",
            "Other",
            now,
            now,
            [],
        )
    for thread, agent, model, effort, created, updated, rollout in rows:
        name = (agent or "/root").split("/")[-1]
        kind, paths = ARTIFACTS.get(name, ("Other", []))
        state, start, end, seen = "Unknown", None, None, updated
        try:
            path = Path(rollout).resolve()
            if CODEX.resolve() / "sessions" in path.parents and path.name.startswith(
                "rollout-"
            ):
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
            model, kind = "Claude CLI", "Design review"
            state = "Completed" if stat.st_size else "Unknown"
        else:
            label = review[1].replace("-", " ") + " · round " + review[3]
            model, kind = (
                ("AGY", "Science review")
                if review[2] == "agy"
                else ("Claude CLI", "Code review")
            )
            verdict = path.read_text(errors="replace").strip().splitlines()
            state = "Running"
            if verdict and verdict[-1].strip().startswith("VERDICT:"):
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


def read_result(path):
    """Serve a regular result without following a new final symlink."""
    if not path.is_relative_to(ROOT) or path.resolve() != path:
        raise FileNotFoundError()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        if not filestat.S_ISREG(os.fstat(fd).st_mode) or path.resolve() != path:
            raise FileNotFoundError()
        return file.read()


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
                try:
                    data = read_result(path)
                except OSError:
                    return self.send_error(404)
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
