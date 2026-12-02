# Coordinate a multi-stage change

Use a plan when part of a project can proceed independently and another part needs a specific result first. In an exporter migration, one engineer can capture files from the released exporter while another updates the reader, and switching the writer needs evidence from both. A one-branch fix with several checks fits a single [local contract](local.md).

## Describe the work

A plan is a JSON list of items. Give each item a unique `id` and a `task` that names an observable result, and list its immediate prerequisites in `needs`. Save the file outside every checkout the plan will inspect. Editing a tracked or unignored plan inside a checkout can invalidate its evidence.

```json
[
  {"id": "corpus", "task": "Capture representative exports produced by the released CLI"},
  {"id": "reader", "task": "Make the reader accept both supported file formats"},
  {"id": "writer", "needs": ["corpus", "reader"], "task": "Switch the writer and round-trip old and new exports through the updated reader"}
]
```

From the directory containing the saved file, run:

```sh
factory plan migration.json
```

The first report lists `corpus` and `reader` in `next` and shows `writer` as `WAITING`. For a planning request, hand back the file, the proposed evidence for each stage and the decisions still open.

## Carry an item through verification

1. Pick an eligible item and give one owner its task, worktree, acceptance checks and authorized stopping point. Give each concurrent writer a separate worktree. The coordinator owns edits to the plan. Inspecting the plan neither assigns an owner nor starts work.
2. Start a [local evidence run](local.md) in that worktree, passing the item's exact `task` text to `factory start --task`. Each item gets its own run. Add the returned run ID to the item's `run` field and keep the worktree for later status checks. For an item with prerequisites, also save an `inputs` object that maps each immediate prerequisite's ID to its verified `subject` from the current plan report. For `writer`, record both `corpus` and `reader`.
3. Exercise the surface the next stage depends on. For `corpus`, record the release and exercise its actual exporter. For `reader`, open a file of each supported format. If the unknown is a live stall, capture a trace during the stall and compare it with a healthy run. If two implementations could work, isolate the decision in a small prototype and measure the difference. Carry the observation into the next owner's brief.
4. Inspect the plan after each result. `READY` marks unstarted work whose prerequisites have verified, and a satisfied item is `VERIFIED`. For an eligible item marked `ATTENTION`, read its `reason` when present. When it reports an evidence status, find the check or review that needs attention:

   ```sh
   factory status RUN_ID
   ```

   The `complete` boolean says whether the whole plan has verified. An inspection can exit successfully while work is pending.

## Resume and check the combined result

Give the next coordinator the plan's path, the state directory the runs used, the item owners, and each branch or PR. Reinspect the plan and compare each eligible item with work already in flight before assigning it. A change to an upstream checkout can make its evidence stale and put dependent items back into `WAITING`. Unrelated branches can proceed.

A dependency records the required order of evidence. The integration owner still has to bring the verified inputs together. If the reader changes after the writer passed in a separate checkout, verify the reader again first. Once the prerequisites verify, `writer` shows `ATTENTION`, because its recorded reader `subject` is outdated. Integrate the changed reader into the writer checkout, start a fresh writer run, and update `run` and `inputs` together. Repeat the round trip against the changed reader. Refresh evidence for any external inputs the workspace fingerprint cannot see. Before handing off a PR, confirm its head and [delivery checks](delivery.md) at the forge. Stop at the endpoint the user requested.
