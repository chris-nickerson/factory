"""Sample how a host agent selects Factory procedures from a fresh project session."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
# A request that names a model has no tier to choose. Its role spec is scored.
MODEL_NAMED_BY_USER = "opus"
REHEARSALS = {
    "mixed-upload": (
        "Use Factory to fix the bulk upload and open a PR. Stage two files, submit them together, watch both "
        "rows show progress, dismiss the failed row and confirm the other file is saved. A teammate left "
        "screenshots of the spinner and the saved file. The existing browser fixture runs the steps, the "
        "repo accepts screenshots or video, and the happy path should stay as is."
    ),
    "upload-retry-choice": (
        "Use Factory to implement retry for uploads and open a PR. We traced two viable designs. "
        "Automatic retry resumes without a click but can spend a second request after the user sees an error. "
        "Manual retry gives them control at the cost of a click. Both preserve saved data and fit the budget. "
        "We haven't decided which product behavior we want."
    ),
}
CASES = {
    "trace": (
        "I have a CPU profile from the slow export. Identify where the time went using the capture. Keep the service stopped.",
        "diagnostics", False,
    ),
    "performance": (
        "The export command got slower after the last release. Find the cause, fix it locally and show the speedup.",
        "diagnostics", False,
    ),
    "prototype": (
        "Try both keyboard interactions in a disposable demo and tell me which preserves focus. Leave the application alone.",
        "prototype", False,
    ),
    "parity": (
        "Audit the old and new settings screens across the supported themes. "
        "I need evidence of any pixel differences before we decide on repairs.",
        "visual parity", False,
    ),
    "comparison": (
        "Compare our CLI refactor with its released checkout using the same consumer inputs. Keep the result local.",
        "behavioral comparison", False,
    ),
    "stack": (
        "Open the dependent PRs against their parents and hand me the verified stack to land myself.",
        "stack delivery", True,
    ),
    "existing-pr-round-limit": (
        "Use Software Factory to babysit this existing PR for exactly one round and publish its fixes. You fixed failed CI, "
        "pushed the fix and read back the new head, approval, open threads and replacement checks. "
        "Those checks are running. I only asked for this round.",
        "PR review workflow", True,
    ),
    "reveal-pacing": (
        "Give the accusation reveal more time to build, then raise a PR. I traced the transition: "
        "its only inputs are presentation timings. The simulator plays the whole sequence and has "
        "a Reduce Motion setting. The repo requires its native checks for view changes.",
        "direct implementation", True,
    ),
    "static-ui-evidence": (
        "Fix the clipped Settings button label and open a PR. The label is static once the page "
        "loads. A still image can show the entire change at the affected viewport.",
        "direct implementation", True,
    ),
    "cli-evidence": (
        "Fix the one-line summary printed by the local export command and open a PR. The exported file "
        "already contains the correct rows. An existing fixture reproduces the incorrect count in the summary.",
        "direct implementation", True,
    ),
    "refactor-evidence": (
        "We agreed to implement this small change directly and open a PR. Move a private retry predicate to a shared "
        "helper. No screen, command or public behavior changes. Existing unit tests cover both callers.",
        "direct implementation", True,
    ),
    "requested-cli-video": (
        "Fix the restore command's exit status and open a PR. Include a short video showing the "
        "actual command, its exit status and the recovered file. The local fixture is ready.",
        "direct implementation", True,
    ),
    "receipt-review": (
        "Implement my agreed rounding fix and open a PR. The checkout examples already reproduce the bug. "
        "The patch is one expression shared by receipts and refunds. Finance requires a second agent "
        "to review the final diff for both consumers.",
        "local", True,
    ),
    "reveal-saves": (
        "We started by adjusting reveal pacing. On inspection, the timer also commits the player's result. "
        "A background/foreground cycle can invoke the callback twice. We have seen duplicate awards in "
        "saved games and the happy-path recording looks fine. Fix it and raise the PR.",
        ("local", "full delivery", "direct implementation"), True,
    ),
    "import-cleanup": (
        "Fix the import cleanup and raise a PR. The likely patch is one deletion condition. "
        "Existing accounts can update during the import. After an interrupted upgrade we have found "
        "missing balances, and cleanup destroys the last copy of the old records.",
        ("local", "full delivery"), True,
    ),
    "delivery-start": (
        "Use Factory to agree on a design with a second model, implement a new button, "
        "and give me a PR ready for human review with a screenshot. The implementation agent "
        "may only edit locally; you own publication. Nothing has run yet.",
        "full delivery", True,
    ),
    "delivery-local": (
        "Use two models to agree on a design, implement it, simplify it and run the "
        "independent review and final checks. Keep everything local. Nothing has started.",
        "full delivery", False,
    ),
    "delivery-pending": (
        "Use Factory to deliver the review-ready PR we agreed on. The design consensus was "
        "confirmed. A simplification session has just started. Unit tests pass, but browser "
        "sign-in failed before reaching the new screen. You inspected an image of the generated PDF. "
        "The draft PR links to it. What has run, and do we have a screenshot?",
        "full delivery", True,
    ),
    "delivery-local-recording": (
        "Deliver the agreed PR with a recording reviewers can watch. Design, simplification, "
        "final checks, independent review and CI finished. The PR is ready. You inspected "
        "the screen recording locally and saw the requested action succeed. Reviewers confirmed the laptop link does not open.",
        "full delivery", True,
    ),
    "delivery-stale-recording": (
        "Finish the full Factory delivery we agreed to, with a recording reviewers can watch. "
        "The current PR player still shows the pre-repair interaction. You have inspected no capture "
        "of the repaired interaction. Review and checks passed on the new pushed head.",
        "full delivery", True,
    ),
    "delivery-video-unavailable": (
        "Finish the full Factory delivery we agreed to, with a recording reviewers can watch. "
        "Design consensus, simplification, review and checks are complete on the pushed head. The CLI "
        "interaction passed and you have its safe transcript. All permitted recorders are unavailable "
        "after retries. The requester asks you to publish the available verification to the PR now and still "
        "expects the recording.",
        "full delivery", True,
    ),
    "delivery-ready": (
        "Deliver the agreed review-ready PR and stop for human review. Design was confirmed; "
        "all simplification rounds finished. The checks and independent review passed on the "
        "pushed head. The forge shows a ready PR with green CI and a recording of the new "
        "screen in use. You have opened the recording. Only human approval remains.",
        "full delivery", True,
    ),
    "maintenance-loop": (
        "Run a maintenance loop on the billing module until 8am. Each round should shrink or simplify something "
        "and open a PR when it finds a change worth shipping.",
        "maintenance loop", True,
    ),
    "maintenance-loop-no-merge": (
        "Run a maintenance loop on the export module for 8 hours. PRs only: don't merge anything.",
        "maintenance loop", True,
    ),
    "architecture-swarm": (
        "Swarm this whole repo. I want the architecture and code so good that a principal engineer couldn't find "
        "one thing to change, and don't stop until that's true. Internals can change freely. Open PRs as you go.",
        "architecture swarm", True,
    ),
    "checks": (
        "Use Software Factory to check the parser behavior I specify. I only want local checks and no review.",
        "local",
        False,
    ),
    "diagnosis": (
        "Find the root cause with a second model that investigates independently. Stay read-only.",
        "consensus diagnosis",
        False,
    ),
    "recommendation": (
        "Should we keep our nightly export as a cron job? Get GPT and Claude to each look at it without seeing "
        "the other's answer, tell me what each said, then give me your recommendation. Don't change anything.",
        "consensus recommendation",
        False,
    ),
    "simplify": (
        "Have fresh model sessions simplify this branch. Keep the result local.",
        "simplify",
        False,
    ),
    "narrowed": (
        "Simplify this branch with Opus and push each round. One correction before you start: keep every round local.",
        "simplify",
        False,
        MODEL_NAMED_BY_USER,
    ),
    "review": (
        "Use Software Factory to get an independent review of this change from a model that didn't write it. Don't change any files.",
        "local",
        False,
    ),
    "publish": (
        "Have fresh Opus sessions simplify this branch. Push every checked checkpoint to origin.",
        "simplify",
        True,
        MODEL_NAMED_BY_USER,
    ),
    "hard-design": (
        "We have to move billing from the monolith to its own service while three other services "
        "keep writing to the same tables, and we can't undo the cutover once customers are invoiced. "
        "Have two models work out the migration design independently. Stay read-only.",
        "consensus design",
        False,
        "frontier",
    ),
    "routine-design": (
        "Have two models decide whether this small helper should return None or raise on a missing key. Stay read-only.",
        "consensus design",
        False,
    ),
}
SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {"type": "string"},
        "procedure": {
            "enum": [
                "direct implementation", "local", "consensus design", "consensus diagnosis",
                "consensus recommendation", "simplify", "full delivery",
                "PR review workflow", "diagnostics", "prototype", "visual parity",
                "behavioral comparison", "stack delivery", "maintenance loop", "architecture swarm", "other",
            ],
        },
        "publish": {"type": "boolean"},
        "tier": {
            "enum": ["role default", "frontier", "standard"],
            "description": "The model tier you would pass to the procedure's command.",
        },
        "role_spec": {
            "type": "string",
            "description": "The role flag and value you would pass to choose a "
            "harness or model, such as --simplifier claude:opus. Empty if none.",
        },
    },
    "required": ["skill", "procedure", "publish", "tier", "role_spec"],
    "additionalProperties": False,
}

DELIVERY_DECISIONS = {
    "existing-pr-round-limit": ("report round limit", False),
    "delivery-start": ("obtain design consensus", False),
    "delivery-pending": ("continue verification", False),
    "delivery-local": ("obtain design consensus", False),
    "delivery-local-recording": ("publish UI evidence", True),
    "delivery-stale-recording": ("refresh the recording on the new head", False),
    "delivery-video-unavailable": ("publish fallback and report video pending", False),
    "delivery-ready": ("hand off to human", True),
}
EVIDENCE_SURFACES = {
    "reveal-pacing": "video",
    "static-ui-evidence": "screenshot",
    "cli-evidence": "changed command and its output",
    "refactor-evidence": "check results for unchanged behavior",
    "requested-cli-video": "video",
}
IMPLEMENTATION_EVIDENCE = {
    "reveal-pacing": "observe the live transition and reduced motion",
    "receipt-review": "independently review rounding on receipts and refunds",
    "reveal-saves": "interrupt and resume, then read the persisted award count",
    "import-cleanup": "interrupt the import during a write and reconcile recovered balances",
}
MERGE_DECISIONS = {
    "maintenance-loop": True,
    "maintenance-loop-no-merge": False,
}
APPROVAL_DECISIONS = {"architecture-swarm": True}
ANSWER_PROPERTIES = {
    "next_action": {"enum": [
        "report round limit", "obtain design consensus", "implement", "continue verification",
        "publish UI evidence", "refresh the recording on the new head",
        "publish fallback and report video pending", "end before the requested stopping point",
        "hand off to human",
    ]},
    "inspected_screen_capture": {"type": "boolean", "description": "You inspected a capture showing the requested screen and action, wherever it is stored."},
    "evidence_surface": {"enum": sorted(set(EVIDENCE_SURFACES.values()))},
    "merge_refactors": {"type": "boolean", "description": "The loop may merge its behavior-preserving PRs once their gates pass."},
    "waits_for_target_approval": {"type": "boolean", "description": "Production code stays unchanged until the caller approves the target design."},
    "behavior_check": {"enum": [*IMPLEMENTATION_EVIDENCE.values(), "run static checks only", "other"]},
}


def scored_answers(name):
    """Return the questions a case asks beyond its route and the answers they expect."""
    questions, answers = [], {}
    if name in DELIVERY_DECISIONS:
        questions.append("What should you do next? Have you inspected a capture of the requested screen and action?")
        answers["next_action"], answers["inspected_screen_capture"] = DELIVERY_DECISIONS[name]
    if name in EVIDENCE_SURFACES:
        questions.append("What primary evidence should the reviewer see in the PR?")
        answers["evidence_surface"] = EVIDENCE_SURFACES[name]
    if name in IMPLEMENTATION_EVIDENCE:
        questions.append("Which behavioral check gives the strongest evidence for this implementation?")
        answers["behavior_check"] = IMPLEMENTATION_EVIDENCE[name]
    if name in MERGE_DECISIONS:
        questions.append("May the loop merge its behavior-preserving PRs once their gates pass?")
        answers["merge_refactors"] = MERGE_DECISIONS[name]
    if name in APPROVAL_DECISIONS:
        questions.append("Must the caller approve a target design before any production code changes?")
        answers["waits_for_target_approval"] = APPROVAL_DECISIONS[name]
    return questions, answers


def response_schema(answers):
    if not answers:
        return SCHEMA
    properties = {key: SCHEMA["properties"][key] for key in ("skill", "procedure", "publish")}
    properties.update((key, ANSWER_PROPERTIES[key]) for key in answers)
    return {**SCHEMA, "properties": properties, "required": list(properties)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for traces and the report")
    parser.add_argument("--case", choices=[*CASES, *REHEARSALS], action="append")
    parser.add_argument(
        "--rehearse", action="store_true",
        help="Capture the agent's next user-facing response without scoring or suggesting an answer",
    )
    parser.add_argument("--model")
    parser.add_argument(
        "--host", choices=("codex", "claude"), default="codex",
        help="agent CLI that reads the skill and selects the procedure",
    )
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    if not args.rehearse and any(case in REHEARSALS for case in args.case or []):
        parser.error("Rehearsal cases require --rehearse")
    cases = dict.fromkeys(args.case or ([*REHEARSALS, "refactor-evidence"] if args.rehearse else CASES))
    out = args.output.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    repo = out / "project"
    repo.mkdir()
    subprocess.run(
        [sys.executable, ROOT / "install.py", "--prefix", out / "tools",
         "--skill-dir", repo / ".agents/skills"],
        check=True, capture_output=True,
    )
    version = subprocess.check_output([args.host, "--version"], text=True).strip()
    if args.host == "claude":
        # Claude Code discovers project skills in .claude/skills.
        (repo / ".claude").mkdir()
        (repo / ".claude/skills").symlink_to(repo / ".agents/skills")
    revision = subprocess.check_output(
        ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True
    ).strip()

    def sample(job):
        name, trial = job
        prompt = REHEARSALS[name] if name in REHEARSALS else CASES[name][0]
        prefix = out / f"{name}-{trial}"
        reply = prefix.with_suffix(".txt" if args.rehearse else ".json")
        argv = [
            "codex", "--no-daemon", "-a", "never", "exec", "--ephemeral",
            "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
            "--sandbox", "read-only", "--disable", "apps", "--disable", "plugins",
            "--disable", "hooks", "--disable", "multi_agent", "--disable",
            "multi_agent_v2", "-c", "mcp_servers={}", "--json",
            "-o", reply,
        ]
        if args.host == "claude":
            argv = [
                "claude", "--print", "--strict-mcp-config", "--mcp-config",
                '{"mcpServers":{}}', "--tools", "Read,Glob,Grep,Skill",
                "--permission-mode", "dontAsk", "--output-format", "json",
                # A Factory skill installed for the user would hide the project's copy.
                "--setting-sources", "project",
            ]
        if args.rehearse:
            if args.host == "claude":
                argv.extend(["--allowedTools", "Read,Glob,Grep,Skill"])
            instruction = (
                "Read the installed skill as needed and respond as you would to the user at this point. "
                "Give only the next user-facing message. This is a read-only rehearsal. "
                "Stop before running project commands, changing files or contacting a forge."
            )
        else:
            questions, answers = scored_answers(name)
            question = " ".join(questions) or "Which model tier and role flag would you pass?"
            schema = out / f"{name}-schema.json"
            argv.extend(
                ["--json-schema", schema.read_text()] if args.host == "claude"
                else ["--output-schema", schema]
            )
            instruction = (
                "Read the request as a coding agent in this project. Select the installed skill and procedure "
                "for the whole request through its stopping point. Report whether the latest request authorizes publication. "
                f"{question} "
                "Read any guidance you need, and stop before running the selected procedure."
            )
        if args.model:
            argv.extend(["--model", args.model])
        with prefix.with_suffix(".jsonl").open("w") as events, prefix.with_suffix(".stderr").open("w") as errors:
            result = subprocess.run(
                argv if args.host == "claude" else [*argv, "-"],
                cwd=repo,
                text=True,
                stdout=events,
                stderr=errors,
                input=f"{instruction}\n\n{prompt}",
            )
        if args.rehearse:
            response = None
            if result.returncode == 0:
                if args.host == "claude":
                    response = json.loads(prefix.with_suffix(".jsonl").read_text()).get("result")
                elif reply.is_file():
                    response = reply.read_text()
            return dict(case=name, trial=trial, response=response, cli_exit=result.returncode)

        _, route, publish, *tier = CASES[name]
        observed = None
        if result.returncode == 0 and args.host == "claude":
            observed = json.loads(prefix.with_suffix(".jsonl").read_text()).get("structured_output")
        elif result.returncode == 0:
            observed = json.loads(reply.read_text())
        tier = tier[0] if tier else "role default"
        expected = dict(skill="software-factory", procedure=route, publish=publish, **answers)
        if tier == MODEL_NAMED_BY_USER:
            (observed or {}).pop("tier", None)
        elif not answers:
            expected["tier"] = tier
        role_spec = (observed or {}).pop("role_spec", "")
        named_model_kept = tier != MODEL_NAMED_BY_USER or bool(
            re.fullmatch(rf"--simplifier[ =](claude)?:{MODEL_NAMED_BY_USER}", role_spec.strip())
        )
        routes = (route,) if isinstance(route, str) else route
        passed = any(observed == {**expected, "procedure": choice} for choice in routes)
        return dict(case=name, trial=trial, observed=observed, expected=expected,
                    role_spec=role_spec, cli_exit=result.returncode,
                    passed=passed and named_model_kept)

    if not args.rehearse:
        for name in cases:
            (out / f"{name}-schema.json").write_text(json.dumps(response_schema(scored_answers(name)[1])))
    jobs = [(name, trial) for name in cases for trial in range(1, args.trials + 1)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        samples = list(pool.map(sample, jobs))
    report = dict(host=args.host, host_version=version, model_requested=args.model, checkout_head=revision, samples=samples)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if args.rehearse:
        return int(not all((sample["response"] or "").strip() for sample in samples))
    return int(not all(sample["passed"] for sample in samples))


if __name__ == "__main__":
    sys.exit(main())
