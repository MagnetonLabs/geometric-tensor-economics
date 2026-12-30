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
