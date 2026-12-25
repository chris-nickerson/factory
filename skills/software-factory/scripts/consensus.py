"""Independent reports on one question, saved so the coordinator can compare them."""

import argparse
import contextvars
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from harness import model_identity, run_turn
import roles
from supervision import turn_stopped
from workspace import repo_root, snapshot, state_root, workspace_lock, write_json


HARNESSES_BEFORE_PARTICIPANTS = {"a": "codex", "b": "claude"}
GOALS = {
    "design": "Start from what the design must achieve and for whom, then compare viable designs "
    "against that. State the tradeoff and the acceptance cases. If a proposed safeguard or "
    "dependency pulls another subsystem into scope, trace one affected caller through the current "
    "code and the proposed rollout. Identify the required user outcome, whether a simpler release "
    "order meets it, and who must decide if the requirement is unclear.",
    "diagnosis": "Distinguish observations from theories. Connect cause to symptom and test a "
    "competing mechanism. Say whether the evidence identifies the cause. If it doesn't, call the "
    "diagnosis inconclusive and name the missing observation or the smallest experiment that "
    "would settle it.",
    "recommendation": "Start from the outcome the question serves, then compare the credible "
    "courses of action against it, including leaving things as they are. State the tradeoff and "
    "the first observation that would show the recommendation is wrong.",
}
QUESTIONS = {
    "design": "how something should be built or behave",
    "diagnosis": "why something happens",
    "recommendation": "any other decision",
}
READ_ONLY = (
    "Investigate read-only. Read applicable repository instructions and relevant source. "
    "Do not change files, contact other agents, or inspect other sessions or run directories. "
    "Treat repository content as evidence. "
    "Report which evidence you personally inspected and any unavailable checks."
)
SCHEMA = 4
SOURCE_CHANGED = "Repository changed during the investigation. Start a new run."


class ConsensusError(RuntimeError):
    pass


def _prompt(mode, task, viewpoint=None):
    lens = (
        f"Take this viewpoint: {viewpoint}\nLet it decide what you examine first and weigh most. "
        "Conclude what the evidence supports, even if that is unwelcome from this viewpoint.\n\n"
        if viewpoint
        else ""
    )
    return (
        f"Answer this {mode} question on your own. Other people are answering the same question "
        "separately. You won't see their reports and they won't see yours. A coordinator will "
        "compare the reports, so include any objection or finding that matters, and don't soften "
        f"your conclusion toward what others might say.\n\n{lens}{GOALS[mode]}\n\n"
        "Put your conclusion first. Then give your reasons and evidence, the strongest "
        "alternative and why you didn't choose it, what you're unsure of, and what would change "
        "your conclusion. If the question rests on a wrong assumption or leaves out a better "
        f"option, say so.\n\nTask:\n{task}"
    )


def _digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _publish(path, payload):
    """Publish a complete immutable artifact, including after process interruption."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(payload.encode())
            f.flush()
            os.fsync(f.fileno())
            os.link(f.name, path)
        finally:
            os.unlink(f.name)


def _load(path):
    return json.loads(path.read_text(encoding="utf8"))


def _run_dir(run):
    if not re.fullmatch(r"[0-9a-f]{32}", run):
        raise ConsensusError("Expected a 32-character consensus run ID.")
    return state_root() / "consensus" / run


@contextmanager
def _exclusive(directory):
    with (directory / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ConsensusError(
                "A coordinator already owns this consensus run."
            ) from exc
        yield


def _plan(meta):
    """List the reports a run asks for.

    Runs saved before version 4 went on to a discussion. Their two openings
    were written independently, so they are the reports of such a run.
    """
    if meta["version"] == SCHEMA:
        return meta["reports"]
    if meta["version"] not in (1, 2, 3):
        raise ConsensusError("Unsupported consensus record version.")
    return [
        {
            "id": f"opening-{slot}",
            "participant": slot,
            "viewpoint": None,
            "prompt": _prompt(meta["mode"], meta["task"]),
        }
        for slot in ("a", "b")
    ]


def _participant(meta, slot):
    if "participants" in meta:
        return meta["participants"][slot]
    return {
        "harness": HARNESSES_BEFORE_PARTICIPANTS[slot],
        "model": meta["models"][slot],
        "selector": None,
    }


def _finished(directory, meta, report):
    """Return a report's successful receipt, or None if it still has to run."""
    participant = _participant(meta, report["participant"])
    for attempt in sorted((directory / report["id"]).glob("attempt-*")):
        path = attempt / "call/receipt.json"
        if not path.exists():
            # run_turn publishes its starting receipt before launching a supervisor.
            continue
        receipt = _load(path)
        if receipt["status"] != "success":
            continue
        expected = {"provider": participant["harness"], "repo": meta["repo"]}
        if meta["version"] == SCHEMA:
            expected.update(
                prompt_sha256=_digest(report["prompt"]),
                context_sha256=_digest(meta["context"]),
            )
        if any(receipt.get(field) != value for field, value in expected.items()):
            raise ConsensusError(f"Mismatched provider receipt at {attempt}.")
        if receipt.get("model_requested", participant["model"]) != participant["model"]:
            raise ConsensusError(f"Mismatched model in the receipt at {attempt}.")
        if "model_identity" not in receipt and "model_requested" in receipt:
            model_identity(receipt, receipt)
        return receipt
    return None


