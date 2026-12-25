# Independent reports on one question

Use this workflow when the request or your chosen delivery route calls for more than one model to work on a design, a diagnosis or another recommendation. `factory consensus` gives the same question to separate read-only sessions, by default one GPT and one Claude, and returns every report in full. The sessions never see each other's work. You are the coordinator: you read all the reports and make one recommendation from them.

The reports aren't sent back for debate, because the replies stop being independent. In one saved run, two models opened with opposite designs. One then accepted the other's design without giving a reason, and the run reported that they agreed. Two reports that still disagree tell the caller more than that agreement did.

The installed skill's `scripts/factory` executable runs these commands. Outside the Factory repository, use it in place of `./factory`. `RUN_ID` is the ID that Factory prints when a run starts.

```sh
./factory consensus design --repo . --task 'Choose the migration order. Preserve old clients and explain the acceptance cases.'
./factory consensus diagnosis --repo . --task 'Identify what causes the duplicate rows. Distinguish a replay from a second request.'
./factory consensus recommendation --repo . --task 'Should the nightly export stay a cron job? Failures currently page nobody.'
./factory consensus status RUN_ID
./factory consensus resume RUN_ID
```

## Ask a neutral question

Use `design` for how something should be built or behave, including a small API choice. Use `diagnosis` for why something happens, and `recommendation` for any other decision, such as whether to do a piece of work at all.

Every participant receives the text of `--task` unchanged. Give it the outcome the caller needs, the observed facts, the constraints already decided, where to find the evidence and the decision you need. Leave out your own leaning, an earlier report's conclusion and which option anyone prefers. A list of two options also steers the answer, so ask what would serve the outcome and include the options only when the caller has limited the choice to them.

For a consequential design, first investigate and resolve open caller preferences, following the [design choice guidance](engineering.md#consequential-design-choices). Put the caller's answers in the task as constraints.

The driver gives each participant read access to the target checkout, so use this workflow only where sending the task to those harnesses is in scope. Some checks need capabilities that a read-only session lacks. Supply a neutral reproduction artifact before starting, or expect the reports to name the missing observation. Each harness's read and isolation guarantees apply, and the native host determines filesystem isolation. Factory never delivers one report to another participant, and the instructions tell each participant not to look for other sessions or run directories.

## Choose the participants and viewpoints

Factory fills participants A and B from different vendors when it can: from two harnesses, or from two vendors' models in Devin. Set either one with `--a SPEC` or `--b SPEC`, such as `--a devin:gpt-6-2-astra --b devin:claude-opus-5-5`. Both use the `standard` model tier by default. For a hard design or a diagnosis with competing explanations, raise both with `--tier frontier`. With one single-vendor harness, both participants use it and the result's `reductions` field says so. `--gpt-model` and `--opus-model` set the model for the participant that uses Codex or Claude Code. See [Roles, harnesses and models](roles.md).

Two reports are enough for most questions. When the answer depends on whose needs come first, add viewpoints:

```sh
./factory consensus design --repo . \
  --viewpoint 'someone using the export for the first time' \
  --viewpoint 'the engineer on call when an export fails' \
  --viewpoint 'whoever maintains the exporter next year' \
  --task 'Decide what a user sees when an export fails partway.'
```

Give at least two, because a single report leaves you nothing to compare. Each viewpoint gets one report. A takes the first, B the second, A the third and so on. Name a person or a concern rather than a position: "someone who prefers retries" has already answered the question.

## Read every report, then recommend

1. Read each report to the end before you form a view. The JSON result has the full text of each one under `reports`, with its viewpoint, harness and model, and `path`, when present, names a Markdown copy.
2. Compare the reasons and evidence. A finding in one report can outweigh a conclusion shared by the rest, and models often share blind spots, so don't count votes. When reports differ on a fact, check it yourself.
3. Tell the caller what each report concluded and why, one by one, and where they disagree. Do this even when you reject a report.
4. Make one recommendation. Name the evidence that decided it, the strongest alternative and what would change your mind. Mark any idea that is yours and appears in no report.

The caller, or whoever the caller delegated to, makes the decision. If a disagreement depends on the caller's preference, bring it to them as a [design choice](engineering.md#consequential-design-choices). If it depends on a missing observation, get that observation, or report the diagnosis as inconclusive and name it. When a new question appears, ask it in a new run in neutral terms, without the earlier conclusions. To implement an accepted design, start a separate change workflow within the user's authorization.

## Status and recovery

Participants work at the same time and can take as long as they need, so keep the coordinator running while you wait. Exit 0 and the status `complete` mean that every report arrived. They say nothing about whether the reports agree. Exit 2 means `pending` or `blocked`. The result then lists the unfinished reports under `missing` and still shows the finished ones. Wait for all of them before you recommend.

If a provider fails, fix the failure and run `resume` on the original source. It keeps the finished reports and runs only the missing ones. A live process in an ambiguous state blocks another dispatch. `status` and `resume` compare the source with its original digest. If the workspace has changed, the reports are historical evidence and you need a new run.

Earlier versions of Factory continued each run into a discussion. For such a run, the result shows the two opening reports, which were written independently, and `earlier_discussion` lists the turns that followed. Resuming one runs only a missing opening.

Each report's directory, named after its `id` under `artifacts`, holds the call's receipt with the requested and reported model.
