import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "factory"
IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.com")


class SwarmTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / "repo"
        self.log = self.root / "log.jsonl"
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.root)
        self.commit("start", {
            "ARCHITECTURE.md": "one page",
            "src/billing/invoice.py": "invoice",
            "src/billing/refund.py": "refund",
            "vendor/lib.py": "vendored",
        })

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *IDENTITY, *args], cwd=cwd or self.repo, check=True,
            text=True, capture_output=True,
        ).stdout.strip()

    def commit(self, message, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def add(self, kind, **fields):
        with self.log.open("a") as log:
            log.write(json.dumps(dict(kind=kind, **fields)) + "\n")

    def read(self, *paths, level="code", by="reader"):
        self.add("read", by=by, commit=self.git("rev-parse", "HEAD"), level=level, paths=paths)

    def gate(self, name, passed=True, by=None, **fields):
        by = by or ("caller" if name in {"target", "owner"} else "checker")
        self.add("gate", gate=name, by=by, passed=passed, evidence="notes/1.md",
                 commit=self.git("rev-parse", "HEAD"), **fields)

    def final_pass(self, by, model="opus", brief="brief-1", findings=()):
        self.add("pass", by=by, model=model, brief=brief, findings=findings, commit=self.git("rev-parse", "HEAD"))

    def finding(self, key, by="reader"):
        self.add("finding", id=key, by=by, commit=self.git("rev-parse", "HEAD"), paths=["src/billing/refund.py"],
                 cost="A tax change must be made twice", better="Share one tax rule")

    def status(self, code=2):
        result = subprocess.run(
            [CLI, "swarm", self.log, "--repo", self.repo], text=True, capture_output=True
        )
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return json.loads(result.stdout or result.stderr)

    def refresh(self, prefix):
        """Repeat everything that a changed file makes stale, short of the owner's reading."""
        self.read(".")
        self.read(".", "src", "src/billing", level="design")
        for name in ("rules", "behavior", "redesign", "change-trial"):
            self.gate(name)
        for number in range(3):
            self.final_pass(f"{prefix}-{number}")

    def finish(self):
        """Log everything a finished swarm needs except the owner's reading."""
        self.add("exclude", paths=["vendor"], reason="Copied from upstream")
        self.gate("target", path="ARCHITECTURE.md")
        self.gate("planted-flaws", brief="brief-1", models=["opus"])
        self.refresh("final")

    def test_every_worktree_finds_the_same_swarms_outside_the_repository(self):
        worktree, other = self.root / "worktree", self.root / "other/repo"
        self.git("worktree", "add", "-q", "--detach", worktree)
        self.git("init", "-q", other)
        older = self.repo / ".git/swarm/2026-12-24-whole-repo/log.jsonl"
        older.parent.mkdir(parents=True)
        older.touch()

        def folders(repo):
            result = subprocess.run(
                [CLI, "swarm", "--repo", repo], text=True, capture_output=True, check=True,
                env={**os.environ, "FACTORY_STATE_DIR": str(self.root / "state")},
            )
            return json.loads(result.stdout)

        folder = Path(folders(self.repo)["folder"])
        self.assertTrue(folder.is_relative_to(self.root / "state"))
        log = folder / "2026-12-25-billing/log.jsonl"
        log.parent.mkdir(parents=True)
        log.touch()
        self.assertEqual(folders(self.repo), dict(folder=str(folder), logs=[str(log), str(older)]))
        self.assertEqual(folders(worktree), folders(self.repo))
        self.assertNotEqual(folders(other)["folder"], str(folder))
        forgotten = subprocess.run(
            [CLI, "swarm", "--repo", self.repo, "--commit", "main"], text=True, capture_output=True
        )
        self.assertEqual(forgotten.returncode, 2, forgotten.stdout)

    def test_only_the_owner_finishes_and_a_later_commit_reopens_the_swarm(self):
        self.finish()
        report = self.status()
        self.assertEqual((report["status"], report["unmet"]), ("READY_FOR_OWNER", ["owner gate"]))
        self.assertEqual(report["excluded"], [dict(paths=["vendor"], reason="Copied from upstream")])
        self.gate("owner")
        self.assertEqual(self.status(code=0)["status"], "FINISHED")

        (self.repo / "src/billing/refund.py").chmod(0o755)
        self.commit("make it executable", {})
        report = self.status()
        self.assertEqual(report["status"], "UNFINISHED")
        self.assertEqual(report["coverage"]["code"]["next"], ["src/billing/refund.py"])
        self.assertCountEqual(report["coverage"]["design"]["next"], [".", "src", "src/billing"])
        self.assertEqual(report["passes"]["clean"], 0)
        self.assertEqual(
            {name for name, gate in report["gates"].items() if gate["state"] == "STALE"},
            {"behavior", "rules", "redesign", "change-trial", "owner"},
        )

    def test_the_owner_who_approved_the_target_reads_last(self):
        self.finish()
        self.gate("owner", by="reader")
        self.assertEqual(self.status()["gates"]["owner"]["state"], "NOT_THE_APPROVER")
        self.gate("owner")
        self.final_pass("final-3")
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")
        self.gate("owner")
        self.assertEqual(self.status(code=0)["status"], "FINISHED")

    def test_evidence_names_the_exact_commit_it_describes(self):
        self.finish()
        self.add("read", by="reader", commit="HEAD", level="code", paths=["."])
        self.assertIn("full commit ID", self.status()["error"])

    def test_a_name_with_a_stray_space_is_not_another_worker(self):
        self.finish()
        self.final_pass("final-0 ")
        self.assertIn("space", self.status()["error"])

    def test_a_late_report_on_older_files_does_not_undo_a_current_one(self):
        self.finish()
        before = self.git("rev-parse", "HEAD")
        self.commit("change", {"src/billing/refund.py": "refund v2"})
        self.refresh("second")
        for level in ("code", "design"):
            self.add("read", by="reader", commit=before, level=level, paths=["src/billing"])
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")

    def test_an_entry_cannot_carry_another_kinds_fields(self):
        self.add("exclude", paths=["vendor"], reason="Copied", gate="planted-flaws", models=["untried"])
        self.assertIn("doesn't take gate, models", self.status()["error"])

    def test_an_unknown_commit_is_named_with_its_line(self):
        self.read(".")
        self.add("read", by="reader", commit="1" * 40, level="code", paths=["."])
        self.assertIn(f"line 2: Commit {'1' * 40}", self.status()["error"])

    def test_target_approval_names_the_page_itself(self):
        (self.repo / "TARGET.md").symlink_to("ARCHITECTURE.md")
        self.commit("link", {})
        self.gate("target", path="TARGET.md")
        self.assertIn("regular file", self.status()["error"])

    def test_an_exclusion_covers_only_the_path_it_names(self):
        self.commit("bracketed", {"src/[ab].py": "generated", "src/a.py": "a"})
        self.add("exclude", paths=["src/[ab].py"], reason="Generated")
        unread = self.status()["coverage"]["code"]["next"]
        self.assertIn("src/a.py", unread)
        self.assertNotIn("src/[ab].py", unread)

    def test_reopening_a_dependency_requires_another_reading(self):
        self.finish()
        first_round, before = self.log.read_text(), self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "change")
        changed = self.commit("change", {"src/tax.py": "tax"})
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "change")
        self.refresh("second")
        self.add("reopen", commit=changed, paths=["src/billing/invoice.py"], reason="Its tax rule moved")
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")
        # Without the second round, a report from before the change can arrive after the reopening.
        self.log.write_text(first_round)
        self.add("reopen", commit=changed, paths=["src/billing/invoice.py"], reason="Its tax rule moved")
        self.add("read", by="reader", commit=before, level="code", paths=["src/billing/invoice.py"])
        self.read("src/tax.py")
        coverage = self.status()["coverage"]
        self.assertEqual(coverage["code"]["next"], ["src/billing/invoice.py"])
        self.assertCountEqual(coverage["design"]["next"], [".", "src", "src/billing"])
        self.refresh("third")
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")

    def test_a_misspelled_path_reopens_nothing_silently(self):
        for paths in ([".", "src", "src/billing", "src/billing/invoice.py"], ["src/billing/inovice.py"]):
            self.add("reopen", commit=self.git("rev-parse", "HEAD"), paths=paths, reason="Its tax rule moved")
        error = self.status()["error"]
        self.assertIn("line 2", error)
        self.assertIn("has no src/billing/inovice.py", error)

    def test_a_change_merged_from_an_older_branch_requires_another_reading(self):
        self.commit("shared by both branches", {"src/tax.py": "tax"})
        self.git("checkout", "-q", "-b", "older")
        self.commit("change", {"src/billing/refund.py": "refund v2"})
        self.git("checkout", "-q", "main")
        self.commit("meanwhile", {"README.md": "readme"})
        self.read(".")
        # The change arrives through the merge's second parent, as seen from the reading.
        self.git("checkout", "-q", "older")
        self.git("merge", "-q", "--no-commit", "main")
        self.commit("update", {"README.md": "edited in the merge"})
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "older")
        self.assertEqual(self.status()["coverage"]["code"]["next"], ["README.md", "src/billing/refund.py"])

    def test_a_merge_that_discards_a_fix_requires_another_reading(self):
        self.commit("shared by both branches", {"src/tax.py": "tax"})
        self.finding("tax")
        self.git("checkout", "-q", "-b", "fix")
        fix = self.commit("fix", {"src/billing/refund.py": "refund v2"})
        self.git("checkout", "-q", "main")
        self.commit("meanwhile", {"README.md": "readme"})
        self.finish()
        self.assertEqual(self.status()["passes"]["clean"], 3)
        self.git("merge", "-q", "-s", "ours", "-m", "keep main", "fix")
        self.add("resolution", finding="tax", outcome="fixed", commit=fix, by="fixer", confirmed_by="checker")
        report = self.status()
        self.assertEqual(report["coverage"]["code"]["next"], ["src/billing/refund.py"])
        self.assertCountEqual(report["coverage"]["design"]["next"], [".", "src", "src/billing"])
        self.assertEqual((report["findings"]["fixed"], report["passes"]["clean"]), (1, 0))
        self.assertEqual(report["gates"]["behavior"]["state"], "STALE")

    def test_a_reopening_names_a_merged_commit(self):
        self.git("checkout", "-q", "-b", "change")
        unmerged = self.commit("change", {"src/tax.py": "tax"})
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "change")
        self.git("commit", "-q", "-m", "squashed")
        self.add("reopen", commit=unmerged, paths=["src/billing/invoice.py"], reason="Its tax rule moved")
        self.assertIn(f"line 1: Commit {unmerged} isn't merged", self.status()["error"])

    def test_a_reading_of_an_unmerged_branch_does_not_count(self):
        self.git("checkout", "-q", "-b", "feature")
        self.commit("feature", {"src/tax.py": "another tax"})
        self.read("src/billing/invoice.py")
        self.git("checkout", "-q", "main")
        self.assertIn("src/billing/invoice.py", self.status()["coverage"]["code"]["next"])

    def test_a_finding_closes_only_when_its_fix_is_merged_or_it_is_refuted(self):
        self.finish()
        self.finding("tax")
        self.assertEqual(self.status()["findings"]["next"], ["tax"])

        self.git("checkout", "-q", "-b", "fix")
        fix = self.commit("fix", {"src/tax.py": "tax"})
        self.git("checkout", "-q", "main")
        self.add("resolution", finding="tax", outcome="fixed", commit=fix, by="fixer", confirmed_by="checker")
        self.assertEqual(self.status()["findings"]["next"], ["tax"])
        self.git("merge", "-q", "fix")
        self.assertEqual(self.status()["findings"]["fixed"], 1)

        accepted = self.log.read_text()
        for change, reason in (
            (dict(outcome="deferred", reason="Too small"), "fixed or refuted"),
            (dict(outcome="refuted"), "reason"),
            (dict(outcome="refuted", reason="No caller", confirmed_by="fixer"), "three different workers"),
            (dict(outcome="refuted", reason="No caller", confirmed_by="reader"), "three different workers"),
            (dict(outcome="fixed", commit=fix, by="reader"), "three different workers"),
        ):
            with self.subTest(change):
                self.log.write_text(accepted)
                self.add("resolution", **{**dict(finding="tax", by="fixer", confirmed_by="checker"), **change})
                self.assertIn(reason, self.status()["error"])

    def test_final_passes_count_only_when_fresh_and_empty(self):
        self.finish()
        self.final_pass("reader")
        self.final_pass("final-0")
        self.final_pass("new-model", model="untried")
        self.final_pass("new-brief", brief="brief-2")
        self.final_pass("final-3", findings=["late"])
        self.assertEqual(
            {p["by"]: p["state"] for p in self.status()["passes"]["current"]},
            {"final-0": "NOT_INDEPENDENT", "final-1": "CLEAN", "final-2": "CLEAN", "final-3": "PENDING",
             "new-model": "UNTESTED", "new-brief": "UNTESTED", "reader": "NOT_INDEPENDENT"},
        )
        self.assertEqual(self.status()["findings"]["next"], ["late"])
        self.finding("late", by="final-3")
        self.assertEqual(self.status()["passes"]["clean"], 2)
        self.add("resolution", finding="late", outcome="refuted", reason="The rules differ by law",
                 by="fixer", confirmed_by="checker")
        self.assertEqual(self.status()["passes"]["clean"], 3)
        # The reviewed commit can't also be the fix for what the review found.
        self.add("resolution", finding="late", outcome="fixed", commit=self.git("rev-parse", "HEAD"),
                 by="fixer", confirmed_by="checker")
        report = self.status()
        self.assertEqual(report["findings"]["next"], ["late"])
        self.assertIn("clean passes", report["unmet"])

    def test_a_fix_must_merge_after_the_commit_its_finding_names(self):
        earlier = self.commit("earlier", {"src/billing/refund.py": "refund v2"})
        seen = self.commit("seen", {"README.md": "readme"})
        self.finding("tax")
        self.git("checkout", "-q", "-b", "fix")
        unmerged = self.commit("fix", {"README.md": "fixed"})
        self.git("checkout", "-q", "main")
        self.commit("unrelated", {"README.md": "readme v2"})
        for fix in (earlier, seen, unmerged):
            self.add("resolution", finding="tax", outcome="fixed", commit=fix, by="fixer", confirmed_by="checker")
            self.assertEqual(self.status()["findings"]["next"], ["tax"])

    def test_undoing_a_fix_requires_another_reading(self):
        self.read(".")
        self.read(".", "src", "src/billing", "vendor", level="design")
        self.finding("tax")
        self.commit("edit", {"src/billing/refund.py": "refund v2"})
        fix = self.commit("tests only", {"README.md": "readme"})
        self.read("README.md")
        self.add("resolution", finding="tax", outcome="fixed", commit=fix, by="fixer", confirmed_by="checker")
        self.commit("undo", {"src/billing/refund.py": "refund"})
        report = self.status()
        self.assertEqual(report["findings"]["fixed"], 1)
        self.assertEqual(report["coverage"]["code"]["next"], ["src/billing/refund.py"])
        self.assertCountEqual(report["coverage"]["design"]["next"], [".", "src", "src/billing"])
        self.read("src/billing/refund.py")
        self.assertEqual(self.status()["coverage"]["code"]["next"], [])

    def test_undone_work_does_not_bring_back_final_evidence(self):
        self.finish()
        self.commit("change", {"src/billing/refund.py": "refund v2"})
        self.commit("undo", {"src/billing/refund.py": "refund"})
        report = self.status()
        self.assertEqual(report["passes"]["clean"], 0)
        self.assertEqual(report["gates"]["behavior"]["state"], "STALE")
        self.refresh("second")
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")

    def test_a_commit_that_changes_nothing_fixes_nothing(self):
        self.finding("tax")
        self.git("commit", "-q", "--allow-empty", "-m", "fix")
        self.add("resolution", finding="tax", outcome="fixed", commit=self.git("rev-parse", "HEAD"),
                 by="fixer", confirmed_by="checker")
        self.assertEqual(self.status()["findings"]["next"], ["tax"])

    def test_a_pass_lists_only_its_reviewers_findings_on_the_same_files(self):
        self.finish()
        for key, by in (("early", "reader"), ("late", "final-3")):
            self.finding(key, by=by)
            self.add("resolution", finding=key, outcome="refuted", reason="The rules differ by law",
                     by="fixer", confirmed_by="checker")
        accepted = self.log.read_text()
        self.final_pass("final-4", findings=["early"])
        self.assertIn("Finding early is logged for another", self.status()["error"])
        self.log.write_text(accepted)
        self.commit("unrelated", {"README.md": "readme"})
        self.final_pass("final-4", findings=["new", "new"])
        self.assertIn("same thing twice", self.status()["error"])
        self.log.write_text(accepted)
        self.final_pass("final-3", findings=["late"])
        self.assertIn("Finding late is logged for another", self.status()["error"])

    def test_an_earlier_reporter_is_not_a_fresh_reviewer(self):
        self.finish()
        self.finding("early", by="scout")
        self.add("resolution", finding="early", outcome="refuted", reason="The rules differ by law",
                 by="fixer", confirmed_by="checker")
        self.final_pass("scout")
        states = {p["by"]: p["state"] for p in self.status()["passes"]["current"]}
        self.assertEqual(states["scout"], "NOT_INDEPENDENT")

    def test_target_approval_covers_one_page_and_one_scope(self):
        self.finish()
        self.add("exclude", paths=["src/billing/refund.py"], reason="Hard to change")
        self.assertEqual(self.status()["gates"]["target"]["state"], "STALE")
        self.gate("target", path="ARCHITECTURE.md")
        self.assertEqual(self.status()["gates"]["target"]["state"], "HELD")
        self.commit("redraw", {"ARCHITECTURE.md": "another page"})
        self.assertEqual(self.status()["gates"]["target"]["state"], "STALE")

    def test_a_flaw_found_at_the_end_requires_a_new_planted_set(self):
        self.finish()
        self.final_pass("final-3", findings=["late"])
        self.assertIn("clean passes", self.status()["unmet"])
        self.finding("late", by="final-3")
        fix = self.commit("fix", {"src/billing/refund.py": "refund v2"})
        self.add("resolution", finding="late", outcome="fixed", commit=fix, by="fixer", confirmed_by="checker")
        self.refresh("second")
        self.assertEqual(self.status()["unmet"], ["planted-flaws gate", "owner gate"])
        self.gate("planted-flaws", brief="brief-1", models=["opus"])
        self.assertEqual(self.status()["status"], "READY_FOR_OWNER")

    def test_a_failed_check_replaces_an_earlier_success(self):
        self.finish()
        self.gate("planted-flaws", passed=False, brief="brief-1", models=["opus"])
        self.assertEqual(self.status()["unmet"], ["planted-flaws gate", "owner gate"])


if __name__ == "__main__":
    unittest.main()
