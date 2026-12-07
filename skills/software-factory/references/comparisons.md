# Replay a caller before and after a change

For a refactor, freeze a [local contract and baseline](local.md#choose-the-baseline) before editing. Identify what an existing caller can observe. Capture representative inputs from the supported versions, including a previously rejected input when rejection is part of the contract. Keep one checkout at the accepted revision and make the structural change in another. Migrate internal callers together, and keep published interfaces that external callers still use.

When the operation has a deterministic result, prepare one driver that calls the public entry point in its working directory. The driver checks expected side effects or errors, writes the observable result to stdout, and exits successfully only when the operation finishes. Use identical inputs, dependencies and configuration. Keep the driver and read-only fixtures outside both checkouts. Reset mutable state between calls if the operation writes data. The command you supply runs in both directories with your account's permissions.

`factory compare` runs a command in two checkouts. To compare the usage text customers see after reorganizing Factory's CLI registration, run this from a directory containing two Factory checkouts:

```sh
factory compare --before original --after refactored -- ./factory --help
```

`MATCH` means every process exited successfully and produced the same stdout bytes. The JSON report gives each sample's size and digest. Different output or a nonzero exit stops the comparison with exit 1. If a command cannot start or a sample exceeds its deadline, Factory reports `BLOCKED` with the affected checkout and exits 2. Both reports keep the completed samples. Inspect the first difference through the same caller. A legitimately different result needs a decision about the public contract. For interactive programs, images, services or expected failures, have the driver exercise the relevant boundary and check the result it records. Empty stdout can match even when the work is wrong.

For a performance comparison, pass `--trials 6` before `--` to run six pairs, alternating the first checkout. The report includes each wall time and each side's minimum, median and maximum in milliseconds. Each interval runs from command startup to command exit. Factory cleans up its process group before reading output. To bound each supervised sample, pass `--timeout SECONDS` before `--`. Choose a workload that waits for the user-visible result and does the same completed work on both sides. Repeated runs can warm caches or change external state. Match those conditions and inspect the samples before attributing a change to the implementation. For a live service or an existing project benchmark, follow the [diagnostics procedure](diagnostics.md) to measure at the relevant boundary.

Before handing off the refactor, run the project's other contract checks. Name the caller that benefited from the simpler structure and any contract the replay did not exercise.
