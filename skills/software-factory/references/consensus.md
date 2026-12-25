# Independent reports on one question

Use this workflow when the request or your chosen delivery route calls for more than one opinion on a design, a diagnosis or another decision. `factory consensus` gives the same question to separate read-only sessions, by default one GPT and one Claude, and returns every report in full. You are the coordinator. Read the reports, and if they settle the question, recommend. If they don't, narrow the field and ask new participants.

The participants never see each other's reports, because a model that reads another's answer can give way to it. In one saved run, two models opened with opposite designs, then one accepted the other's without giving a reason. Two honest reports that disagree tell you more.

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

Every participant receives the text of `--task` unchanged. Give it the outcome the caller needs, the observed facts, the constraints already decided, where to find the evidence and the decision you need. Leave out your own leaning and what anyone else concluded. Start with an open question, unless the caller has already limited the options, because a list hides the ones you didn't think of.

For a consequential design, first investigate and resolve open caller preferences, following the [design choice guidance](engineering.md#consequential-design-choices). Put the caller's answers in the task as constraints.

The driver gives each participant read access to the target checkout, so use this workflow only where sending the task to those harnesses is in scope. Some checks need capabilities that a read-only session lacks. Supply a neutral reproduction artifact before starting, or expect the reports to name the missing observation. Each harness's read and isolation guarantees apply, and the native host determines filesystem isolation. Factory tells each participant not to look for other sessions or run directories.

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

Read each report to the end before you form a view. The JSON result has the full text of each one under `reports`, with its viewpoint, harness and model, and `path`, when present, names a Markdown copy. Compare the reasons and evidence rather than counting votes, since models often share blind spots. When reports differ on a fact, check it yourself.

Tell the caller what each report concluded, where they disagree and which option you recommend. Name the evidence that decided it, the strongest alternative and what would change your mind. Mark any idea that is yours and appears in no report. The caller, or whoever the caller delegated to, makes the decision. To implement an accepted design, start a separate change workflow within the user's authorization.

## Narrow the field and ask again

If the reports leave more than one good option, start a new run. Its participants are new sessions that know nothing about the last one. Keep only the options still worth choosing, including a better one that a report brought up. Make them concrete enough to compare, such as mockups or sample output, and save them where every participant can open them. Give them neutral names, and don't say which one is current, which one you prefer or that an earlier round happened.

Repeat until one option clearly holds up. If a fresh round leaves the same finalists level, another won't separate them, so recommend one and say it was close. When only taste or priorities separate them, give the caller the [choice](engineering.md#consequential-design-choices). When a missing observation separates them, get it or name it, because more opinions can't replace it.

## Status and recovery

Participants work at the same time and can take as long as they need, so keep the coordinator running while you wait. Exit 0 and the status `complete` mean that every report arrived. They say nothing about whether the reports agree. Exit 2 means `pending` or `blocked`. The result then lists the unfinished reports under `missing` and still shows the finished ones. Wait for all of them before you recommend.

If a provider fails, fix the failure and run `resume` on the original source. It keeps the finished reports and runs only the missing ones. A live process in an ambiguous state blocks another dispatch. `status` and `resume` compare the source with its original digest. If the workspace has changed, the reports are historical evidence and you need a new run.

Earlier versions of Factory continued each run into a discussion. For such a run, the result shows the two opening reports, which were written independently, and `earlier_discussion` lists the turns that followed. Resuming one runs only a missing opening.

Each report's directory, named after its `id` under `artifacts`, holds the call's receipt with the requested and reported model.
