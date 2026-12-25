import argparse
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills/software-factory/scripts")
)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_machine import use_machine
import consensus
import harness
from harness import HarnessError


ANSWERS = {
    "codex": "Require an explicit unit.",
    "claude": "Keep the public API and document seconds.",
}


class ConsensusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.data = self.root / "state"
        env = patch.dict(
            os.environ,
            {
                "FACTORY_STATE_DIR": str(self.data),
                "XDG_CONFIG_HOME": str(self.root / "config"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        use_machine(self, "codex", "claude")
        self.calls, self.failing, self.meeting = [], {}, None
        adapter = patch.object(consensus, "run_turn", side_effect=self.turn)
        adapter.start()
        self.addCleanup(adapter.stop)
        self.parser = argparse.ArgumentParser()
        consensus.register(self.parser.add_subparsers(required=True))

    def turn(self, provider, **call):
        self.calls.append((provider, call))
        if self.meeting:
            self.meeting.wait()
        folder = call["output_dir"]
        folder.mkdir()
        if provider in self.failing:
            (folder / "receipt.json").write_text('{"status": "failed"}')
            raise self.failing[provider]
        record = {
            "status": "success",
            "provider": provider,
            "text": ANSWERS[provider],
            "prompt_sha256": consensus._digest(call["prompt"]),
            "context_sha256": consensus._digest(call["context"]),
            "repo": str(call["repo"]),
        }
        (folder / "receipt.json").write_text(json.dumps(record))

    def called(self):
        """List the calls in report order, because reports run at the same time."""
        return sorted(self.calls, key=lambda call: str(call[1]["output_dir"]))

    def invoke(self, *argv):
        args = self.parser.parse_args(["consensus", *argv])
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = args.func(args)
        return code, json.loads(out.getvalue())

    def start(self, *extra, mode="design"):
        return self.invoke(
            mode, "--task", "Investigate the time unit", "--repo", str(self.repo), *extra
        )

    def as_saved_by(self, version, report):
        """Rewrite a run the way an earlier Factory saved it."""
        directory = Path(report["artifacts"])
        path = directory / "run.json"
        meta = json.loads(path.read_text())
        del meta["reports"], meta["context"]
        meta.update(version=version, exchanges=3)
        if version < 3:
            meta["models"] = {
                slot: binding["model"]
                for slot, binding in meta.pop("participants").items()
            }
        path.write_text(json.dumps(meta))
        for new, old in (("report-1", "opening-a"), ("report-2", "opening-b")):
            (directory / f"{new}.md").unlink(missing_ok=True)
            (directory / new).rename(directory / old)
            for receipt in directory.glob(f"{old}/*/call/receipt.json"):
                record = json.loads(receipt.read_text())
                record["prompt_sha256"] = "the prompt that version sent"
                receipt.write_text(json.dumps(record))
        return directory

    def test_both_models_answer_the_same_question_at_once_and_disagreement_is_shown(self):
        # Each turn waits for the other to start, so neither can depend on the other's report.
        self.meeting = threading.Barrier(2, timeout=10)
        code, out = self.start()
        self.assertEqual((0, "complete", []), (code, out["status"], out["missing"]))
        self.assertEqual(
            [("codex", ANSWERS["codex"]), ("claude", ANSWERS["claude"])],
            [(r["harness"], r["text"]) for r in out["reports"]],
        )
        for report in out["reports"]:
            self.assertEqual(report["text"], Path(report["path"]).read_text())
        (_, first), (_, second) = self.called()
        self.assertEqual(first["prompt"], second["prompt"])
        self.assertIn("Investigate the time unit", first["prompt"])
        self.assertFalse(first["edit"] or second["edit"])
        self.assertEqual((0, out), self.invoke("resume", out["run"]))
        self.assertEqual((0, out), self.invoke("status", out["run"]))
        self.assertEqual(2, len(self.calls))

    def test_viewpoints_share_the_question_and_alternate_between_models(self):
        views = ["a new user", "whoever is on call", "the maintainer"]
        code, out = self.start(
            *(arg for view in views for arg in ("--viewpoint", view)), mode="recommendation"
        )
        self.assertEqual(0, code)
        self.assertEqual(
            list(zip(views, ["codex", "claude", "codex"])),
            [(r["viewpoint"], r["harness"]) for r in out["reports"]],
        )
        prompts = [call["prompt"].replace(view, "") for view, (_, call) in zip(views, self.called())]
        self.assertEqual(1, len(set(prompts)))
        with self.assertRaisesRegex(consensus.ConsensusError, "at least two"):
            self.start("--viewpoint", "only one")

    def test_participants_follow_flags_and_one_harness_is_reported(self):
        self.start("--a", "claude:frontier", "--b", "codex")
        self.assertEqual(
            [("claude", "opus"), ("codex", "gpt-9.2-sol")],
            [(p, c["model"]) for p, c in self.called()],
        )
        self.calls.clear()
        self.start("--tier", "frontier")
        self.assertEqual(
            [("codex", "gpt-9.2-astra"), ("claude", "opus")],
            [(p, c["model"]) for p, c in self.called()],
        )
        self.calls.clear()
        code, out = self.start("--a", "claude", "--b", "claude")
        self.assertEqual(0, code)
        self.assertEqual(["claude", "claude"], [p for p, _ in self.calls])
        self.assertIn("Same-model consensus", out["reductions"][0])

    def test_a_failed_report_keeps_the_other_and_resumes_alone(self):
        self.failing = {"claude": HarnessError("authentication unavailable")}
        code, out = self.start()
        self.assertEqual((2, "blocked", ["report-2"]), (code, out["status"], out["missing"]))
        self.assertEqual([ANSWERS["codex"]], [r["text"] for r in out["reports"]])
        self.assertIn("authentication", out["reason"])
        self.assertEqual((2, out), self.invoke("status", out["run"]))
        self.failing = {}
        code, resumed = self.invoke("resume", out["run"])
        self.assertEqual((0, "complete"), (code, resumed["status"]))
        self.assertEqual(["claude", "codex"], sorted(p for p, _ in self.calls[:2]))
        self.assertEqual(["claude"], [p for p, _ in self.calls[2:]])

    def test_finished_discussion_from_an_earlier_factory_shows_its_openings(self):
        _, out = self.start()
        directory = self.as_saved_by(3, out)
        turn = directory / "turn_001_a.md"
        turn.write_text("ACCEPT")
        code, old = self.invoke("status", out["run"])
        self.assertEqual((0, "complete"), (code, old["status"]))
        self.assertEqual(list(ANSWERS.values()), [r["text"] for r in old["reports"]])
        self.assertEqual([str(turn)], old["earlier_discussion"])

    def test_run_saved_before_participants_resumes_with_its_original_pair(self):
        self.failing = {"claude": HarnessError("Command timed out after 150s")}
        _, out = self.start(
            "--gpt-model", "gpt-9.1-astra", "--opus-model", "opus",
            "--timeout", "150", "--deadline", "720",
        )
        self.as_saved_by(2, out)
        use_machine(self)
        self.failing = {}
        self.calls.clear()
        code, resumed = self.invoke("resume", out["run"])
        self.assertEqual((0, "complete"), (code, resumed["status"]))
        self.assertEqual([("claude", "opus")], [(p, c["model"]) for p, c in self.calls])

    def test_resume_refuses_an_old_receipt_whose_reported_model_differs(self):
        self.failing = {"codex": HarnessError("offline")}
        _, out = self.start("--b", "claude:sonnet")
        receipt = Path(out["artifacts"]) / "report-2/attempt-0001/call/receipt.json"
        saved = json.loads(receipt.read_text())
        saved.update(model_requested="sonnet", model_usage=["claude-opus-fixture"])
        receipt.write_text(json.dumps(saved))
        code, resumed = self.invoke("resume", out["run"])
        self.assertEqual((2, "blocked"), (code, resumed["status"]))
        self.assertIn("not the requested sonnet", resumed["reason"])

    def test_resume_preserves_prelaunch_attempts_and_uses_new_directories(self):
        with (
            patch.object(consensus, "run_turn", harness.run_turn),
            patch.object(harness, "_save", side_effect=KeyboardInterrupt),
            patch.object(harness, "run_worker") as launch,
            self.assertRaises(KeyboardInterrupt),
        ):
            self.start()
        launch.assert_not_called()
        run = next((self.data / "consensus").iterdir())
        orphan = run / "report-1/attempt-0001/call"
        self.assertTrue((orphan / "prompt.txt").exists())
        self.assertFalse((orphan / "receipt.json").exists())
        code, result = self.invoke("resume", run.name)
        self.assertEqual((0, "complete"), (code, result["status"]))
        self.assertFalse((orphan / "receipt.json").exists())
        self.assertEqual(
            (run / "report-1/attempt-0002/call").resolve(),
            self.called()[0][1]["output_dir"].resolve(),
        )

    def test_supervisor_dies_before_provider_group_publication(self):
        # Kill the actual watchdog after forking the gated child and before
        # publishing its PGID. The previous starting receipt survives intact.
        worker = """
import os, signal, sys
from pathlib import Path
import harness

publish = harness._save
def kill_before_group_publication(path, record):
    if record["status"] == "running":
        os.kill(os.getpid(), signal.SIGKILL)
    publish(path, record)
harness._save = kill_before_group_publication
harness._command = lambda *args: [sys.executable, "-c",
    "from pathlib import Path; import sys; Path(sys.argv[1]).touch()", sys.argv[2]]
harness._supervise(Path(sys.argv[1]))
"""
        provider_marker = self.root / "provider-launched"

        def interrupt(script, directory, timeout):
            from workspace import workspace_lock_fds

            env = dict(os.environ, PYTHONPATH=str(Path(script).parent))
            with subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    worker,
                    str(directory),
                    str(provider_marker),
                ],
                env=env,
                stdin=subprocess.PIPE,
                start_new_session=True,
                pass_fds=workspace_lock_fds(),
            ) as child:
                self.assertEqual(child.wait(timeout=6), -signal.SIGKILL)

        with (
            patch.object(consensus, "run_turn", harness.run_turn),
            patch.object(harness, "run_worker", interrupt),
        ):
            _, blocked = self.start()
        directory = Path(blocked["artifacts"])
        receipt = directory / "report-1/attempt-0001/call/receipt.json"
        original = receipt.read_bytes()
        info = json.loads(original)
        self.assertEqual(info["status"], "starting")
        self.assertGreater(info["supervisor_pid"], 0)
        self.assertNotIn("pgid", info)
        code, report = self.invoke("resume", blocked["run"])
        self.assertEqual((code, report["status"]), (0, "complete"), report)
        self.assertFalse(provider_marker.exists())
        self.assertEqual(original, receipt.read_bytes())
        self.assertTrue(
            (directory / "report-1/attempt-0002/call/receipt.json").is_file()
        )

    def test_changed_repo_blocks_resume_and_marks_reports_historical(self):
        self.failing = {"claude": HarnessError("offline")}
        _, out = self.start()
        (self.repo / "new.txt").write_text("different candidate")
        for action in ("status", "resume"):
            code, result = self.invoke(action, out["run"])
            self.assertEqual((2, "blocked"), (code, result["status"]))
            self.assertIn("frozen subject", result["reason"])
        self.assertEqual(2, len(self.calls))

    def test_source_edited_during_the_investigation_stays_invalid_when_restored(self):
        edit = self.repo / "edit.txt"
        turn = self.turn

        def edit_during(provider, **call):
            edit.touch()
            turn(provider, **call)

        # A failed report must not hide the edit from the report that succeeded.
        self.failing = {"claude": HarnessError("offline")}

        with patch.object(consensus, "run_turn", edit_during):
            self.start()
        edit.unlink()
        self.failing = {}
        run = next((self.data / "consensus").iterdir()).name
        for action in ("status", "resume"):
            code, result = self.invoke(action, run)
            self.assertEqual((2, "blocked"), (code, result["status"]))
        self.assertEqual(2, len(self.calls))

    def test_write_workflow_prevents_consensus_launch(self):
        with consensus.workspace_lock(self.repo):
            code, report = self.start()
        self.assertEqual((2, "blocked"), (code, report["status"]))
        self.assertIn("owns", report["reason"])
        self.assertFalse(self.calls)

    def test_locked_coordinator_cannot_race(self):
        self.failing = {"claude": HarnessError("offline")}
        _, out = self.start()
        with consensus._exclusive(Path(out["artifacts"])):
            code, res = self.invoke("resume", out["run"])
        self.assertIn("coordinator", res["reason"])
        self.assertEqual((2, 2), (code, len(self.calls)))

    def test_live_old_session_cannot_be_reissued(self):
        self.failing = {"claude": HarnessError("unavailable")}
        _, out = self.start()
        receipt = Path(out["artifacts"]) / "report-2/attempt-0001/call/receipt.json"
        with subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            start_new_session=True,
        ) as child:
            try:
                receipt.write_text(json.dumps({"status": "running", "pgid": child.pid}))
                _, res = self.invoke("resume", out["run"])
            finally:
                child.terminate()
        self.assertIn("still be active", res["reason"])
        self.assertEqual(2, len(self.calls))


if __name__ == "__main__":
    unittest.main()
