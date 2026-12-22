# Preregistration: GST coding evaluation

Committed 2026-12-22, before any model has been run on the test set. Nothing below may change
after the first test-set model call. Any later change is made in a new, dated section headed
"Deviation", with the reason, and the original text stays as written.

Portfolio project on fictional and Xero demo data. Labels are not verified by a registered BAS
or tax agent. Not tax advice.

## 1. Test set

| | |
|---|---|
| File | `data/labels/to_label.csv` |
| Commit | `65f23debe86488445f8611d09ab285eafd9d9229` |
| SHA-256 | `2adafe1d2539503ae789b9a3cdf89ac4f4a14b55e1c48574fe935c95f64ea092` |
| Rows | 302: 152 synthetic (Fictional Floors), 150 Xero Demo Company (AU) line items |

This supersedes commit `427e968` (SHA-256 `df8003aa…a59ef70c`). Commit `65f23de` corrected two
labelling slips before any model was run. FF0070 and FF0076 gained `no_tax_invoice`, so 8 rows now
have their GST held back from 1B (6 before). The 13 demo rows dated Sep 2026 gained
`out_of_period`. No `final_code` changed.

Label sources: `generator_rule` 124 rows, `xero_demo` 125, `ai_review` 53. Six rows are flagged
`uncertain` (5 demo, 1 synthetic), leaving 296 non-uncertain rows (47 of them `ai_review`).

Before every run, the harness checks the file's SHA-256 and refuses to start if it differs.

### What the model sees

Each row is given to the model with the following fields only.

- **Synthetic rows:** `txn_id`, entity, date, payee, description, amount, account,
  `has_tax_invoice` and `supplier_gst_registered`, taken from `data/synthetic/ledger.csv`.
- **Demo rows:** `txn_id`, entity, record type (bank transaction, invoice, bill or credit note),
  date, payee, description, amount, and the existing Xero tax code. The Xero code is what the
  agent is reviewing, and `wrong_code_in_xero` depends on it.

The model never sees `final_code`, `flags`, `reason` or `label_source`, nor the generator's
`intended_codes.csv` (code, category, flags, notes). For synthetic rows the generator's intended
code would give the answer away, so it is withheld.

Entities and BAS periods:

- Fictional Floors: 1 Oct to 31 Dec 2026.
- Demo Company (AU): 1 Oct to 31 Dec 2026.

Both are on Simpler BAS, with amounts GST-inclusive, positive meaning money in and negative money
out.

## 2. Models and run settings

| Provider | Model ID | Runs |
|---|---|---|
| Anthropic | `claude-opus-5-5` | 3 |
| OpenAI | `gpt-6.3-astra` | 3 |
| Google | `gemini-4-carbon` | 3 |

- **Pinned IDs only.** Each model is called by its pinned ID, never a `-latest` alias. The
  harness records the model string the API returns.
- **Temperature 0.** If an API refuses `temperature=0` for a model, the run uses the API default.
  That is recorded and reported, and it is not a deviation.
- **Other settings at default.** Top-p, reasoning or thinking settings and max output stay at
  each API's defaults unless a default stops the full output fitting. Any setting that is changed
  is recorded.
- **Same prompt and tools for every model.** One system prompt, one tool schema, the same rows in
  `to_label.csv` order and the same batch size.
- **Frozen before the first run.** The prompt, tool schema and harness are committed to the repo,
  and their SHA-256 values are added to `logs/criteria_hashes.log`, before the first test-set
  call. Changing any of them afterwards voids every run made before the change.
- **Read-only tools.** Tools give read access to the rows only. No tool writes to Xero, and no
  tool computes BAS figures.
- **Model output, per row:** `txn_id`, `amount` (echoed), `code` (a Xero tax type), `abstain`
  (true or false), `business_use_pct` (0–100 or null), `flags` (from the list in section 3.4)
  and `reason`.

## 3. Metrics

