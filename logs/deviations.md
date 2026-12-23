# Deviations from the preregistration

PREREGISTRATION.md and its Amendments 1–3 are not edited. Each deviation below is dated, has a
reason, and is reported next to the preregistered result.

## D1 — 2026-12-22: one extra Claude main attempt to replace runs lost to a billing failure

**What happened.** `claude-opus-5-5` main arm, under `logs/test_runs/claude-opus-5-5/main/`:

| Attempt | Status | Cause | Input tokens | Output tokens | Est. cost |
|---|---|---|---|---|---|
| 1 | valid | — | 251,252 | 54,909 | $2.10 |
| 2 | valid | — | 237,442 | 52,984 | $2.01 |
| 3 | failed | Anthropic API returned HTTP 400 "Your credit balance is too low" during the Demo Company (AU) quarter; Fictional Floors had finished | 118,026 (Fictional Floors only; the harness crashed before writing the Demo record) | 26,761 | $1.01 |
| 4 | failed | same billing error on the first call | 0 | 0 | $0.00 |
| 5 | failed | same billing error on the first call | 0 | 0 | $0.00 |

Costs use Anthropic's list price of $4 / $20 per million input / output tokens.

**Why it is a deviation.** Section 6 allows at most 2 replacement runs per model. Attempts 4 and
5 used both of them, but no model produced any output in either: the account had no credit. The
orchestrator (`scripts/run_test_set.py`) went straight on to the next attempt after an account
error. It now records such a failure and starts no further attempt.

**What changes.** After the account is topped up, one extra Claude main attempt is allowed as a
replacement for a billing failure. Its `attempt.json` is marked `"deviation": "D1"`.
- Nothing else changes: the prompt, the tools, the harness, the labels and the thresholds are as
  frozen.
- No attempt is dropped; every one of them is reported.
- If the extra attempt also fails for any reason, nothing more is added.

**How results are reported.** Both ways, side by side:
1. **As preregistered:** Claude on its 2 valid runs. This version picks the best model and gives
   the hypothesis verdicts of record.
2. **With D1:** Claude on 3 runs, the extra attempt included, with the best model and the
   verdicts recomputed. This version is labelled as a deviation.

**Order and forced-answer arm** (updated 2026-12-22, at the user's instruction, before any
forced run):
1. GLM's main runs finish.
2. Nemotron's 3 main runs.
3. Claude's extra main attempt (D1).
4. The main runs are scored, and the best model is picked by the preregistered rule (section 5
   and section 6 ties, A2.4). That pick uses the preregistered analysis, in which Claude has its
   2 valid runs and the D1 attempt is left out.
5. The forced-answer arm (3 runs, section 5) runs on the best model only. Claude's forced arm
   runs only if Claude is that model.

Account errors are not retried in either arm.

## Note N1 (2026-12-23): Nemotron attempt 3 failed because the Mac slept

Not a deviation: the preregistered replacement rule handled it. Recorded here because the cause was the machine, not the model.

- Nemotron main attempt 3 started 2026-12-22 12:20:19 UTC. After 779 s of awake time (monotonic clock), the Mac entered `Clamshell Sleep` on battery at 12:24 UTC (`pmset -g log`). `caffeinate -dimsu` was running but cannot stop lid-closed sleep on battery.
- The Mac woke at 21:40 UTC. The run's 4-hour limit is measured in wall-clock time from run start, so the next backoff wait failed with "exceeded 4-hour limit". Attempt 3 was recorded as failed, with its Fictional Floors partial output saved.
- Attempt 4 (the first preregistered replacement) started at 21:40 UTC. It was also interrupted by sleep, but it finished valid. Its recorded `wall_seconds` count awake time only.
- Nemotron's preregistered set is attempts 1, 2 and 4. Nothing was changed in the code, prompt or rules.

## Note N2 (2026-12-23): GLM forced attempts 1–2 failed on machine sleep and network loss

Not a deviation: the preregistered replacement rule handled it.

- Forced attempt 1 started 2026-12-23 00:33:49 UTC. The Mac slept while the run was in progress, and the run failed at 06:40 UTC with "exceeded 4-hour limit". It had about 684 s of awake time, and only its Fictional Floors partial output was saved.
- Forced attempt 2 started at 06:40 UTC. The Mac was going in and out of sleep then (`pmset -g log`). After about 317 s of awake time the TLS handshake to NVIDIA timed out (`httpx.ConnectTimeout`), the transport retries ran out, and run_agent exited with no records. stderr.txt is saved.
- Forced attempts 3, 4 and 5 (08:12–10:14 UTC, Mac on AC power with the lid open) were all valid. These three are the forced arm.
- Nothing was changed in the code, prompt or rules.
