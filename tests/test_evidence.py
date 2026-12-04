"""Exercise the installed command boundary, with real repos and independent oracles."""

import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "factory"


class FactoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name).resolve()
        self.repo = self.home / "target"
        self.repo.mkdir()
        self.env = dict(
            os.environ,
            FACTORY_STATE_DIR=str(self.home / "state"),
            XDG_CONFIG_HOME=str(self.home / "config"),
            FACTORY_HOST="none",
        )
        # Installer tests set HOME; a real Claude Code configuration must not leak in.
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.git("init", "-q", "-b", "trunk")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "fixture")
        (self.repo / "maths.py").write_text("def add(a,b): return a-b\n")
        self.git("add", "maths.py")
        self.git("commit", "-qm", "fixture")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args])

    def cli(self, *args, code=0):
        p = subprocess.run(
            [str(CLI), *map(str, args)],
            cwd=self.repo,
            env=self.env,
            text=True,
            capture_output=True,
        )
        if code is not None:
            self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        return json.loads(p.stdout or p.stderr)

    def start(self, claims=None, extra=()):
        (self.home / "consumer.py").write_text(
            "import os,sys\nsys.path.insert(0,os.getcwd())\nfrom maths import add\nassert add(2,3)==5 and add(-3,2)==-1\n"
        )
        path = self.home / "contract.json"
        path.write_text(
            json.dumps(
                claims
                or [dict(id="sum", expect="correct addition", oracle="consumer.py")]
            )
        )
        return self.cli(
            "start",
            "--repo",
            self.repo,
            "--task",
            "repair addition",
            "--contract",
            path,
            *extra,
        )["run"]

    def test_wrong_behavior_fixed_oracle_and_stale_evidence(self):
        run = self.start()
        self.cli("status", run, code=2)
        self.assertEqual(
            self.cli("check", run, code=1)["claims"]["sum"]["status"], "FAIL"
        )
        (self.home / "consumer.py").write_text("pass")
        self.cli("check", run, code=1)
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        result = self.cli("check", run)
        self.assertEqual(result["status"], "VERIFIED")
        log = Path(result["artifacts"]) / result["claims"]["sum"]["latest"]["log"]
        log.write_text("replaced")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["sum"]["status"], "BLOCKED"
        )
        self.cli("check", run)
        (self.repo / "new.py").write_text("pass")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["sum"]["status"], "STALE"
        )

    def test_ignored_paths_and_commits_leave_a_scoped_claim_fresh(self):
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/guide.md").write_text("Adding numbers")
        sum_check = dict(expect="correct addition", oracle="consumer.py")
        run = self.start(
            [
                dict(id="whole", **sum_check),
                dict(id="contents", ignore=[], **sum_check),
                dict(id="code", ignore=["docs/", "*.md"], **sum_check),
            ]
        )

        def statuses():
            claims = self.cli("status", run, code=None)["claims"]
            return {key: row["status"] for key, row in claims.items()}

        self.cli("check", run)
        self.git("add", ".")
        self.git("commit", "-qm", "checked work")
        self.assertEqual(
            statuses(), dict(whole="STALE", contents="PASS", code="PASS"),
            "Committing the same files changes only Git metadata",
        )
        (self.repo / "docs/guide.md").write_text("Adding numbers, revised")
        (self.repo / "NOTES.md").write_text("new note")
        self.assertEqual(statuses(), dict(whole="STALE", contents="STALE", code="PASS"))
        (self.repo / "helpers.py").write_text("pass")
        self.assertEqual(
            statuses(), dict(whole="STALE", contents="STALE", code="STALE"),
            "A new file outside the ignored paths counts",
        )
        rerun = self.cli("check", run, "--remaining")
        self.assertEqual(rerun["status"], "VERIFIED")
        self.assertEqual(rerun["claims"]["code"]["ignore"], ["docs/", "*.md"])
        bad = self.home / "bad.json"
        for ignore in ("docs/", ["/etc"], ["../outside"], [""]):
            bad.write_text(json.dumps([dict(id="x", ignore=ignore, **sum_check)]))
            result = subprocess.run(
                [str(CLI), "start", "--repo", self.repo, "--task", "t", "--contract", bad],
                cwd=self.repo, env=self.env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0, ignore)

    def test_remaining_reuses_only_current_intact_passes(self):
        claims = [
            dict(id=key, expect="command succeeds", argv=[sys.executable, "-c", "pass"])
            for key in ("first", "second")
        ]
        ready = self.home / "service-ready"
        claims[1]["argv"] = ["test", "-f", str(ready)]
        run = self.start(claims, extra=("--require-review",))
        partial = self.cli("check", run, "--claim", "first", code=2)
        failed = self.cli("check", run, "--remaining", code=1)
        self.assertEqual(failed["claims"]["second"]["status"], "FAIL")
        self.assertEqual(failed["claims"]["first"], partial["claims"]["first"])
        ready.touch()
        resumed = self.cli("check", run, "--remaining", code=2)
        self.assertEqual(resumed["claims"]["first"], partial["claims"]["first"])
        self.assertEqual(resumed["claims"]["second"]["status"], "PASS")
        self.assertEqual(self.cli("check", run, "--remaining", code=2)["claims"], resumed["claims"])

        first_log = resumed["claims"]["first"]["latest"]["log"]
        (Path(resumed["artifacts"]) / first_log).unlink()
        repaired = self.cli("check", run, "--remaining", code=2)
        self.assertEqual(repaired["claims"]["first"]["status"], "PASS")
        self.assertNotEqual(repaired["claims"]["first"]["latest"]["log"], first_log)
        self.assertEqual(repaired["claims"]["second"], resumed["claims"]["second"])

        (self.repo / "new.py").touch()
        refreshed = self.cli("check", run, "--remaining", code=2)
        for row in refreshed["claims"].values():
            self.assertEqual(row["status"], "PASS")
            self.assertEqual(row["latest"]["subject"], refreshed["subject"])

    def test_outcomes_bind_to_checked_subject_and_preserve_the_gate(self):
        run = self.start()
        args = (
            "outcome",
            run,
            "--note",
            "Keyboard activation failed",
            "--evidence",
            "issue-7",
        )
        self.assertEqual(self.cli("outcome", run)["outcomes"], [])
        self.cli(*args, code=2)
        failed = self.cli("check", run, code=1)
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        verified = self.cli("check", run)
        self.cli(*args, code=2)
        self.cli(*args, "--subject", "unknown", code=2)
        selected = (*args, "--subject", verified["subject"])
        stored = self.cli(*selected)["outcome"]
        self.assertEqual(stored["checks"], [verified["claims"]["sum"]["latest"]["log"]])
        self.assertEqual(self.cli(*selected)["outcome"], stored)
        self.assertEqual(self.cli("status", run), verified)
        self.cli(
            "outcome",
            run,
            "--subject",
            failed["subject"],
            "--note",
            "Original failure confirmed",
        )
        result = self.cli("outcome", run)
        self.assertEqual(len(result["outcomes"]), 2)
        self.assertEqual(
            set(result["subjects"]), {verified["subject"], failed["subject"]}
        )

    def test_feedback_survives_checkout_removal(self):
        run = self.start()
        failed = self.cli("check", run, code=1)
        self.repo.rename(self.home / "archived-checkout")
        result = subprocess.check_output(
            [str(CLI), "outcome", run, "--note", "Issue later reopened"],
            cwd=self.home,
            env=self.env,
        )
        self.assertEqual(json.loads(result)["outcome"]["subject"], failed["subject"])

    def test_frozen_oracle_assertions_survive_ambient_optimization(self):
        self.env["PYTHONOPTIMIZE"] = "1"
        run = self.start()
        self.assertEqual(self.cli("check", run, code=1)["status"], "FAILED")

    def test_external_file_symlink_invalidates_verified_subject(self):
        source = self.repo / "maths.py"
        dependency = self.home / "linked.py"
        source.unlink()
        dependency.write_text("def add(a,b): return a+b\n")
        source.symlink_to(dependency)
        run = self.start()
        self.cli("check", run)
        dependency.write_text("def add(a,b): return a-b\n")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["sum"]["status"], "STALE"
        )
        self.cli("check", run, code=1)

    def test_tracked_link_binds_only_the_linked_ignored_directory(self):
        (self.repo / ".gitignore").write_text("node_modules/\n")
        link = self.repo / "skill"
        link.symlink_to("node_modules/pkg/skill")
        self.git("add", ".gitignore", "skill")
        self.git("commit", "-qm", "link packaged skill")
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        run = self.start()
        self.cli("check", run)
        link.resolve().mkdir(parents=True)
        reference = link / "reference.md"
        reference.write_text("installed")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["sum"]["status"], "STALE"
        )
        self.cli("check", run)
        (link.resolve().parent / "other.md").write_text("unrelated")
        self.assertEqual(self.cli("status", run)["status"], "VERIFIED")
        reference.write_text("updated")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["sum"]["status"], "STALE"
        )
        (link / "nested").symlink_to(self.home)
        self.assertIn("Cannot verify entry", self.cli("status", run, code=2)["error"])

    def test_review_rejects_hidden_index_flags(self):
        run = self.start(extra=("--require-review",))
        self.git("update-index", "--assume-unchanged", "maths.py")
        self.assertIn("assume-unchanged", self.cli("review", run, code=2)["error"])

    def test_unrelated_dirty_file_does_not_create_a_scoped_review(self):
        run = self.start(extra=("--require-review", "--path", "maths.py"))
        (self.repo / "notes.md").write_text("user work")
        self.assertIn("Empty change", self.cli("review", run, code=2)["error"])
        self.assertEqual((self.repo / "notes.md").read_text(), "user work")

    def test_healthy_service_running_wrong_revision_fails_build_bound_oracle(self):
        class Healthy(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("X-Build", self.server.build)
                self.end_headers()
                self.wfile.write(b"ready")

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Healthy) as server:
            server.build = "old-build"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                oracle = self.home / "served.py"
                oracle.write_text(
                    "from urllib.request import urlopen\n"
                    f"with urlopen('http://127.0.0.1:{server.server_port}/',timeout=3) as r:\n"
                    "    assert r.read()==b'ready' and r.headers['X-Build']=='candidate'\n"
                )
                run = self.start(
                    [
                        dict(
                            id="served",
                            expect="candidate build responds ready",
                            oracle="served.py",
                        )
                    ]
                )
                self.cli("check", run, code=1)
                server.build = "candidate"
                self.assertEqual(self.cli("check", run)["status"], "VERIFIED")
            finally:
                server.shutdown()
                thread.join()

    def test_review_includes_index_even_when_worktree_matches_base(self):
        run = self.start(extra=("--require-review",))
        target = self.repo / "maths.py"
        original = target.read_bytes()
        target.write_text("def add(a,b): return 123\n")
        self.git("add", "maths.py")
        target.write_bytes(original)
        self.assertEqual(self.git("diff", "HEAD"), b"")
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "codex"
        fake.write_text(
            "#!/usr/bin/env python3\nimport sys,json,time,uuid\ns=sys.stdin.read()\ntime.sleep(1.2)\n"
            "assert '--cached' in s and 'Index to working tree:' in s and s.count('maths.py')>=2\n"
            "for event in [{'type':'thread.started','thread_id':str(uuid.uuid4())},"
            "{'type':'item.completed','item':{'type':'agent_message','text':'Staged wrong value.\\nVERDICT: FINDINGS'}},"
            "{'type':'turn.completed'}]: print(json.dumps(event))\n"
        )
        fake.chmod(0o755)
        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env["PATH"]
        report = self.cli(
            "review", run, "--single", "--timeout", "1", "--model", "gpt-fixture", code=1
        )
        self.assertEqual(report["review"], "FINDINGS")
        reviewer = report["review_receipt"]["reviewer"]
        self.assertEqual(
            (reviewer["harness"], reviewer["model"], reviewer["source"]),
            ("codex", "gpt-fixture", "flag"),
        )
        self.assertEqual(report["review_receipt"]["model_identity"], "unreported")

    def test_verified_findings_control_the_review_gate(self):
        run = self.start(extra=("--require-review",))
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "codex"
        fake.write_text("""#!/usr/bin/env python3
import json, os, sys, uuid
prompt = sys.stdin.read()
case = os.environ["FIXTURE_VERDICT"]

def finding(title, classification="Blocking"):
    return dict(title=title, classification=classification, location="maths.py:1",
                trigger=f"Trigger for {title}", fix=f"Fix for {title}")

if 'Choose zero to two review lenses' in prompt:
    result = {"lenses": ["completeness"]}
elif "# Correctness, Error Handling & Types" in prompt:
    assert "# Analysis Standards" in prompt and "correct addition" in prompt
    result = {"findings": [finding("False claim"), finding("Narrow claim")]}
elif "# Completeness & Scope" in prompt:
    result = {"findings": [finding("Extra case", "Suggestion"), finding("Redundant case", "Suggestion")]}
else:
    assert "# Finding Verification" in prompt and "steelman" in prompt
    supplied = json.loads(prompt.split("Return exactly one entry for each supplied id.\\n")[-1]
                         .split("\\n\\nTask:", 1)[0])
    ids = [row["id"] for row in supplied]
    outcomes = {"B1": "FALSE POSITIVE", "B2": case,
                "S1": "VALID", "S2": "FALSE POSITIVE"}
    assert ids in (["B1"], ["B2"], ["S1", "S2"]), ids
    result = {"findings": [
        dict(**{**row, "classification": "Suggestion" if case == "PARTIALLY VALID" else row["classification"]},
             verdict=outcomes[row["id"]], case_for="maths.py:1", case_against="maths.py:1",
             reasoning="Checked both paths in maths.py:1")
        for row in supplied
    ]}
for event in [
    {"type": "thread.started", "thread_id": str(uuid.uuid4())},
    {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(result)}},
    {"type": "turn.completed"},
]:
    print(json.dumps(event))
""")
        fake.chmod(0o755)
        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env["PATH"]
        self.cli("check", run, code=2)
        for verdict, expected, code, first_round in (
            ("UNRESOLVED", "BLOCKED", 2, True),
            ("VALID", "FINDINGS", 1, True),
            ("PARTIALLY VALID", "CLEAR", 0, False),
        ):
            with self.subTest(verdict=verdict):
                if not first_round:
                    (self.repo / "maths.py").write_text("def add(a,b): return b+a\n")
                    self.cli("check", run, code=2)
                self.env["FIXTURE_VERDICT"] = verdict
                result = self.cli("review", run, "--model", "gpt-fixture", code=code)
                self.assertEqual(result["review"], expected)
                self.assertEqual(self.cli("status", run, code=code)["review"], expected)
                receipt = result["review_receipt"]
                artifacts = Path(result["artifacts"])
                expected_turns = ["correctness", "verify-B1", "verify-B2"]
                expected_lenses = ["correctness"]
                if first_round:
                    expected_turns = [
                        "select", "correctness", "completeness",
                        "verify-B1", "verify-B2", "verify-suggestions",
                    ]
                    expected_lenses.append("completeness")
                self.assertEqual(receipt["lenses"], expected_lenses)
                turns = receipt["turns"]
                self.assertEqual([turn["name"] for turn in turns], expected_turns)
                sessions = {json.loads((artifacts / turn["receipt"]).read_text())["session_id"]
                            for turn in turns}
                self.assertEqual(len(sessions), len(turns))
                report = (artifacts / receipt["report"]).read_text()
                self.assertNotIn("False claim", report)
                self.assertNotIn("Redundant case", report)
                self.assertEqual("Extra case" in report, first_round)
                section = {"CLEAR": "Suggestions", "FINDINGS": "Blockers",
                           "BLOCKED": "Unresolved blockers"}[expected]
                self.assertIn("Narrow claim", report.split(f"## {section}", 1)[1].split("\n## ", 1)[0])

    def test_reviewer_without_a_shell_reads_the_diffs_and_states_the_reduction(self):
        run = self.start(extra=("--require-review",))
        (self.repo / "maths.py").write_text("def add(a,b): return 123\n")
        self.git("add", "maths.py")
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        (self.repo / "notes.txt").write_text("new")
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text(
            "#!/usr/bin/env python3\nimport sys,json\ns=sys.stdin.read()\nargs=sys.argv\n"
            "assert '+def add(a,b): return 123' in s and '+def add(a,b): return a+b' in s and 'notes.txt' in s\n"
            "assert 'Bash' not in ' '.join(args) and args[args.index('--model')+1]=='fable'\n"
            "print(json.dumps({'subtype':'success','session_id':args[args.index('--session-id')+1],"
            "'modelUsage':{'claude-fable-fixture':{}},"
            "'result':json.dumps({'lenses':[]} if 'Choose zero to two' in s else {'findings':[]})}))\n"
        )
        fake.chmod(0o755)
        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env["PATH"]
        self.env["FACTORY_HOST"] = "claude"
        self.cli("check", run, code=2)
        report = self.cli("review", run, "--reviewer", "claude")
        self.assertEqual((report["status"], report["review"]), ("VERIFIED", "CLEAR"))
        self.assertIn("shares a vendor with the hosting session", report["review_reductions"][0])
        receipt = report["review_receipt"]
        self.assertEqual(receipt["reviewer"]["selector"], "frontier")
        self.assertEqual(receipt["model_reported"], "claude-fable-fixture")
        self.assertEqual(receipt["model_identity"], "matched")
        self.assertEqual(self.cli("status", run)["review_reductions"], report["review_reductions"])

    def test_review_that_cannot_find_a_reviewer_replaces_an_earlier_clear(self):
        run = self.start(extra=("--require-review",))
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "codex"
        fake.write_text(
            "#!/usr/bin/env python3\nimport json,uuid\n"
            "for event in [{'type':'thread.started','thread_id':str(uuid.uuid4())},"
            "{'type':'item.completed','item':{'type':'agent_message','text':'Fine.\\nVERDICT: CLEAR'}},"
            "{'type':'turn.completed'}]: print(json.dumps(event))\n"
        )
        fake.chmod(0o755)
        path = self.env["PATH"]
        self.env["PATH"] = str(bin_dir) + os.pathsep + path
        self.cli("check", run, code=2)
        self.assertEqual(
            self.cli("review", run, "--single", "--reviewer", "codex:default")["review"], "CLEAR"
        )
        fake.unlink()
        git_only = self.home / "git-only"
        git_only.mkdir()
        (git_only / "git").symlink_to(shutil.which("git"))
        (git_only / "python3").symlink_to(sys.executable)
        self.env["PATH"] = str(git_only)
        blocked = self.cli("review", run, code=2)
        self.assertEqual((blocked["status"], blocked["review"]), ("INCOMPLETE", "BLOCKED"))
        self.assertIn("No installed", blocked["review_receipt"]["reason"])

    def test_review_receipt_from_the_previous_release_still_gates(self):
        run = self.start(extra=("--require-review",))
        (self.repo / "maths.py").write_text("def add(a,b): return a+b\n")
        self.cli("check", run, code=2)
        folder = Path(self.cli("status", run, code=2)["artifacts"])
        report = folder / "review-old.md"
        report.write_text("Correct.\nVERDICT: CLEAR")
        data = json.loads((folder / "state.json").read_text())
        data["reviews"].append(
            dict(
                subject=self.cli("status", run, code=2)["subject"],
                base=data["base"],
                paths=[],
                status="CLEAR",
                report=report.name,
                sha256=hashlib.sha256(report.read_bytes()).hexdigest(),
                session_id="old",
            )
        )
        (folder / "state.json").write_text(json.dumps(data))
        legacy = self.cli("status", run)
        self.assertEqual(
            (legacy["status"], legacy["review"], legacy["review_reductions"]),
            ("VERIFIED", "CLEAR", []),
        )

    def test_failure_modes(self):
        run = self.start(
            [
                dict(
                    id="missing",
                    expect="required tool",
                    argv=[str(self.home / "absent")],
                ),
                dict(
                    id="timeout",
                    expect="bounded",
                    argv=[sys.executable, "-c", "import time;time.sleep(4)"],
                ),
                dict(
                    id="mutation",
                    expect="read only",
                    argv=[sys.executable, "-c", "open('leak','w').close()"],
                ),
            ]
        )
        for key in ("missing", "timeout", "mutation"):
            result = self.cli("check", run, "--claim", key, "--timeout", "1", code=2)
            self.assertEqual(result["claims"][key]["latest"]["status"], "BLOCKED")

    def test_required_review_stays_pending(self):
        run = self.start(
            [dict(id="test", expect="fixture executes", argv=[sys.executable, "-V"])],
            extra=("--require-review",),
        )
        self.assertEqual(self.cli("check", run, code=2)["review"], "PENDING")
        self.assertIn("Empty change", self.cli("review", run, code=2)["error"])

    def test_plain_folder_and_discovery_scope(self):
        plain = self.home / "plain"
        plain.mkdir()
        (plain / "AGENTS.md").write_text("Root guide.")
        (plain / "CLAUDE.md").symlink_to("AGENTS.md")
        pkg = plain / "component"
        pkg.mkdir()
        (pkg / "AGENTS.md").write_text("Component guide.")
        (pkg / "package.json").write_text(
            json.dumps(dict(scripts=dict(check="node check.js")))
        )
        (plain / "pnpm-lock.yaml").write_text("")
        (pkg / "software-factory.toml").write_text('[checks]\nsmoke=["python3","-V"]\n')
        report = self.cli("inspect", "--repo", plain, "--path", "component/file.js")
        self.assertEqual(report["instructions"], ["AGENTS.md", "component/AGENTS.md"])
        self.assertEqual(report["commands"][0]["argv"], ["pnpm", "run", "check"])
        self.assertEqual(report["commands"][1]["cwd"], "component")
        self.assertIn(
            "outside",
            self.cli("inspect", "--repo", plain, "--path", "../oops", code=2)["error"],
        )
        self.repo = plain
        run = self.start(
            [
                dict(
                    id="check",
                    expect="interpreter executes",
                    argv=[sys.executable, "-V"],
                )
            ]
        )
        self.cli("check", run)

    def test_submodule_working_files_without_git_metadata_invalidate_receipts(self):
        # A gitlink with a populated directory and no inner .git metadata can
        # occur when someone restores just the files of a deinitialized module.
        self.git(
            "update-index",
            "--add",
            "--cacheinfo",
            "160000",
            self.git("rev-parse", "HEAD").decode().strip(),
            "engine",
        )
        self.git("commit", "-qm", "record submodule")
        engine = self.repo / "engine"
        engine.mkdir()
        run = self.start(
            [
                dict(
                    id="healthy",
                    expect="engine returns ready",
                    argv=[
                        sys.executable,
                        "-c",
                        "from engine import value; assert value.state=='ready'",
                    ],
                )
            ]
        )
        (engine / "value.py").write_text("state = 'ready'")
        self.cli("check", run)
        (engine / "value.py").write_text("state = 'broken'")
        self.assertEqual(
            self.cli("status", run, code=2)["claims"]["healthy"]["status"], "STALE"
        )
        self.cli("check", run, code=1)

    def test_project_local_skill_install_verifies_release_contents(self):
        prefix = self.home / "local"
        skills = self.repo / ".agents/skills"
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "install.py"),
                "--prefix",
                str(prefix),
                "--skill-dir",
                str(skills),
            ],
            check=True,
            capture_output=True,
        )
        executable = skills / "software-factory/scripts/factory"
        contract = self.home / "contract.json"
        contract.write_text(
            json.dumps(
                [
                    dict(
                        id="python",
                        expect="python available",
                        argv=[sys.executable, "-V"],
                    )
                ]
            )
        )

        def installed(*args, code=0):
            result = subprocess.run(
                [executable, *args],
                cwd=self.repo,
                env=self.env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
            return json.loads(result.stdout or result.stderr)

        run = installed(
            "start", "--task", "verify local installation", "--contract", str(contract)
        )["run"]
        self.assertEqual(installed("check", run)["status"], "VERIFIED")
        # Losing owner execute changes the usable CLI even while Git-style
        # "any executable bit" stays true. Directory access also affects use.
        for target, bit in [(executable, 0o100), (executable.parent, 0o040)]:
            with self.subTest(target=target):
                original = target.stat().st_mode
                target.chmod(original ^ bit)
                try:
                    status = self.cli("status", run, code=2)
                    self.assertEqual(status["claims"]["python"]["status"], "STALE")
                finally:
                    target.chmod(original)
                self.assertEqual(installed("status", run)["status"], "VERIFIED")
        (skills / "software-factory/SKILL.md").write_text("changed after verification")
        self.assertIn("release", installed("status", run, code=2)["error"].lower())
        foreign = self.home / "unmanaged"
        foreign.mkdir()
        link = skills / "software-factory"
        link.unlink()
        link.symlink_to(foreign, target_is_directory=True)
        self.assertEqual(self.cli("status", run, code=2)["status"], "BLOCKED")

    def test_evidence_binds_to_release_behind_discoverable_skill(self):
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "install.py"),
                "--prefix",
                str(self.home / "prefix"),
            ],
            env={**self.env, "HOME": str(self.repo)},
            check=True,
            capture_output=True,
        )
        run = self.start(
            [dict(id="python", expect="Python runs", argv=[sys.executable, "-V"])]
        )
        self.assertEqual(self.cli("check", run)["status"], "VERIFIED")
        guidance = self.repo / ".agents/skills/software-factory/references/local.md"
        guidance.write_text("modified after verification")
        self.assertEqual(self.cli("status", run, code=2)["status"], "BLOCKED")

    def test_release_upgrade_and_rollback(self):
        clone = self.home / "factory-source"
        shutil.copytree(ROOT / "skills", clone / "skills")
        shutil.copy(ROOT / "install.py", clone / "install.py")
        real_prefix = self.home / "real-prefix"
        real_prefix.mkdir()
        prefix = self.home / "prefix"
        prefix.symlink_to(real_prefix, target_is_directory=True)
        cmd = [
            sys.executable,
            str(clone / "install.py"),
            "--prefix",
            str(prefix),
            "--skill-dir",
            str(self.home / "skills"),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        current = prefix / "lib/software-factory/current"
        first = current.resolve()
        (clone / "skills/software-factory/SKILL.md").write_text("updated fixture")
        subprocess.run(cmd, check=True, capture_output=True)
        self.assertNotEqual(first, current.resolve())
        subprocess.run(cmd + ["--rollback"], check=True, capture_output=True)
        self.assertEqual(first, current.resolve())
        self.assertIn(
            "0.1.0",
            subprocess.check_output([prefix / "bin/factory", "--version"], text=True),
        )

    def test_migrate_default_skill_and_rollback_to_legacy_link(self):
        clone = self.home / "factory-source"
        shutil.copytree(ROOT / "skills", clone / "skills")
        shutil.copy(ROOT / "install.py", clone / "install.py")
        template = clone / "skills/software-factory/SKILL.md"
        entry = template.read_bytes()
        skill = self.home / ".agents/skills/software-factory"
        cli = self.home / ".local/bin/factory"
        cmd = [
            sys.executable, str(clone / "install.py"), "--prefix", str(cli.parent.parent)
        ]

        def install(*args, check=True, home=self.home):
            return subprocess.run(
                cmd + list(args),
                env={**self.env, "HOME": str(home)},
                check=check,
                capture_output=True,
            )

        install()
        current = cli.parent.parent / "lib/software-factory/current"
        shutil.rmtree(skill)
        skill.symlink_to(current)
        original = cli.resolve()
        template.write_bytes(entry + b"\nNew instructions.\n")
        install("--dry-run")
        self.assertTrue(skill.is_symlink())
        self.assertEqual(cli.resolve(), original)
        install()
        self.assertTrue(skill.is_dir())
        self.assertFalse(skill.is_symlink())
        self.assertFalse((skill / "SKILL.md").is_symlink())
        self.assertEqual((skill / "SKILL.md").read_bytes(), template.read_bytes())
        self.assertNotEqual(cli.resolve(), original)
        self.assertEqual((skill / "scripts/factory").resolve(), cli.resolve())
        self.assertEqual(
            (skill / "release/SKILL.md").resolve(), cli.resolve().parents[1] / "SKILL.md"
        )
        install("--rollback")
        self.assertTrue(skill.is_symlink())
        self.assertEqual(cli.resolve(), original)

        install()
        template.write_bytes(entry + b"\nNext release.\n")
        install()
        self.assertFalse((skill / "SKILL.md").is_symlink())
        self.assertEqual((skill / "SKILL.md").read_bytes(), template.read_bytes())
        install("--rollback")
        self.assertEqual((skill / "SKILL.md").read_bytes(), entry + b"\nNew instructions.\n")
        installed = skill / "SKILL.md"
        installed.write_text("user edits")
        self.assertNotEqual(install(check=False).returncode, 0)
        self.assertEqual(installed.read_text(), "user edits")
        installed.write_bytes(entry + b"\nNew instructions.\n")
        extra = skill / "user-notes"
        extra.write_text("keep")
        self.assertNotEqual(install("--remove", check=False).returncode, 0)
        self.assertEqual(extra.read_text(), "keep")
        extra.unlink()
        install("--remove", home=self.home / "different-home")
        self.assertFalse(skill.exists())
        self.assertFalse(cli.is_symlink())

    def test_default_install_gives_claude_code_the_skill(self):
        home = self.home / "person"
        claude = home / ".claude/skills/software-factory"
        manifest = home / ".local/lib/software-factory/installation.json"

        def install(*args, env=None):
            result = subprocess.run(
                [sys.executable, str(ROOT / "install.py"), *args],
                env={**self.env, "HOME": str(home), **(env or {})},
                check=True,
                capture_output=True,
                text=True,
            )
            return json.loads(result.stdout)

        home.mkdir()
        install()
        self.assertFalse(claude.parent.exists(), "No Claude Code configuration, so no directory is created")
        recorded = json.loads(manifest.read_text())["skill_dirs"]
        (home / ".claude").mkdir()
        install()  # factory update calls the same installer with the recorded directories
        self.assertIn("name: software-factory", (claude / "SKILL.md").read_text())
        self.assertEqual(
            (claude / "scripts/factory").resolve(), (home / ".local/bin/factory").resolve()
        )
        self.assertEqual(
            json.loads(manifest.read_text())["skill_dirs"], recorded + [str(claude.parent)]
        )
        install("--remove")
        self.assertFalse(os.path.lexists(claude))
        self.assertFalse((home / ".agents/skills/software-factory").exists())

        claude.mkdir(parents=True)
        (claude / "SKILL.md").write_text("someone else's skill")
        report = install()
        self.assertIn(str(claude), report["skipped"])
        self.assertEqual((claude / "SKILL.md").read_text(), "someone else's skill")
        install("--remove")

        elsewhere = self.home / "claude-config"
        (elsewhere).mkdir()
        install(env={"CLAUDE_CONFIG_DIR": str(elsewhere)})
        self.assertTrue((elsewhere / "skills/software-factory/SKILL.md").is_file())
        install("--remove")

        custom = self.home / "only-here"
        install("--skill-dir", str(custom))
        self.assertTrue((custom / "software-factory/SKILL.md").is_file())
        self.assertEqual((claude / "SKILL.md").read_text(), "someone else's skill")

    def test_doctor_explains_missing_providers_without_blocking_local_profile(self):
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "git").symlink_to(shutil.which("git"))

        def doctor(profile, code):
            result = subprocess.run(
                [sys.executable, str(CLI), "doctor", "--profile", profile],
                env={**self.env, "PATH": str(bin_dir)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, code, result.stderr)
            return json.loads(result.stdout)

        paired = doctor("paired", 2)
        self.assertEqual(paired["status"], "BLOCKED")
        for tool in ("codex", "claude"):
            self.assertIsNone(paired["checks"][tool]["path"])
        steps = " ".join(paired["next_steps"])
        for command in ("codex login", "claude auth login", "factory doctor --profile local"):
            self.assertIn(command, steps)
        broken_host = subprocess.run(
            [sys.executable, str(CLI), "doctor"],
            env={**self.env, "PATH": str(bin_dir), "FACTORY_HOST": "gemini"},
            capture_output=True,
            text=True,
        )
        self.assertEqual(broken_host.returncode, 0, broken_host.stderr)
        self.assertIn("FACTORY_HOST", json.loads(broken_host.stdout)["roles_error"])
        local = doctor("local", 0)
        self.assertEqual(local["status"], "AVAILABLE")
        self.assertEqual(
            {row["status"] for row in local["roles"].values()}, {"UNFILLED"}
        )
        self.assertIsNone(local["host"]["harness"])

    def test_install_and_foreign_file_preservation(self):
        prefix = self.home / "user"
        skills = self.home / "agent/skills"
        cmd = [
            sys.executable,
            str(ROOT / "install.py"),
            "--prefix",
            str(prefix),
            "--skill-dir",
            str(skills),
        ]
        subprocess.run(cmd + ["--dry-run"], check=True, capture_output=True)
        self.assertFalse(prefix.exists())
        for attempt in range(2):
            subprocess.run(cmd, check=True, capture_output=True)
        version = subprocess.check_output(
            [prefix / "bin/factory", "--version"], text=True
        )
        self.assertIn("0.1.0", version)
        self.assertTrue((skills / "software-factory/SKILL.md").is_file())
        (prefix / "bin/factory").unlink()
        (prefix / "bin/factory").write_text("user-owned")
        self.assertNotEqual(
            subprocess.run(cmd + ["--remove"], capture_output=True).returncode, 0
        )
        self.assertEqual((prefix / "bin/factory").read_text(), "user-owned")
        (prefix / "bin/factory").unlink()
        subprocess.run(cmd + ["--remove"], check=True, capture_output=True)
        self.assertFalse((skills / "software-factory").is_symlink())
