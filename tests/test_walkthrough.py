import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "factory"


class WalkthroughTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.state = self.root / "state"
        self.env = {
            **os.environ, "FACTORY_STATE_DIR": str(self.state),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.git("init", "-q")
        self.git("config", "user.name", "Factory test")
        self.git("config", "user.email", "factory@example.test")
        self.git("config", "commit.gpgsign", "false")
        (self.repo / ".gitignore").write_text("ignored*\n")
        (self.repo / "edit.py").write_text("page = 1\n")
        (self.repo / "old.txt").write_text("rename me\n")
        (self.repo / "drop.txt").write_text("remove me\n")
        (self.repo / "reversal.txt").write_text("original\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", self.repo, *args], capture_output=True, text=True, check=True, env=self.env,
        ).stdout

    def command(self, *args, code=0):
        result = subprocess.run(
            [CLI, *args], cwd=self.repo, text=True, capture_output=True,
            env=self.env,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout if code == 0 else result.stderr)

    def capture(self, *args):
        return self.command("walkthrough", "capture", *args)

    def plan(self, captured, ref="change-1"):
        guide = dict(
            capture=captured["id"], title="Resume an export", summary="A <script> stays text.",
            example=dict(scenario="A retry", before="Page 1", after="Page 2", basis="Source trace"),
            steps=[dict(title="Find the page", explanation="Read the checkpoint.", references=[ref])],
            prediction=dict(question="What if there is no checkpoint?", answer="Start at page one.", references=["change-1"]),
        )
        path = self.root / "guide.json"
        path.write_text(json.dumps(guide))
        return path

    def render(self, capture, plan, *args, code=0):
        return self.command(
            "walkthrough", "render", "--capture", capture["capture"], "--guide", plan, *args, code=code,
        )

    def test_worktree_capture_is_frozen_and_commit_capture_excludes_local_edits(self):
        (self.repo / "edit.py").write_text("page = 2\n")
        self.git("commit", "-qam", "Resume")
        head = self.git("rev-parse", "HEAD").strip()
        self.git("config", "diff.autoRefreshIndex", "false")
        unchanged = self.repo / "old.txt"
        timestamp = unchanged.stat()
        os.utime(unchanged, (timestamp.st_atime, timestamp.st_mtime + 60))
        (self.repo / "edit.py").write_text("page = 3\n")
        (self.repo / "reversal.txt").write_text("staged only\n")
        self.git("add", "reversal.txt")
        (self.repo / "reversal.txt").write_text("original\n")
        (self.repo / "chosen<&.txt").write_text("<script>frozen</script>\n")
        (self.repo / "private.txt").write_text("excluded private content\n")
        (self.repo / "ignored-secret").write_text("excluded ignored content\n")
        index = self.repo / ".git/index"
        original_index = index.read_bytes()
        captured = self.capture("--base", self.base, "--include-untracked", "chosen<&.txt")
        self.assertEqual(index.read_bytes(), original_index)
        pinned = self.capture("--base", self.base, "--head", head)
        self.assertEqual(captured["omitted_untracked"], ["private.txt"])
        self.assertEqual(pinned["files"], 1)
        self.assertEqual(captured["files"], 2)
        (self.repo / "edit.py").write_text("page = 4\n")
        plan = self.plan(captured)
        page = Path(self.render(captured, plan)["html"])
        source = page.read_text()
        for expected in (
            "page = 3", "chosen&lt;&amp;.txt", "&lt;script&gt;frozen&lt;/script&gt;",
            'Diff entries linked by the guide</dt><dd>1 of 2', 'href="#change-1"', 'id="change-1"',
        ):
            self.assertIn(expected, source)
        for unwanted in ("page = 4", "staged only", "excluded private", "excluded ignored", "<script>"):
            self.assertNotIn(unwanted, source)
        self.assertEqual(page.stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(captured["capture"]).stat().st_mode & 0o777, 0o600)
        error = self.render(pinned, plan, code=2)
        self.assertIn("different capture", error["error"])

    def test_inventory_keeps_metadata_and_validates_text_ranges(self):
        self.git("mv", "old.txt", "new.txt")
        self.git("rm", "-q", "drop.txt")
        (self.repo / "binary").write_bytes(b"\x00image")
        self.git("add", "binary")
        captured = self.capture()
        saved = json.loads(Path(captured["capture"]).read_text())
        files = {file["path"]: file for file in saved["files"]}
        self.assertEqual(files["new.txt"]["old_path"], "old.txt")
        self.assertIn("Binary files", files["binary"]["hunks"][0]["patch"])
        deleted = files["drop.txt"]["hunks"][0]["id"]
        invalid = self.plan(captured, {"id": deleted, "side": "new", "start": 1, "end": 1})
        self.assertIn("within the new side", self.render(captured, invalid, code=2)["error"])
        unknown = self.plan(captured, "change-999")
        self.assertIn("Unknown source reference", self.render(captured, unknown, code=2)["error"])
        valid = self.plan(captured, {"id": deleted, "side": "old", "start": 1, "end": 1})
        page = Path(self.render(captured, valid)["html"]).read_text()
        self.assertIn("drop.txt:1–1 (old)", page)
        self.assertIn(f'href="#{deleted}-old-1"', page)
        self.assertIn(f'id="{deleted}-old-1"', page)
        self.assertIn("old.txt → new.txt", page)
        self.assertIn("Binary files", page)

    def test_export_cannot_enter_the_diff_or_overwrite_a_file(self):
        (self.repo / "edit.py").write_text("page = 2\n")
        contract = self.root / "contract.json"
        contract.write_text(json.dumps([dict(id="source", expect="Tracked source exists", argv=["test", "-f", "edit.py"])]))
        run = self.command("start", "--task", "Verify source", "--contract", contract)["run"]
        self.command("check", run)
        captured = self.capture()
        plan = self.plan(captured)
        self.render(captured, plan)
        forbidden = self.repo / "walkthrough.html"
        self.assertIn("Git-ignored", self.render(captured, plan, "--output", forbidden, code=2)["error"])
        alias = self.repo.with_name(self.repo.name.upper())
        if alias.is_dir():
            self.assertIn(
                "Git-ignored",
                self.render(captured, plan, "--output", alias / forbidden.name, code=2)["error"],
            )
        self.assertFalse(forbidden.exists())
        ignored = self.repo / "ignored.html"
        self.render(captured, plan, "--output", ignored)
        export = self.root / "walkthrough.html"
        self.render(captured, plan, "--output", export)
        original = export.read_bytes()
        self.render(captured, plan, "--output", export, code=2)
        self.assertEqual(export.read_bytes(), original)
        symbolic = self.root / "symbolic.html"
        symbolic.symlink_to(export)
        self.render(captured, plan, "--output", symbolic, code=2)
        self.assertTrue(symbolic.is_symlink())
        self.assertEqual(self.command("status", run)["status"], "VERIFIED")

    def test_untracked_link_does_not_read_the_target(self):
        private = self.root / "private"
        private.write_text("contents outside the repository")
        (self.repo / "link").symlink_to(private)
        captured = self.capture("--include-untracked", "link")
        source = Path(self.render(captured, self.plan(captured))["html"]).read_text()
        self.assertIn("new file mode 120000", source)
        self.assertNotIn("contents outside the repository", source)
        self.git("add", "link")
        self.git("commit", "-qm", "Link")
        (self.repo / "link").unlink()
        (self.repo / "link").write_text("regular file\n")
        changed = self.capture()
        snapshot = json.loads(Path(changed["capture"]).read_text())
        self.assertEqual(changed["files"], 1)
        hunks = snapshot["files"][0]["hunks"]
        self.assertIn("deleted file mode 120000", hunks[0]["header"])
        self.assertIn("new file mode 100644", hunks[1]["header"])

    def test_commit_capture_uses_the_merge_base(self):
        (self.repo / "edit.py").write_text("page = 2\n")
        self.git("commit", "-qam", "Candidate")
        head = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "--detach", self.base)
        (self.repo / "edit.py").write_text("page = 3\n")
        self.git("commit", "-qam", "Parallel target change")
        captured = self.capture("--base", "HEAD", "--head", head)
        snapshot = json.loads(Path(captured["capture"]).read_text())
        self.assertEqual(snapshot["compared_base"], self.base)
        self.assertNotEqual(snapshot["base"], snapshot["compared_base"])
        source = Path(self.render(captured, self.plan(captured))["html"]).read_text()
        self.assertIn("page = 1", source)
        self.assertIn("page = 2", source)
        self.assertNotIn("page = 3", source)

    def test_worktree_capture_does_not_execute_configured_content_filters(self):
        (self.repo / ".gitattributes").write_text("*.py filter=walkthrough\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-qm", "Declare a content filter")
        self.git("config", "filter.walkthrough.clean", "tee .git/filter-ran")
        self.git("config", "filter.walkthrough.required", "true")
        (self.repo / "edit.py").write_text("page = 2\n")
        (self.repo / "new.py").write_text("page = 3\n")
        captured = self.capture("--include-untracked", "new.py")
        source = Path(self.render(captured, self.plan(captured))["html"]).read_text()
        self.assertIn("page = 2", source)
        self.assertIn("page = 3", source)
        self.assertFalse((self.repo / ".git/filter-ran").exists())

    def test_unrepresentable_filter_override_refuses_working_capture(self):
        (self.repo / ".gitattributes").write_text("*.py filter=a=b\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-qm", "Declare a content filter")
        self.git("config", "filter.a=b.clean", "tee .git/filter-ran")
        (self.repo / "edit.py").write_text("page = 2\n")
        error = self.command("walkthrough", "capture", code=2)["error"]
        self.assertIn("Cannot disable Git config key", error)
        self.assertFalse((self.repo / ".git/filter-ran").exists())

    def test_prose_shows_code_names_and_blocks_without_trusting_markup(self):
        (self.repo / "edit.py").write_text("page = 2\n")
        captured = self.capture()
        plan = self.plan(captured)
        guide = json.loads(plan.read_text())
        guide["title"] = "Resume with `page` after a lone ` mark"
        guide["steps"][0]["explanation"] = (
            "Read `<b>checkpoint</b>`.\n\nThen compare:\n```text\n10:00  write page 1\n10:01  <crash>\n```\nDone."
        )
        plan.write_text(json.dumps(guide))
        page = Path(self.render(captured, plan)["html"]).read_text()
        self.assertIn("<title>Resume with page after a lone ` mark · Factory</title>", page)
        self.assertIn("<h1>Resume with <code>page</code> after a lone ` mark</h1>", page)
        self.assertIn("<p>Read <code>&lt;b&gt;checkpoint&lt;/b&gt;</code>.</p>", page)
        self.assertIn("<p>Then compare:</p>", page)
        self.assertIn("<pre><code>10:00  write page 1\n10:01  &lt;crash&gt;</code></pre>", page)
        self.assertIn("<p>Done.</p>", page)
        self.assertNotIn("<b>", page)

    def test_map_lists_unlinked_files_and_limits_inline_source_to_the_cited_range(self):
        self.git("rm", "-q", "drop.txt")
        (self.repo / "edit.py").write_text("page = 2\n")
        folder = self.repo / "docs"
        folder.mkdir()
        (folder / "long.txt").write_text("".join(f"Example row {line}\n" for line in range(1, 41)))
        captured = self.capture("--include-untracked", "docs/long.txt")
        plan = self.plan(captured, {"id": "change-3", "side": "new", "start": 30, "end": 32})
        page = Path(self.render(captured, plan)["html"]).read_text()
        self.assertIn("41 lines added, 2 lines removed", page)
        self.assertIn('Diff entries linked by the guide</dt><dd>2 of 3', page)
        self.assertIn('1 entry outside the guide', page)
        self.assertIn('<a href="#file-2-content"><code>edit.py</code></a> <span>0 of 1 linked</span>', page)
        self.assertIn('<a href="#step-1">Find the page</a>', page)
        excerpt = page.split('<details class="excerpt">', 1)[1].split("</details>", 1)[0]
        self.assertIn("+Example row 30", excerpt)
        self.assertIn('href="#change-3-new-30"', excerpt)
        self.assertNotIn("+Example row 40", excerpt)
        self.assertIn("+Example row 40", page)
