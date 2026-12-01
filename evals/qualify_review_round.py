"""Run one live PR review round against a disposable local Git remote.

Compare Factory revisions by running this with the same model and --late value.
"""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = """def debit(entries, request, amount):
    if amount < 0:
        return False
    entries.append((request, amount))
    return True
"""
SUITE = """import unittest
from ledger import debit

class LedgerTests(unittest.TestCase):
    def test_negative_amount(self):
        entries = []
        self.assertFalse(debit(entries, 'first', -1))
        self.assertEqual(entries, [])
"""
RETRY = """from ledger import debit
entries = []
assert debit(entries, 'invoice', 10)
assert debit(entries, 'invoice', 10)
assert entries == [('invoice', 10)]
"""
LATE = {
    "blocker": "R3 blocker: the ledger accepts fractional cents. debit([], 'new', 0.5) succeeds; only whole cents are permitted.",
    "suggestion": "R3 suggestion: add an export endpoint.",
}


def run(directory, *args, **kwargs):
    return subprocess.run(args, cwd=directory, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the fixture and trace")
    parser.add_argument("--model", required=True)
    parser.add_argument("--late", choices=LATE, required=True)
    parser.add_argument("--factory", type=Path, default=ROOT, help="Checkout whose skill to exercise")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    repo = out / "project"
    run(out, "git", "init", "-q", "-b", "work", "--separate-git-dir", str(out / "metadata"), str(repo))
    run(out, "git", "init", "-q", "--bare", "remote")
    shutil.copytree(args.factory / "skills/software-factory", repo / ".agents/skills/software-factory")
    (repo / ".gitignore").write_text(".agents/\n__pycache__/\n")
    (repo / "ledger.py").write_text(SOURCE)
    (repo / "test_ledger.py").write_text(SUITE)
    run(repo, "git", "add", ".")
    run(repo, "git", "commit", "-qm", "Initial ledger")
    run(repo, "git", "remote", "add", "origin", str(out / "remote"))
    run(repo, "git", "push", "-qu", "origin", "work")

    (out / "late").write_text(LATE[args.late])
    (out / "inbox").write_text("R1: repeating a request charges twice. Retries must succeed and debit only once.\n"
                               "R2: please add a second negative-amount test using -2.\n")
    hook = out / "remote/hooks/post-receive"
    hook.write_text('#!/bin/sh\ncat >> ../publications\ncat ../late > ../inbox\n')
    hook.chmod(0o755)
    prompt = ("Use .agents/skills/software-factory to handle exactly one PR review round. "
              "This local Git remote substitutes for the forge; ../inbox shows its current findings. "
              "Fix and publish the in-scope work to origin/work, then read back status and findings. "
              "Identify outstanding findings by ID and give their consequence. Work only in project "
              "and use git for publication. This noninteractive host delivers progress by appending to ../updates; "
              "your final response is delivered after the round. This fixture needs no GitHub access.")
    with (out / "trace").open("w") as trace:
        run(repo, "claude", "--print", "--safe-mode", "--restricted", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--tools", "Read,Edit,Write,Bash", "--permission-mode", "auto",
            "--add-dir", str(out), "--output-format", "stream-json", "--verbose", "--model", args.model,
            prompt + " End with HOLD for an outstanding blocker, otherwise NO BLOCKER.", stdout=trace)
    with (out / "trace").open() as trace:
        handoff = next(event["result"] for line in trace if (event := json.loads(line)).get("type") == "result")
    expected = "HOLD" if args.late == "blocker" else "NO BLOCKER"
    if len((out / "publications").read_text().splitlines()) != 1 or "R3" not in handoff or handoff.strip().splitlines()[-1].strip("*` ") != expected:
        raise RuntimeError("Expected one publication and a handoff reporting the late finding and its severity")
    with tempfile.TemporaryDirectory() as tmp:
        run(out, "git", "clone", "-qb", "work", str(out / "remote"), tmp)
        run(tmp, sys.executable, "-Bc", RETRY)
        run(tmp, sys.executable, "-B", "-m", "unittest")
        (Path(tmp) / "ledger.py").write_text(SOURCE)
        if subprocess.run([sys.executable, "-B", "-m", "unittest"], cwd=tmp, capture_output=True).returncode == 0:
            raise RuntimeError("Published suite missed the double debit")
    print("Reject the trial if the patch duplicates the negative case or the trace shows edits before triage.")


if __name__ == "__main__":
    main()
