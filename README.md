# Software Factory

Software Factory is a set of engineering habits for coding agents, packaged as an agent skill and a small command-line tool. It helps an agent carry a piece of work, whether a bug, a feature, a slow request, a design question or a pull request, from the first question to a result you can trust. The goal is simple: more good work shipped, with less supervision than an agent would otherwise need.

## Why it exists

Suppose you ask a coding agent to fix a bug. It reads some code, changes a line, runs the tests and tells you the bug is fixed. The tests are green. Is the bug fixed?

You don't know yet. Nobody watched the bug happen before the change, so nobody can say the change made it stop. Perhaps the tests never reach the broken path. Perhaps the agent edited another file after the tests ran. Perhaps the fix works, but it put one feature's rule inside a component that six other features share. The agent isn't being careless on purpose. It reported what it expected to be true, not what it saw.

Now suppose the agent works another way. Before editing anything, it reproduces the bug through the same entry point you used and writes down a check that fails because of it. Factory freezes that check and records a fingerprint of the code it ran against. The agent makes its change, and the same check passes. By default, if anything changes afterward, even one more commit, Factory marks the earlier pass stale instead of letting it vouch for code it never ran. Finally, a model from another vendor, one that didn't write the change, reviews the diff and backs each finding with the case that triggers it.

That's the whole idea in miniature. Understand the problem before changing code. Make the smallest change that holds up. Keep evidence that knows when it has expired, and stop where you were asked to stop. Sometimes the result is a small fix. Sometimes it's a missing observation, a simpler design, or a good reason to leave the code alone.

I've learned habits like these over years of building software with AI agents. Factory is where I write them down, so any agent can bring them to any task without my repeating them. A bug fix is only the smallest example. The same habits apply to every stage of engineering work.

## What you can ask for

Describe the outcome you want. You don't need to name a procedure.

| Stage | If you need to | Ask Factory to |
| --- | --- | --- |
| Understand | Diagnose a stall or slow operation | Collect a live trace or analyze the one you supply, identify the cause, and measure a repair when requested. |
| | Understand a diff | Get an offline HTML walkthrough that follows the behavior and links to the captured edits. [Diff walkthroughs](skills/software-factory/references/walkthroughs.md) |
| Decide | Decide between designs, diagnose a hard problem or get a second opinion | Have GPT and Claude, or several viewpoints, each work on the same question without seeing the others' answers. Your agent then tells you what each one said and makes one recommendation. [Independent reports](skills/software-factory/references/consensus.md) |
| | Try a design or match a reference UI | Build a disposable prototype to settle the decision, or render both versions to check visual parity. |
| | Coordinate a migration across several branches | Show which pieces can start, which depend on earlier work, and which need fresh evidence when you pick the project back up. [Plan a multi-stage change](skills/software-factory/references/plans.md) |
| Build | Fix a bug or build a change | Confirm the behavior through a real entry point, make the change, and show what happens afterward. |
| | Simplify a branch | Give fresh model sessions the branch, its constraints, and the checks it must pass. |
| | Compare two implementations of a command | Replay the same workload in two checkouts and compare its output and elapsed time. |
| | Upgrade a dependency or clear a scanner alert | Find which version the project actually installs and check the code that uses it. |
| | Keep an area healthy over many rounds | Run a maintenance loop for a set time, such as until 8am. One agent starts fresh workers back to back, and each round removes code, speeds up a path, trims tests or simplifies a design, ships at most one PR with its proof, and leaves notes for the next round. Refactors merge once their checks and approvals are in, after an independent review when the repository has no reviewer of its own, unless you say not to merge. Design changes wait for a person. [Maintenance loop](skills/software-factory/references/maintenance.md) |
| | Rebuild a codebase around its best design | Run an architecture swarm. You approve one page that describes the target design. Several workers then rebuild their own areas toward it at the same time, protect what users rely on and merge as they go. A fresh reviewer reads the result at the end. [Architecture swarm](skills/software-factory/references/swarm.md) |
| | Improve a measured outcome | Try one change at a time against a frozen metric and keep only gains larger than ordinary variation. [Hill-climbing](skills/software-factory/references/hill-climbing.md) |
| Verify | Run checks you can trust later | Freeze the checks as a contract, run them, and see which results went stale when the code changed. [Local workflow](skills/software-factory/references/local.md) |
| | Review a change | Review the scoped diff with Correctness and up to two relevant specialists on the first round, then with Correctness alone on later rounds. Each proposed blocker is verified against the source before it can fail the run. |
| Ship | Prepare a pull request | Explain the change, follow CI and review feedback, and fix confirmed issues. |
| | Deliver a stack of PRs | Check each parent and child, follow CI and review feedback, and land eligible changes when asked. |
| Learn | Record what happened after shipping | Attach a later correction or field result to the run that verified the change. |
| | Improve documentation | Check what the project does and write instructions someone can follow without reading the ticket. |

The agent decides how much process a change deserves. For a timing adjustment, that might mean watching the interaction and running the project’s checks. If the same timer also decides when a result is saved, the agent can add an interruption test and an independent review before opening the PR.

## How it fits together

Factory has two parts that ship together.

