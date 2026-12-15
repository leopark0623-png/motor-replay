# Motor Replay

[Engineering portfolio](https://github.com/leopark0623-png/engineering-portfolio) · [Download this project](https://github.com/leopark0623-png/motor-replay/archive/refs/heads/main.zip)

**Did the motor miss its start deadline, or did the recorder miss the response?** Motor Replay compares a logged run command with speed feedback. It produces an event ledger in JSON and an optional SVG timeline. It runs offline with the Python standard library.

![Synthetic start and stop with a brief speed excursion before the confirmed start](examples/cycle.svg)

The blue trace is the recorded command. Green dots are synthetic speed samples. Vertical markers show decisions. The brief rise to 940 rpm at 400 ms lasts less than the required dwell. The speed drops to 870 rpm at 450 ms and the timer resets. The next qualifying sequence starts at 500 ms and confirms motion at 600 ms, **400 ms after the command**.

## Run the examples

From this directory with Python 3.10 or newer, run the following commands. Choose a fresh output filename each time to avoid overwriting earlier evidence.

```sh
python3 replay.py examples/cycle.csv --svg my-cycle.svg
python3 -m unittest discover -s tests -v
```

The first command prints JSON. Open the resulting SVG in a browser. Compare the three checked-in runs below, or substitute their CSV paths in the same command.

| Synthetic input | Observations | Result | Evidence |
| --- | --- | --- | --- |
| [Cycle](examples/cycle.csv) | Start at 600 ms and stop at 1400 ms. Both latencies are 400 ms. | Pass · exit 0 | [Plot](examples/cycle.svg) · [Events](examples/cycle.json) |
| [Late response](examples/late.csv) | Start due at 700 ms. Speed first meets the threshold at 700 ms and qualifies at 800 ms. | Fail · exit 1 | [Plot](examples/late.svg) · [Events](examples/late.json) |
| [Missing feedback](examples/gap.csv) | A gap from 400 to 800 ms spans the start deadline. The subsequent stop is confirmed. | Review · exit 3 | [Plot](examples/gap.svg) · [Events](examples/gap.json) |

Malformed input, invalid settings and output collisions return exit 2. A failed or inconclusive replay still emits the full result. To see the effect of timing policy, rerun the late case with a 600 ms start budget.

```sh
python3 replay.py examples/late.csv --start-ms 600
```

The late case then passes exactly at the revised deadline. This sensitivity experiment uses the same samples. An application should establish requirements before evaluating a trace.

## Input contract

One CSV per motor, UTF-8, with the header `time_ms,run,rpm`. The log must contain 2–20,000 rows. Timestamps are strictly increasing nonnegative integers up to 10¹² ms. The run request is 0 or 1. Speed is a finite nonnegative magnitude up to 10⁹ rpm. Command and speed share a clock. Include a stable baseline before the first edge. An initial run level alone carries no start timestamp.

## Design choices

[The replay engine](replay.py) tracks confirmed motion independently from command timing. It processes rows in order. Each command edge receives one outcome, while feedback observations have their own entries.

| Setting | Default | Meaning |
| --- | ---: | --- |
| `--on-rpm` | 900 | Minimum speed to qualify as running |
| `--off-rpm` | 100 | Maximum speed to qualify as stopped |
| `--dwell-ms` | 100 | Required elapsed time in the target band |
| `--max-gap-ms` | 100 | Largest allowed spacing between consecutive samples |
| `--start-ms` | 500 | Start confirmation budget |
| `--stop-ms` | 400 | Stop confirmation budget |

- **Hysteresis and dwell.** The middle band preserves the last confirmed state but resets an unfinished transition. Dwell uses timestamps so a burst of samples cannot accelerate it. Only observations at or after a command count toward its response.
- **Deadlines.** Latency runs from the recorded edge to the first qualifying confirmation sample. The exact deadline is inclusive. A later recovery remains in the ledger alongside the timeout.
- **Missing evidence.** A gap strictly above the spacing limit resets the observer and ends a pending request as unresolved. The [plot generator](timeline.py) leaves those spans disconnected. A reversal at or before the deadline closes the earlier command as unresolved before processing the new sample. Missing baselines, already-satisfied targets, truncated records and traces without edges also require review.
- **Precedence.** A timeout or confirmed mismatch between the observed state and the request fails the run even if another interval needs review. Otherwise all commands must be confirmed with continuous coverage to pass.

## Verification and limits

[25 automated tests](tests/test_replay.py) include a sweep of 61 feedback delays against three deadlines. For a stable step sampled every 10 ms, the independent expected result is `delay + dwell <= budget`. The tests also exercise jitter, chatter, dropout, reversed commands, invalid input, edge timing, gaps, JSON, SVG output and CLI exit codes.

The examples are synthetic. The thresholds are illustrative and the tool has no hardware interface. Sparse samples cannot establish what happened between readings. The SVG joins adjacent observations only as a visual aid. The model cannot distinguish a bad sensor from a mechanical problem, infer a command that was never logged, or establish the physical instant of shaft motion.
