"""Observe a delivery through the CLI while another process owns its worktree."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/software-factory/scripts"))
from workspace import workspace_lock


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "work"
        self.repo.mkdir()
        self.state = self.root / "state"
        self.env = dict(os.environ, FACTORY_STATE_DIR=str(self.state))
        self.delivery = self.cli(
            "delivery", "open", "--repo", self.repo, "--task", "Publish result"
        ).strip()

    def cli(self, *args, code=0):
        result = subprocess.run(
            [ROOT / "factory", *args],
            env=self.env,
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def view(self, *args):
        return self.cli("delivery", "status", self.delivery, *args)

    def test_failed_claim_retry_and_subject_bound_coordinator_work(self):
        contract = self.root / "contract.json"
        contract.write_text(
            json.dumps(
                [
                    dict(
                        id="read",
                        expect="Result exists",
                        argv=[sys.executable, "-c", "open('result')"],
                    )
                ]
            )
        )
        run = json.loads(
            self.cli(
                "start",
                "--repo",
                self.repo,
                "--task",
                "Verify output",
                "--contract",
                contract,
                "--delivery",
                self.delivery,
            )
        )["run"]
        self.cli("check", run, code=1)
        self.assertIn("Attention · Inspect read", self.view())
        self.cli(
            "delivery",
            "note",
            self.delivery,
            "--work",
            "Comment review",
            "--detail",
            "Checked the reader contract",
            "--evidence",
            str(contract),
        )
        self.assertIn("subject matches", self.view())
        recorded = self.view("--recorded")
        self.assertIn("subject unchecked", recorded)
        self.assertIn("Attention · Inspect read", recorded)
        pipe = self.repo / "pipe"
        os.mkfifo(pipe)
        self.assertIn("subject unchecked", self.view())
        pipe.unlink()
        (self.repo / "result").touch()
        self.cli("check", run)
        history = self.view("--history")
        for detail in [
            "earlier workspace",
            "Check 1 · read · FAIL",
            "Check 2 · read · PASS",
            "Attention · No action recorded",
        ]:
            self.assertIn(detail, history)
        self.assertIn(self.delivery, self.cli("delivery", "status"))

    def test_observe_launch_retry_and_peer_acceptance_under_lock(self):
        run = "a" * 32
        folder = self.state / "consensus" / run
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(
            json.dumps(
                dict(
                    repo=str(self.repo.resolve()),
                    mode="design",
                    task="How should readers open the result?",
                    exchanges=3,
                    subject="old",
                )
            )
        )
        self.assertIn(f"Unlinked candidate · consensus {run}", self.view("--unlinked"))
        self.cli("delivery", "link", self.delivery, "consensus", run)
        for n, state in enumerate(["failed", "starting"], 1):
            path = folder / "opening-a" / f"attempt-{n:04}" / "call"
            path.mkdir(parents=True)
            (path / "receipt.json").write_text(
                json.dumps(
                    dict(
                        status=state,
                        provider="codex",
                        coordinator_pid=os.getpid(),
                        error="transport failed" if n == 1 else "",
                    )
                )
            )
        from unittest.mock import patch

        with (
            patch.dict(os.environ, FACTORY_STATE_DIR=str(self.state)),
            workspace_lock(self.repo),
        ):
            launched = self.view()
        self.assertIn("Launch recorded", launched)
        self.assertIn("transport failed", launched)
        self.assertNotIn("interrupted", launched)

        def turn(n, actor, message, status, accept=None):
            name = f"turn_{n:03}_{actor}.md"
            body = message + "\nSTATUS: " + status
            (folder / name).write_text(body + "\n")
            (folder / name.replace(".md", ".json")).write_text(
                json.dumps(
                    dict(id=name, actor=actor, status=status, accept=accept, text=body)
                )
            )

        retry = folder / "opening-a/attempt-0002/call/receipt.json"
        record = json.loads(retry.read_text())
        record["coordinator_pid"] = 2**30
        retry.write_text(json.dumps(record))
        self.assertIn("Attention · Inspect the interrupted call", self.view())
        record.update(status="failed", error="Command interrupted by its coordinator")
        retry.write_text(json.dumps(record))
        self.assertIn("Attention · Inspect the failed call", self.view())
        replacement = folder / "opening-a/attempt-0003/call/receipt.json"
        replacement.parent.mkdir(parents=True)
        replacement.write_text(
            json.dumps(dict(status="success", provider="codex", text="Try a rename."))
        )
        self.assertIn("Attention · No action recorded", self.view())
        turn(
            1,
            "a",
            "Rename after closing.\nTradeoff: Extra rename buys complete reads.",
            "RESOLUTION_PROPOSED",
        )
        turn(2, "b", "ACCEPT: turn_001_a.md", "CONFIRMED", "turn_001_a.md")
        pending = self.view()
        self.assertIn("Extra rename buys complete reads", pending)
        self.assertIn("awaiting A’s acknowledgment", pending)
        self.assertNotIn("Confirmed decision", pending)
        turn(3, "a", "ACCEPT: turn_001_a.md", "CONFIRMED", "turn_001_a.md")
        self.assertIn("Confirmed decision · Rename after closing.", self.view())