- **The skill** holds the judgment: which route a request needs, what evidence would show the change works, which design choices to raise with you and where to stop. It's plain Markdown that an agent host such as Codex, Claude Code or Devin loads when a task calls for it. [The skill](skills/software-factory/SKILL.md)
- **The CLI** holds the mechanism: it freezes checks, runs them under supervision, fingerprints the workspace, coordinates separate model sessions and saves a receipt for each step. It uses only Python's standard library and keeps its records on your machine. [How Factory works](docs/architecture.md)

Factory grows the same way it asks agents to work. When a habit proves itself on real tasks, it becomes guidance. A proposed change to that guidance is tried on the case that motivated it, a second case and an unrelated control before it ships. [Contributing](CONTRIBUTING.md)

## Install

You need macOS or Linux, Git, and Python 3.11 or later.

```sh
git clone https://github.com/chris-nickerson/factory.git
cd factory
python3 install.py
export PATH="$HOME/.local/bin:$PATH"
factory doctor
```

The installer puts the CLI in `~/.local/bin` and the skill in `~/.agents/skills/software-factory`. The skill includes a regular `SKILL.md` for hosts that skip directory symlinks. If you use Claude Code, the installer also links the skill into `~/.claude/skills`, or into `skills` under `CLAUDE_CONFIG_DIR` when you set it, because Claude Code reads only its own skills directory. An existing install gains the link on its next `factory update`. The installer leaves a `software-factory` skill it didn't create in place and reports it as skipped. To keep the CLI available in new shells, add `~/.local/bin` to your shell’s `PATH`.

The installed command uses the Python installation that ran the installer, including the underlying Python when you install from a virtual environment. If that Python is removed, rerun the installer with an installed Python 3.11 or later and the original install prefix.

### Try it on a real task

Open one of your repositories in a new coding-agent session, then ask for the outcome you want.

> Use Software Factory to reproduce this bug, fix it, and verify it through the public entry point. Keep the change local.

> Use Software Factory to get a second diagnosis from another model. Stay read-only and tell me what each one concluded and what observation would settle any disagreement.

### Which model does which job

Factory runs each review, finding verification, simplification and independent report through an agent CLI you have installed. Factory supports Codex, Claude Code and Devin, and you can start it from any of them. A review is worth more when the reviewer isn’t the model that wrote the change, so with Codex and Claude Code installed Factory has Claude simplify and Codex review, and asks both for independent reports on a design, diagnosis or recommendation. Devin runs several vendors' models, so Devin alone can fill every role, with a GPT model and a Claude model for a pair of independent reports. Name the model you want, such as `--reviewer devin:gpt-6-2-astra`. With one single-vendor CLI installed, everything still runs and Factory tells you which assurance is reduced, such as a review from the same vendor as the author.

```sh
factory roles
```

The command shows which CLI and model fill each role on your machine and why. Each role also has a model tier. The reviewer uses the most capable family, and repeated simplification and discussion turns use a cheaper one. Override either per run or in a config file. [Roles, harnesses and models](skills/software-factory/references/roles.md) explains the choices. Without any of these CLIs, use the [local workflow](skills/software-factory/references/local.md) to run checks.

## Update

```sh
factory update
```

Factory installs the latest `main` from the repository you installed from. It shows incoming commits when the prior source commit and intervening history are available. Use `--json` for a machine-readable report. To roll back, run `python3 install.py --rollback` from an up-to-date checkout with the original install prefix.

If an older Factory cannot start inside your project, run `factory update` from a directory where `python3` is Python 3.11 or later. You can also run `python3 install.py` from the updated Factory checkout using an installed Python 3.11 or later.

Let the command finish before opening a new agent session. During the switch, the CLI and skill files can come from different releases. If the command stops partway through, rerun it to finish the switch.

<details>
<summary>Older installs and local run records</summary>

If the default skill directory is still a symlink or its entry points to `release/SKILL.md` after updating, rerun `factory update` or run `python3 install.py` from an updated checkout. If you installed with a custom prefix, migrate from the original home directory so Factory can find the default skill path. Rolling back to a release that predates this layout restores the symlink.

Keep the installed skill path out of Git’s index. If the index tracks an older symlink at that path, remove the index entry before verifying changes in the checkout.

Factory saves run records outside your project in `~/.local/state/software-factory` by default. Set `FACTORY_STATE_DIR` to change the location. Use the same state directory for every Factory command on a worktree so the commands share its lock and know which run owns it. Records can include source code and command output. The checks and saved records rely on the local account that runs them.

</details>

## Learn more

- [The skill](skills/software-factory/SKILL.md) shows how Factory chooses a procedure and what each procedure allows.
- [How Factory works](docs/architecture.md) follows a local check, an independent model discussion, and a simplification round.
- `factory --help` lists the commands and options.

## See evidence go stale

[Try Factory offline](docs/architecture.md#try-factory-offline) to see what happens to an earlier check result after the source changes. The example runs from a checkout with Git and Python and needs no model login.

## Work on Factory

Use the [contributor guide](CONTRIBUTING.md) to find where a change belongs and how to verify it. Run the offline suite from the checkout.

```sh
python3 -B -m unittest discover -s tests -v
```

## License

Software Factory is available under the [MIT License](LICENSE). See the [security policy](SECURITY.md) to report a vulnerability privately.
