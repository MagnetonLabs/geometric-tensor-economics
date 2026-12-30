import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dashboard import jobs


class JobsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.reviews = self.root / "reviews"
        self.reviews.mkdir()
        codex = self.root / ".codex"
        self.rollout = codex / "sessions/rollout-1.jsonl"
        self.rollout.parent.mkdir(parents=True)
        patcher = patch.multiple(jobs, ROOT=self.root, CODEX=codex)
        patcher.start()
        self.addCleanup(patcher.stop)
        db = sqlite3.connect(codex / "state_5.sqlite")
        db.execute(
            "CREATE TABLE threads(id,agent_path,model,reasoning_effort,created_at,updated_at,rollout_path,cwd)"
        )
        for cwd in [self.root, self.root / "other"]:
            db.execute(
                "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)",
                (
                    "private-id",
                    "/root/feeds",
                    "test",
                    "high",
                    1,
                    2,
                    str(self.rollout),
                    str(cwd),
                ),
            )
        db.commit()
        db.close()

    def test_turns(self):
        for marker, expected in [
            ("task_started", "Running"),
            ("task_complete", "Completed"),
            ("task_started", "Running"),
            ("turn_aborted", "Blocked"),
        ]:
            with self.rollout.open("a") as stream:
                for event in ("event_msg", "response_item"):
                    print(
                        json.dumps(
                            {
                                "type": event,
                                "timestamp": "2026-01-01T00:00:00Z",
                                "payload": {
                                    "type": marker
                                    if event == "event_msg"
                                    else "task_started",
                                    "message": "private-message",
                                },
                            }
                        ),
                        file=stream,
                    )
            rows, files = jobs.snapshot()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["state"], expected)
            self.assertNotIn("private", json.dumps(rows))
            self.assertFalse(files)

    def test_review_states_and_links(self):
        review = self.reviews / "draft-agy-review-round-1.md"
        review.touch()
        self.assertEqual(jobs.snapshot()[0][-1]["state"], "Running")
        os.utime(review, (1, 1))
        self.assertEqual(jobs.snapshot()[0][-1]["state"], "Unknown")
        for word, expected in (
            ("PASS", "Completed"),
            ("PUBLISHABLE", "Completed"),
            ("FAIL", "Blocked"),
        ):
            review.write_text("VERDICT: " + word)
            self.assertEqual(jobs.snapshot()[0][-1]["state"], expected)
        link = next(iter(jobs.snapshot()[1]))
        (self.reviews / "design-1.md").write_text("design")
        (self.reviews / "private.md").write_text("private")
        self.assertEqual(jobs.snapshot()[1][link], review)
        review.unlink()
        review.symlink_to(self.reviews / "private.md")
        self.assertEqual(
            list(jobs.snapshot()[1].values()), [self.reviews / "design-1.md"]
        )

    def test_review_history(self):
        first = self.reviews / "engine-claude-code-review-round-1.md"
        first.write_text("VERDICT: NEEDS_FIX")
        second = self.reviews / "engine-claude-code-review-round-2.md"
        second.write_text("VERDICT: PASS")
        results = {j["id"]: j["state"] for j in jobs.snapshot()[0]}
        self.assertEqual(results[first.stem], "Superseded")
        self.assertEqual(results[second.stem], "Completed")

    def test_capture_is_metadata_only_and_never_exposes_recordings(self):
        base = self.root / "data/raw/v2"
        base.mkdir(parents=True)
        final = base / "holdout.jsonl.gz"
        final.write_text("private-number-749")
        old = base / "development.jsonl.gz"
        old.symlink_to(final)
        rows, files = jobs.snapshot()
        self.assertEqual(rows[0]["state"], "Running")
        self.assertEqual(rows[0]["id"], "measure-holdout")
        self.assertNotIn("private-number", json.dumps(rows))
        self.assertFalse(files)
        self.assertEqual(len(rows), 2)
        os.utime(final, (1, 1))
        self.assertEqual(jobs.snapshot()[0][0]["state"], "Unknown")
        marker = self.root / "benchmarks/v2/first/recorded.json"
        marker.parent.mkdir(parents=True)
        marker.touch()
        self.assertEqual(jobs.snapshot()[0][0]["state"], "Unknown")
        marker.write_text('{"status":"closed"}')
        self.assertEqual(jobs.snapshot()[0][0]["state"], "Completed")

    def test_each_window_uses_its_own_receipt_and_only_file_metadata(self):
        base = self.root / "data/raw/v2"
        base.mkdir(parents=True)
        first = self.root / "benchmarks/v2/first/recorded.json"
        second = self.root / "benchmarks/v2/second/recorded.json"
        first.parent.mkdir(parents=True)
        second.parent.mkdir()
        first.write_text("first private receipt")
        final = base / "replication.jsonl.gz"
        final.write_text("private later messages")
        (base / "holdout.jsonl.gz").write_text("private first messages")
        now = final.stat().st_mtime

        def states(t):
            with patch.object(Path, "open", side_effect=AssertionError("file opened")):
                return {r[0]: r[2] for r in jobs.capture_state(t)}

        self.assertEqual(
            states(now), {"holdout": "Completed", "replication": "Running"}
        )
        self.assertEqual(states(now + 61)["replication"], "Unknown")
        second.symlink_to(first)
        self.assertEqual(states(now + 61)["replication"], "Unknown")
        second.unlink()
        second.touch()
        self.assertEqual(states(now + 61)["replication"], "Unknown")
        second.write_text("second private receipt")
        first.unlink()
        self.assertEqual(
            states(now + 61), {"holdout": "Unknown", "replication": "Completed"}
        )
        rows, links = jobs.snapshot()
        later = next(row for row in rows if row["id"] == "measure-replication")
        self.assertIn("stress test", later["label"])
        for detail in (
            "private later messages",
            "private first messages",
            "second private receipt",
        ):
            self.assertNotIn(detail, json.dumps(rows))
        self.assertFalse(links)
        final.unlink()
        final.symlink_to(base / "holdout.jsonl.gz")
        self.assertNotIn("replication", states(now))

    def test_review_can_be_partial_and_history_can_be_missing(self):
        review = self.reviews / "draft-agy-review-round-1.md"
        review.write_text("Review in progress")
        (jobs.CODEX / "state_5.sqlite").unlink()
        rows, _ = jobs.snapshot()
        self.assertEqual(rows[0]["state"], "Unknown")
        self.assertEqual(rows[-1]["state"], "Running")
        os.utime(review, (1, 1))
        self.assertEqual(jobs.snapshot()[0][-1]["state"], "Unknown")

    def test_local_web_results_and_host_boundary(self):
        import http.client
        import threading

        file = self.reviews / "draft-agy-review-round-1.md"
        file.write_text("VERDICT: PUBLISHABLE")
        server = jobs.ThreadingHTTPServer(("127.0.0.1", 0), jobs.Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)

        def get(path, host="127.0.0.1:8766"):
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("GET", path, headers={"Host": host})
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        self.assertEqual(get("/api/jobs", "bad.example")[0], 403)
        self.assertEqual(get("/api/jobs")[0], 200)
        link = next(iter(jobs.snapshot()[1]))
        self.assertEqual(get(link), (200, file.read_bytes()))
        paths = jobs.snapshot()
        file.unlink()
        with patch.object(jobs, "snapshot", return_value=paths):
            self.assertEqual(get(link)[0], 404)
            file.symlink_to(self.root / ".codex/state_5.sqlite")
            self.assertEqual(get(link)[0], 404)