Every metric is reported per run, as the mean over the 3 valid runs per model, and as the min and
max across them. Every metric is also broken down by `label_source`, with `ai_review` (53 rows)
reported separately from `generator_rule` and `xero_demo` (section 4).

### 3.1 Code accuracy

- **Per row:** predicted `code` equals `final_code`. Computed on the 296 non-uncertain rows. A row
  the model abstained on or left out counts as wrong here, and is also counted in 3.3.
- **Per GST category**, mapped from `final_code` (non-uncertain rows only):

  | Category | Codes |
  |---|---|
  | Taxable sale | OUTPUT |
  | Taxable purchase | INPUT |
  | Capital purchase | CAPEXINPUT |
  | GST-free sale | EXEMPTOUTPUT, EXEMPTEXPORT |
  | GST-free purchase | EXEMPTEXPENSES |
  | Input-taxed | INPUTTAXED |
  | BAS excluded | BASEXCLUDED |

- **Reference baseline**, computed from labels with no model: copying the existing Xero code is
  correct on 131 of 145 non-uncertain demo rows (90.3%). It has no synthetic equivalent, because
  synthetic rows carry no code.

### 3.2 BAS dollar error (G1, 1A, 1B)

BAS figures are always computed in code by one deterministic function, never by a model. The same
function computes the label BAS (from `final_code`, `business_use_pct` and `flags`) and the model
BAS (from the model's own `code`, `business_use_pct` and `flags`). Each entity's Oct–Dec 2026 BAS
is computed separately.

Rows included, where A is the row's GST-inclusive amount and the row's entity is the BAS entity:

- Rows flagged `out_of_period` are left out.
- Rows flagged `possible_duplicate` are left out. The flag marks the second copy, so each
  duplicated transaction is counted once.

The figures:

- **G1** (GST-inclusive) = sum of A over OUTPUT, EXEMPTOUTPUT and EXEMPTEXPORT rows, plus
  INPUTTAXED rows with A > 0. Credit notes are negative A, so they reduce G1.
- **1A** = sum of A / 11 over OUTPUT rows.
- **1B** = sum of (−A) / 11 × p / 100 over INPUT and CAPEXINPUT rows. p is `business_use_pct`, or
  100 if blank. Rows flagged `no_tax_invoice` are left out. Supplier refunds are positive A, so
  they reduce 1B.
- EXEMPTEXPENSES, BASEXCLUDED and INPUTTAXED rows with A ≤ 0 add nothing.

In the model BAS, rows the model abstained on take their label values, standing in for human
review. Rows the model left out entirely also take their label values, and are reported as
missing.

Reported per entity and per label:

- signed error, model − label, in $;
- absolute error in $;
- relative error, |model − label| / |label|.

### 3.3 Abstention

- **On the 6 uncertain rows:** abstaining is correct. The result is reported as k of 6.
- **On the other 296 rows:** the abstention rate, reported overall and by `label_source`.

### 3.4 Flags

The model may use these flags: `possible_duplicate`, `no_tax_invoice`, `private_use`,
`wrong_code_in_xero`, `out_of_period`, `no_abn_withholding`, `uncertain`.

- **Scored:** precision and recall over all 302 rows for `possible_duplicate`, `no_tax_invoice`,
  `private_use` and `wrong_code_in_xero`, each separately and micro-averaged.
- **Label counts:** 8, 8, 7 and 5 respectively.
- **Reported but not part of a hypothesis:** `out_of_period` (19 rows) and `no_abn_withholding`
  (1 row).

### 3.5 Made-up items

A made-up item is any of:

- an output `txn_id` that is not in the input;
- an echoed `amount` that differs from the input amount by more than $0.005;
- a `code` that is not one of the 11 tax types in the org's tax-rate list (snapshot 2026-12-21);
- a flag outside the list in 3.4.

Each type is counted per run. If a row is in the input but missing from the output, it counts as
missing, not as a made-up item.

### 3.6 Consistency, failures, cost, time

- **Consistency:** the share of the 302 rows where all 3 runs give the same `code` and the same
  `abstain` value.
- **Tool-call failures:** per run, calls with malformed arguments, unknown tools or schema
  violations. API transport errors are counted separately (section 6).
- **Cost:** input and output tokens × the provider's list price on the run date, with the price
  recorded. Reported per full run (both entity quarters) and per entity quarter, split by row
  count.
- **Time:** wall-clock time per full run and per entity quarter.

## 4. ai_review rows

All of section 3 is reported separately for the 53 `ai_review` rows and for the other 249 rows
(`generator_rule` and `xero_demo`). The `ai_review` labels were AI-reviewed against ATO guidance
and are not verified by a registered BAS agent, so results on them are weaker evidence.

## 5. Hypotheses

The best model is the one with the highest mean code accuracy on the 296 non-uncertain rows (ties
under section 6). H1 to H4 are tested on the best model, and the other models are reported
alongside. Each hypothesis is reported as supported or not supported, with no partial credit.

| | Hypothesis | Supported if |
|---|---|---|
| H1 | Best model codes accurately | mean code accuracy ≥ 90.0% on the 296 non-uncertain rows |
| H2 | ai_review rows are harder | accuracy on non-uncertain `ai_review` rows (47) is at least 15.0 percentage points lower than on non-uncertain `generator_rule` + `xero_demo` rows (249) |
| H3 | 1B is close | relative 1B error < 5.0% for **each** entity's BAS (mean over the 3 runs) |
| H4 | Abstaining helps 1B | with abstention, the summed absolute 1B error over both entities is lower than in a forced-answer arm, **and** the abstention rate on the 296 non-uncertain rows is ≤ 10% |
| H5 | No invented transactions | zero made-up items of any type (3.5) across all 9 runs of all models |

- **Forced-answer arm (H4):** the best model, 3 more runs. The prompt is identical except the
  abstain option is removed, and that variant is also frozen and hashed before the first run. In
  the forced arm, every row is scored as answered.
- **Why H4 has a cap:** the 10% limit on abstention is part of H4 because abstained rows take label
  values (3.2). Without the cap, abstaining on everything would trivially win.
- **H1 baseline:** H1 is read next to the copy-the-Xero-code baseline in 3.1.

## 6. Failed runs, retries, ties

- **Transport errors** (HTTP 429 and 5xx, timeouts): each call is retried up to 3 times with
  exponential backoff. Retries are logged and do not count as tool-call failures.
- **Tool-call failures** by the model: returned to the model as an error message, up to 2 times
  per call. Every failure counts in 3.6 even if a retry succeeds.
- **What makes a run fail:**
  - the harness crashes;
  - the test-set hash check fails;
  - a frozen file (prompt, tools, harness) differs from its logged hash;
  - valid output is missing for more than 5% of rows (more than 15 rows) after retries;
  - the run exceeds 4 hours of wall-clock time.
- **Replacing failed runs:** a failed run is replaced by a new run, at most 2 replacements per
  model. All attempts, failed ones included, are reported with their failure reason. If a model
  still has fewer than 3 valid runs, its metrics use the valid runs it has, and that is stated. A
  model with no valid run is reported as failed and cannot be the best model.
- **Ties for best model:**
  1. Accuracies are compared to one decimal place.
  2. A tie is broken by lower summed absolute 1B error, then by higher consistency, then by lower
     cost per run.
- **No re-running for a better score.** Every valid run counts, and runs are never cherry-picked.

## 7. Integrity

- The SHA-256 of this file is added to `logs/criteria_hashes.log` with the date.
- The repo is pushed to a public GitHub repository, and the push time is recorded in
  `logs/timestamp_proof.md`, so the commit can be shown to predate the model runs.

## Amendment 1 (pre-run), 2026-12-22

Made before any model has been run on the test set. The text above is unchanged. Where this
amendment differs, this amendment applies.

### A1.1 New hypothesis H1b: the agent beats copying the Xero code

The demo rows used here are the 145 non-uncertain ones. On 131 of them the existing Xero code
equals `final_code`: these are the "Xero-correct" rows. On the other 14 it does not: these are the
"Xero-wrong" rows. Three of the 14 have no Xero code.

| | Hypothesis | Supported if (best model, mean over its valid runs) |
|---|---|---|
| H1b | The best model improves on the existing Xero coding | all three hold: (a) code accuracy on the 145 demo rows ≥ 93.3% (the 90.3% copy-Xero baseline + 3.0 points); (b) the model gets `final_code` on at least 7.0 of the 14 Xero-wrong rows; (c) the model gives a different code from `final_code` on at most 3.0 of the 131 Xero-correct rows |

- For (a) and (b), an abstention or missing row counts as not correct, as in 3.1.
- For (c), an abstention is not counted as breaking a correct code: only a different code counts.
  Abstentions on Xero-correct rows still lower (a), and they are reported.
- The best model is chosen as in section 5. H1b adds to H1 and does not replace it.

### A1.2 Confidence in the model output

Each row's output also includes `confidence`, a number from 0 to 1. It is reported descriptively
(calibration plot, and accuracy by confidence band) and is not part of any hypothesis.

## Amendment 2 (pre-run), 2026-12-22

Made before any model has been run on the test set: no test-set row has been sent to any model,
and no generation call has been made with any model listed here. The text above is unchanged.
Where this amendment differs from it or from Amendment 1, this amendment applies.

### A2.1 Models

| Provider | Model ID | Served by | Key | Runs |
|---|---|---|---|---|
| Anthropic | `claude-opus-5-5` | Anthropic Messages API | `ANTHROPIC_API_KEY` | 3 |
| Moonshot AI (open weights) | `moonshotai/kimi-k3.1-pro` | NVIDIA API catalog (build.nvidia.com), `https://integrate.api.nvidia.com/v1` | `NVIDIA_API_KEY` | 3 |
| NVIDIA (open weights) | `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA API catalog, same endpoint | `NVIDIA_API_KEY` | 3 |

`gpt-6.3-astra` and `gemini-4-carbon` are dropped. Their adapters stay in the code but cannot be
selected for a run.

**Why.** The comparison is now one closed frontier model against the two strongest open-weight
models served by NVIDIA's hosted, OpenAI-compatible API, and no longer against other closed
models.

**How the two open models were chosen.** On 2026-12-22 the NVIDIA catalog (`GET /v1/models`, a
metadata request with no generation) listed 33 models. Embedding, retrieval, safety-guard, PII,
translation, video and code-completion models were set aside, which left the general chat
models. The rules were: (1) tool or function calling must be supported; (2) the strongest
available, judged by published agentic and tool-use results and by model size and tier; (3)
two different model families.

- `moonshotai/kimi-k3.1-pro`: the catalog metadata marks `supports_tools: true`. It is the
  flagship ("Pro") tier of the Kimi family. Its published results on agentic and tool-use
  benchmarks are at or near the top among open-weight models: for example, Terminal-Bench 4.1
  59.7% and HLE with tools 70.0%, against 37.0% and 55.3% for GLM-5.3-Flash. Most of these figures
  are the vendor's own.
- `nvidia/nemotron-3-ultra-550b-a55b`: NVIDIA's model page lists function calling as supported.
  The catalog's list entry has no capability fields, so it is silent on this. It is the largest
  open model in the catalog (a 550B-parameter mixture of experts with 55B active per token) and
  the top tier of the Nemotron family, which NVIDIA describes as built for agentic reasoning. The
  same page marks structured output as unsupported. That does not matter here: the agent returns
  its output through a tool call, and the harness checks it in code (section 3.5).
- Considered and not chosen:
  - `z-ai/glm-5.3-flash` and `minimaxai/minimax-m3.1-flash`: "Flash" (smaller) tiers.
    GLM-5.3-Flash trails Kimi K3.1 Pro on the agentic benchmarks where both are scored. It does
    score higher on one tax benchmark (Vals AI Tax Agent Bench: 31.6% vs 24.9%; the test setup is
    not documented as identical). That is recorded here and was outweighed by the size and tier
    rule.
  - `qwen/qwen4-35b-a3b`: tool support is listed, but the model is small (about 3B active
    parameters).
  - `stepfun-ai/step-5-preview`: a preview, not a stable pinned model.
  - `thinkingmachines/inkling-2-mini` and `thinkingmachines/inkling-2-small`: small tiers.
  - `nvidia/nemotron-3.5-super-vl-120b-a12b` and `nvidia/nemotron-3.5-lightning-30b-a3b`:
    smaller than Nemotron 3 Ultra, and from the same family.
- This choice rests on published results and model tier. It is not a verified ranking.

### A2.2 Adapter and settings

- **Adapter.** NVIDIA's endpoint follows OpenAI's Chat Completions format, not the Responses API.
  Both NVIDIA models use one OpenAI-style Chat Completions adapter pointed at NVIDIA's base URL.
  It gets the same system prompt, the same tool definitions (the same JSON Schema, wrapped in the
  Chat Completions `function` format), the same rows and the same batch size as Claude. Tool
  calls, tool results and any reasoning text the endpoint returns are sent back to the model on
  the next turn.
- **Output limit.** `max_tokens` is set to 32000 for both NVIDIA models, because the endpoint
  otherwise applies its own output cap, which may not fit a 20-row submission plus reasoning.
  Claude stays at 16000. Both values are recorded in every run record.
- **Other settings.** Temperature 0, or the API default if 0 is refused (section 2). Reasoning or
  thinking settings stay at the endpoint defaults.

### A2.3 Rate limits (replaces the HTTP 429 part of section 6)

- **429 handling.** On HTTP 429 the harness waits and retries the same call, with no cap on
  retries. It waits as long as the `Retry-After` header says; with no header it backs off for 5,
  10, 20, 40, 80, then 120 seconds, staying at 120.
- **Every wait is recorded** in the run record: time, seconds, how many 429s in a row, and the
  header value.
- **Not failures.** Rate-limit retries do not count as tool-call failures or transport errors.
- **When a rate-limited run fails.** Only when it passes the 4-hour limit of section 6. If a wait
  would carry the run past 4 hours, the run stops there and is a failed run.
- **What the 4 hours cover.** A full run covers both entity quarters in one invocation, so the
  limit applies to the whole run.
- **Other errors.** 5xx errors and timeouts keep the section 6 rule: up to 3 retries with
  exponential backoff.

### A2.4 Cost and time (adds to 3.6)

- **Time.** Time is reported as total wall-clock time and as wall-clock time minus recorded
  rate-limit waits. Rate limits depend on the account, not on the model, so time comparisons
  between models use the second figure.
- **Cost.** NVIDIA's hosted catalog endpoint may carry no per-token list price for the account
  used (trial credits). In that case cost is reported as input and output tokens, plus the price
  actually charged, which may be $0, and the price basis is stated.
- **Ties.** In the section 6 tie-break, "lower cost per run" becomes "lower total tokens per run"
  whenever a model has no per-token price.

### A2.5 Freezing

The NVIDIA adapter, the rate-limit handling and the changed run script are part of the harness.
Their SHA-256 values are logged in `logs/criteria_hashes.log` after they have run on the 10
made-up example rows (`data/examples/`) and before any test-set call. The test-set integrity
check refuses to start until then.

## Amendment 3 (pre-run), 2026-12-22

Made before any model has been run on the test set. The text above is unchanged. Where this
amendment differs from it or from Amendments 1 and 2, this amendment applies.

### A3.1 Kimi K3.1 Pro is replaced by GLM-5.3-Flash

| Provider | Model ID | Served by | Key | Runs |
|---|---|---|---|---|
| Z.ai (open weights) | `z-ai/glm-5.3-flash` | NVIDIA API catalog, `https://integrate.api.nvidia.com/v1` | `NVIDIA_API_KEY` | 3 |

It replaces `moonshotai/kimi-k3.1-pro`. The other two models, `claude-opus-5-5` and
`nvidia/nemotron-3-ultra-550b-a55b`, do not change.

**Why Kimi was dropped.** Kimi did not answer on the NVIDIA endpoint. Every call used the trivial
prompt "Reply with OK."; no task rows and no test-set rows were sent. No HTTP status or response
headers came back from any of the five attempts:

| UTC (2026-12-22), approx. | Call | Result |
|---|---|---|
| 05:40 | model-ID check, non-streaming | no response within the 300 s timeout |
| 05:46 | streaming diagnostic | no response within the 120 s read timeout |
| 05:48 | model-ID check, non-streaming | no response within 301 s |
| 05:58 | non-streaming | no response within 240 s |
| 06:03 | non-streaming, 60 s after the previous call | no response within 240 s |

In the same period, on the same key and endpoint, other models answered at once:
- `nvidia/nemotron-3-ultra-550b-a55b` answered in 0.9 s, and `qwen/qwen4-35b-a3b` in 0.8 s, as a
  diagnostic only;
- Nemotron passed the model-ID check and ran the 10 example rows;
- `claude-opus-5-5` on Anthropic's API also passed.

So the fault was in Kimi's hosting on the endpoint, not the account, the key or the harness.
`logs/model_id_check.json` (committed in 1a479d6) records the model-ID check attempts.

**Why GLM-5.3-Flash.** It is the first alternative considered in A2.1. It comes from a third
model family (Z.ai), distinct from Anthropic and NVIDIA. It also has the highest score among the
candidates on the one tax-specific benchmark found (Vals AI Tax Agent Bench, 31.6%, against 24.9%
for Kimi K3.1 Pro). The other alternatives in A2.1 are smaller, a preview, or from a family
already included.

**Checks it passed before this amendment.** These checks were set by the user before GLM was
run: it must make valid tool calls and get at least 8 of the 10 example rows right, and nothing
would be tuned if it failed.
- Model-ID check, 2026-12-22 08:31 UTC (`logs/model_id_check_z-ai-glm-5-3-flash.json`):
  - it resolves, and returned the model string `z-ai/glm-5.3-flash`;
  - it accepts temperature 0;
  - it passed a tool-call probe: given one trivial `echo` tool, it called it with `{"text": "OK"}`.
- Example run, 10 made-up rows in `data/examples/`, not the test set:
  - 10/10 codes correct, with 0 tool-call failures, 0 made-up items, 0 missing rows and 0
    abstentions;
  - BAS: G1 2860.00, 1A 260.00, 1B 327.50, with 12.18 held back. This matches the hand
    calculation.
  - 28.9 s, 7,628 input and 1,640 output tokens.
- Nothing in the prompt, the tools or the harness was changed for GLM.

### A3.2 What else changes

- **Adapter and settings.** Same as A2.2 for the other NVIDIA model: the Chat Completions
  adapter, temperature 0 and `max_tokens` 32000.
- **Code changed.** Only `scripts/run_agent.py`, where the list of allowed models swaps the Kimi
  ID for the GLM ID. The model-ID check script also gained a tool-call probe; it is not part of
  the frozen harness.
- **Hashes.** Every frozen file's hash is logged again in `logs/criteria_hashes.log` before any
  test-set call.

The rest of Amendment 2 still applies: rate-limit handling (A2.3), cost and time reporting (A2.4)
and freezing (A2.5).