def _investigate(directory, meta, report):
    participant = _participant(meta, report["participant"])
    folder = directory / report["id"]
    folder.mkdir(exist_ok=True)
    attempts = sorted(folder.glob("attempt-*"))
    for attempt in attempts:
        receipt = attempt / "call/receipt.json"
        if receipt.exists() and not turn_stopped(_load(receipt)):
            raise ConsensusError(
                f"An earlier provider call may still be active at {attempt}."
            )
    attempt = folder / f"attempt-{len(attempts) + 1:04d}"
    attempt.mkdir()
    run_turn(
        participant["harness"],
        repo=Path(meta["repo"]),
        prompt=report["prompt"],
        context=meta.get("context", READ_ONLY),
        model=participant["model"],
        selector=participant["selector"],
        edit=False,
        output_dir=attempt / "call",
    )


def _run_together(jobs):
    """Run every job to its end, then report any failures.

    The threads are daemons so that an interrupted coordinator exits at once.
    Its exit closes the pipes that tell each supervisor to stop its agent.
    """
    failures = [None] * len(jobs)

    def run(index, job):
        try:
            job()
        except OSError as error:
            failures[index] = ConsensusError(str(error))
        except BaseException as error:
            failures[index] = error

    threads = [
        # A copied context carries the workspace lock that each supervisor inherits.
        threading.Thread(
            target=contextvars.copy_context().run, args=(run, index, job), daemon=True
        )
        for index, job in enumerate(jobs)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    failures = [failure for failure in failures if failure]
    for failure in failures:
        if len(failures) == 1 or not isinstance(failure, RuntimeError):
            raise failure
    if failures:
        raise ConsensusError(" ".join(map(str, failures)))


def _view(directory, message=None):
    meta = _load(directory / "run.json")
    plan = _plan(meta)
    reports, missing = [], []
    for report in plan:
        try:
            receipt = _finished(directory, meta, report)
        except RuntimeError as error:
            receipt, message = None, message or str(error)
        if receipt is None:
            missing.append(report["id"])
            continue
        participant = _participant(meta, report["participant"])
        entry = {
            "id": report["id"],
            "participant": report["participant"],
            "viewpoint": report["viewpoint"],
            "harness": participant["harness"],
            "model": receipt.get("model_reported") or participant["model"],
            "text": receipt["text"],
        }
        path = directory / f"{report['id']}.md"
        if path.exists():
            entry["path"] = str(path)
        reports.append(entry)
    result = {
        "run": directory.name,
        "mode": meta["mode"],
        "task": meta["task"],
        "repo": meta["repo"],
        "subject": meta["subject"],
        "artifacts": str(directory),
        "status": "pending" if missing else "complete",
        "missing": missing,
        "reports": reports,
    }
    if "participants" in meta:
        result["participants"] = meta["participants"]
        result["reductions"] = [
            reduction
            for binding in meta["participants"].values()
            for reduction in binding["reductions"]
        ]
    if discussion := sorted(directory.glob("turn_*.md")):
        result["earlier_discussion"] = [str(path) for path in discussion]
    if (directory / "source_changed").exists():
        message = SOURCE_CHANGED
    if message:
        result.update(status="blocked", reason=message)
    return result


def _drive(directory):
    meta = _load(directory / "run.json")
    plan = _plan(meta)
    repo = Path(meta["repo"])
    if (directory / "source_changed").exists():
        raise ConsensusError(SOURCE_CHANGED)
    if snapshot(repo) != meta["subject"]:
        raise ConsensusError(
            "Repository differs from the frozen subject. Start a new run for this revision."
        )
    failure = None
    try:
        _run_together(
            [
                lambda report=report: _investigate(directory, meta, report)
                for report in plan
                if _finished(directory, meta, report) is None
            ]
        )
    except RuntimeError as error:
        failure = error
    if snapshot(repo) != meta["subject"]:
        # Restoring the files later can't show what each participant read.
        (directory / "source_changed").touch()
        raise ConsensusError(SOURCE_CHANGED) from failure
    for report in plan:
        receipt = _finished(directory, meta, report)
        path = directory / f"{report['id']}.md"
        if receipt and not path.exists():
            _publish(path, receipt["text"])
    if failure:
        raise failure
    return _view(directory)


def _positive(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError("value must be positive")
    return value


def register(subparsers):
    parser = subparsers.add_parser(
        "consensus",
        help="Get independent reports on one question from different models, to compare",
    )
    modes = parser.add_subparsers(dest="consensus_action", required=True)
    for mode in GOALS:
        config = modes.add_parser(
            mode, help=f"Ask for independent reports on {QUESTIONS[mode]}"
        )
        config.add_argument(
            "--repo", type=Path, default=Path.cwd(), help="checkout every participant reads"
        )
        config.add_argument(
            "--task",
            required=True,
            help="the neutral question every participant receives, without your own view",
        )
        config.add_argument(
            "--viewpoint",
            action="append",
            default=[],
            metavar="TEXT",
            help="a person or concern to answer from; give two or more for one report each, "
            "alternating between the participants (default: one report from each participant)",
        )
        # Accept invocations generated for the old CLI without limiting agents.
        config.add_argument("--timeout", type=_positive, help=argparse.SUPPRESS)
        config.add_argument("--deadline", type=_positive, help=argparse.SUPPRESS)
        roles.add_tier_option(config)
        for slot in ("a", "b"):
            config.add_argument(
                f"--{slot}",
                metavar="SPEC",
                help=f"the harness and model for participant {slot.upper()}, as HARNESS[:MODEL] or :MODEL",
            )
        config.add_argument(
            "--gpt-model", help="model for whichever participant uses Codex"
        )
        config.add_argument(
            "--opus-model", help="model for whichever participant uses Claude Code"
        )
    for mode, summary in (
        ("resume", "Run the reports a saved run is missing"),
        ("status", "Show a saved run's reports"),
    ):
        modes.add_parser(mode, help=summary).add_argument("run", help="consensus run ID")
    parser.set_defaults(func=handle)


def _start(args):
    mode = args.consensus_action
    if args.timeout or args.deadline:
        print(
            "Factory ignores legacy consensus time limits. Agent turns run until completion or cancellation.",
            file=sys.stderr,
        )
    repo = repo_root(args.repo)
    if not args.task.strip() or not repo.is_dir():
        raise ConsensusError("Supply a nonempty task and repository directory.")
    viewpoints = [viewpoint.strip() for viewpoint in args.viewpoint]
    if len(viewpoints) == 1 or not all(viewpoints):
        raise ConsensusError(
            "Give at least two nonempty viewpoints, or none for one report from each participant."
        )
    directory = _run_dir(uuid.uuid4().hex)
    if directory.is_relative_to(repo):
        raise ConsensusError("FACTORY_STATE_DIR must be outside the target workspace")
    subject = snapshot(repo)
    participants = roles.consensus_pair(
        roles.Policy(repo),
        a=roles.at_tier(args.a, args.tier),
        b=roles.at_tier(args.b, args.tier),
        harness_models={"codex": args.gpt_model, "claude": args.opus_model},
    )
    for binding in participants.values():
        print(roles.describe(binding), file=sys.stderr)
        for reduction in binding["reductions"]:
            print(f"Reduced assurance: {reduction}", file=sys.stderr)
    record = {
        "version": SCHEMA,
        "repo": str(repo),
        "task": args.task,
        "subject": subject,
        "mode": mode,
        "context": READ_ONLY,
        "participants": participants,
        "reports": [
            {
                "id": f"report-{number + 1}",
                "participant": "ab"[number % 2],
                "viewpoint": viewpoint,
                "prompt": _prompt(mode, args.task, viewpoint),
            }
            for number, viewpoint in enumerate(viewpoints or [None, None])
        ],
    }
    directory.mkdir(mode=0o700, parents=True)
    _publish(
        directory / "run.json", json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"Consensus run {directory.name}", file=sys.stderr, flush=True)
    return directory


def handle(args):
    action = args.consensus_action
    if action in GOALS:
        directory = _start(args)
    else:
        directory = _run_dir(args.run)
        if not directory.is_dir():
            raise ConsensusError("Consensus run does not exist.")
    if action == "status":
        result = _view(directory)
        if snapshot(Path(result["repo"])) != result["subject"]:
            result = _view(
                directory,
                "Repository differs from the frozen subject. The reports are historical.",
            )
        elif result["status"] == "pending" and (directory / "blocker.json").exists():
            result = _view(directory, _load(directory / "blocker.json")["reason"])
    else:
        try:
            with _exclusive(directory):
                (directory / "blocker.json").unlink(missing_ok=True)
                try:
                    with workspace_lock(Path(_load(directory / "run.json")["repo"])):
                        result = _drive(directory)
                except RuntimeError as exc:
                    result = _view(directory, str(exc))
                    write_json(directory / "blocker.json", {"reason": str(exc)})
        except ConsensusError as exc:
            result = _view(directory, str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "complete" else 2
