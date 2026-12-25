# Roles, harnesses and models

Factory hands three jobs to a separate model session: reviewing a change, simplifying a branch, and answering a question independently for `factory consensus`. Each job is a role. A harness is the agent CLI that runs the session: Codex, Claude Code or Devin. Codex and Claude Code each run one vendor's models. Devin runs models from several vendors, so one Devin install can fill a role with a GPT model and another with a Claude model. Factory decides which harness and model fill each role, tells you why, and lets you override the choice.

| Role | Job | What the harness must provide |
| --- | --- | --- |
| `reviewer` | Fills each fresh, read-only turn in a [scoped review](local.md#how-review-findings-affect-the-gate). | Read-only turns |
| `simplifier` | Edits the branch, runs local tests, then assesses the check results. | Editing, a sandboxed shell, read-only turns and session resume |
| `consensus-a`, `consensus-b` | Each answers the same question without seeing the other's [report](consensus.md). | Read-only turns |

## See what fills each role

Run `factory roles` from the project. `factory doctor` prints the same report beside its other checks.

```sh
factory roles --repo .
```

The report shows:

- `host`: the harness whose session is running Factory, and the evidence for it.
- `harnesses`: each supported CLI, whether it is installed and signed in, and what it can do.
- `roles`: for each role, the harness, the model argument Factory will pass, where the choice came from, and any reduced assurance. `SIGNED_OUT` means the chosen harness needs a login before the role can run.

A login check cannot prove model access; only the first live turn does.

## Override a role for one run

A role spec names the harness and model for one role. Pass it to the command that uses the role.

```sh
factory review RUN_ID --reviewer claude
factory review RUN_ID --reviewer devin:gpt-6-2-astra
factory simplify --simplifier claude:frontier --base trunk --task '...' --check '...'
factory consensus design --a claude --b codex:frontier --task '...'
factory consensus design --a devin:gpt-6-2-astra --b devin:claude-opus-5-5 --task '...'
```

A spec has three forms:

| Spec | Meaning |
| --- | --- |
| `HARNESS` | Use this harness. A lower-priority setting still supplies the model when it names a tier or was written for the same harness. Otherwise the role's default tier applies. |
| `HARNESS:MODEL` | Use this harness and this model. |
| `:MODEL` | Keep the harness Factory resolved and change only the model. |

`MODEL` is a tier, `default`, a model family or a complete model name. When the user names a harness or model for a job, pass it with the role's flag.

## Choose a model tier

A tier names how capable a model the role needs, so the same request works on any harness.

| Tier | Use it for | Default for |
| --- | --- | --- |
| `frontier` | A family for work where one turn carries the whole judgment. | `reviewer` |
| `standard` | A family for work that repeats across rounds, or that several sessions do side by side. | `simplifier`, `consensus-a`, `consensus-b` |
| `default` | Whatever model the harness itself would choose. Factory passes no model. | |

Choose the tier for each run from the task, the way you choose a round count. Pass `--tier frontier` to select that tier for every role the command fills, or put a tier in one role's spec.

| The task | Tier |
| --- | --- |
| A design that spans several components, is hard to reverse, or has no clear precedent in the codebase | `frontier` for consensus |
| A diagnosis with competing explanations or thin evidence | `frontier` for consensus |
| A change to access control, stored data, concurrency or a compatibility contract | `frontier` for simplification |
| A localized change, a routine decision between known options, or a question the evidence nearly settles | The role default |
| A low-risk change where the user asks for a cheaper review | `standard` for the reviewer |

Diff size alone is a poor reason to raise a tier. A run keeps its model until it finishes, so choose before you start it.

```sh
factory consensus design --tier frontier --task '...'
factory simplify --tier frontier --rounds 3 --base trunk --task '...' --check '...'
factory review RUN_ID --tier standard
```

The [built-in policy](../scripts/defaults.toml) maps each tier to a model family for each harness, and Factory's code names no model. Claude Code accepts a family name directly. Codex accepts only complete model names, so Factory asks `codex debug models` which listed model currently carries the family. If that catalog is unavailable, a default role uses Codex's own default model and reports the reduction. A tier you asked for by name fails with the choice to make: set the role to `codex:default`, or name a model yourself, which Factory passes to Codex as written.

Devin's tiers each list a GPT family and then a Claude family. Factory takes the first family whose vendor the role doesn't need to avoid, so a Devin-only machine still gets a reviewer from a vendor other than the writer's and consensus participants from two vendors. Factory asks `devin models list` for the model a name selects and passes Devin the complete model UID, such as `gpt-6-2-astra-medium` for the `gpt-6-2-astra` family. Devin's short aliases follow Devin's own catalog: `opus` currently selects `claude-opus-5`, not the newest Opus, so name the family when the version matters. A name the catalog doesn't list fails before any turn starts.

## Set your own defaults

Put role specs in `~/.config/software-factory/config.toml`, or under `XDG_CONFIG_HOME` when it is set. Use `[models.HARNESS]` to change the family behind a tier.

```toml
[roles]
reviewer = "codex"
simplifier = "claude:frontier"

[models.claude]
standard = "sonnet"

[models.devin]
standard = ["claude-sonnet-5-5", "gpt-6-sol"]
```

A tier can name one family or a list in order of preference.

A project can declare the same tables in its `software-factory.toml`. The project file may be part of the change under review, so Factory ignores its role settings until you approve them. Read the settings, then run `factory roles --repo . --approve`. A later edit to those tables needs another approval.

Factory resolves each role in this order and reports which source decided:

1. The flag for this run.
2. The approved project configuration.
3. Your user configuration.
4. The default for this machine.

## How Factory chooses a default

Factory considers the harnesses that are installed, signed in and able to do the role's job. The simplifier is Claude Code when it is available, then Codex, then Devin. Consensus uses Codex for A and Claude Code for B when both are available, so the participants come from different vendors. Devin comes last for every role, and fills each role on a machine where it is the only harness.

The reviewer comes from a different vendor than the writer, the session that last changed the code. After a completed simplification run that changed the branch, the writer is the vendor of the simplifier's model. Otherwise Factory treats the hosting session as the probable writer. A Devin host can run any vendor's model and doesn't say which one, so its vendor is unknown. With no writer signal, Factory prefers Codex.

Factory finds the host from the nearest agent process above it, then from environment variables the host sets. A session started inside another agent's terminal inherits the outer agent's variables, which is why the process decides first. Set `FACTORY_HOST` to a harness name or `none` when the detection is wrong.

## Reduced assurance

With only one harness, Factory still fills every role and states how the result is weaker:

| Statement | What it means |
| --- | --- |
| The reviewer shares a vendor with the writer | The review comes from a fresh session of a related model. It is less independent than a review from another vendor. |
| The reviewer's independence is unverified | Only one vendor's harness is available and Factory could not tell who wrote the change, or the writer is a Devin host whose model's vendor Factory cannot tell. |
| The vendor of the reviewer's or a participant's model is unknown | The model is a router or pairing, such as Devin's `adaptive` or `fusion-*`, that no vendor in the policy matches. |
| Same-model consensus | Both participants use one harness and model. Matching reports show consistency between two sessions. |
| Same-harness consensus, model diversity unverified | Both participants use one harness that does not report its model. |
| Both consensus participants come from one vendor | The participants use different models from the same vendor. |
| The role uses the harness default model | The harness could not list its models, so Factory could not resolve the role's default tier. |
| Devin's shell can reach the network | Devin's sandbox protects files and Git metadata but doesn't block network access, so neither a read-only turn nor the simplifier's commands are kept offline. |

Each reduction appears in the `reductions` field of the role report, in a review's `review_reductions` and receipt, and in a consensus result. A reduced review still satisfies `--require-review`. Report each reduction to the user with the result. If the user requires an independent vendor, install and sign in to a second harness, then rerun the step.

## What each harness provides

| | Codex | Claude Code | Devin |
| --- | --- | --- | --- |
| Read-only turn | Read-only sandbox with a shell | File-reading tools, no shell | Devin's file-reading tools, when the model has them, and a sandboxed shell that can read the checkout and run Git but write nowhere. The shell can reach the network. |
| Editing turn | Workspace-write sandbox. The shell cannot reach the network or write Git metadata. Temporary files go to a private directory for that turn. | File tools and a sandboxed shell. Factory denies writes to `.git`, `git commit` and `git push`. | File tools and a sandboxed shell that can write only the checkout and a private temporary directory. Factory denies writes to `.git`, `git commit` and `git push`. The shell can reach the network. |
| Session resume | Yes | Yes | Yes |
| Reports its model | No | Yes | Yes, per step in its transcript |

A reviewer without a shell cannot run Git, so Factory puts the complete diffs in its prompt. If the diffs are too large to deliver that way, the review is `BLOCKED` with the reason.

Factory starts each Devin turn in an empty private directory rather than in the checkout, with a configuration of its own in place of yours. A branch under review can ship Devin project settings and hooks, and Devin would run those hooks if it started inside the checkout. Factory's configuration delivers the turn's instructions through a session-start hook, so the prompt stays the session's only user message. A second hook admits only the tools the turn needs: file reading and the sandboxed shell, plus file editing in an editing turn. It blocks Devin's browser, skills, subagents and MCP tools, which Devin's permission rules can't all name. Factory also turns off the settings Devin imports from other tools. Devin still loads your global Devin rules and lists your skills, which the model can't open. Devin's tools differ by model: its GPT models have no file-reading tool and read through the shell. Devin shows denied tools to the model, so a denied call doesn't fail a turn. The receipt counts the calls Devin rejected for want of approval as `rejected_tool_calls`.

Each turn's receipt records the model Factory requested as `model_requested`, the tier or family it came from as `model_selector`, and what the harness reported as `model_reported`. For Devin, the report is the model of each reply step in this turn. `model_identity` is `matched`, `indeterminate` when the report cannot settle it, `unrequested` when Factory passed no model, or `unreported` when the harness named none. A report is indeterminate when it lists several models or leaves out a revision the request pinned. A turn fails if the harness reports a different model than the one requested.

## Start an unattended worker on each harness

A [maintenance loop](maintenance.md#run-each-round-as-a-fresh-worker) starts each round as a fresh worker, and an [architecture swarm](swarm.md#give-each-worker-an-area-to-own) starts many workers at once. Unlike a role, a worker can edit, commit and push, so it runs with the caller's own permissions rather than in a Factory sandbox. Pass the brief as the worker's prompt. On a command line, save the brief to a file and send it on standard input. Claude Code's `--allowedTools` and `--disallowedTools` take every word that follows them, so a prompt written after either one is read as a list of tools.

Start the worker as a background worker by default: a subagent that runs inside the orchestrator's process, in its own worktree, with a clean context. Use one only when the host lets the orchestrator start as many as the work needs in all, and when the work may know about the repository. Someone designing independently from the requirements alone may not. A limit on how many run at once is fine: queue the rest. When the host has no such workers or caps the total, start the worker in its own worktree with the harness's non-interactive mode. Start an independent designer that way too, in a folder outside the repository, and add `--skip-git-repo-check` for Codex, which otherwise refuses to run there:

| Harness | Non-interactive mode |
| --- | --- |
| Codex | `codex exec` |
| Claude Code | `claude --print` |
| Devin | `devin --print` |

Background workers and the version of each harness change often, so check what the installed host offers before you start the first worker. Give the worker the permissions it needs to run checks, use Git and reach the forge without asking, because nobody is there to answer. When the host refuses to start one kind of worker, use the other.

## Saved runs

A run saves its role bindings when it starts. `resume` and `status` reuse the saved harness and model, whatever the current configuration says. A run saved without role bindings keeps a fixed assignment: Claude Code with `opus` for simplification, and Codex for A with Claude Code for B in consensus.
