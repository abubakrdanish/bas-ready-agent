# bas-ready-agent

An AI agent that codes a quarter's transactions for GST and drafts the three Simpler BAS figures
(G1, 1A, 1B). It was tested against a preregistered test set on three models.

> **Draft for review by a registered BAS agent.** Not tax advice. Every figure this project produces
> is a draft for a registered BAS agent to review before anything is lodged.
>
> Not affiliated with, or endorsed by, Xero or MYOB. Fictional Floors is a made-up business. Demo
> Company (AU) is Xero's public demo data, read with read-only access.

![Review screen: coded transactions and the draft BAS](docs/screenshots/1-review.png)

## Results

The test set has 302 rows from two businesses: Fictional Floors (152 rows) and Demo Company (AU)
(150 rows). Accuracy is measured on the 296 rows not marked uncertain. Figures are means over valid
main runs, with min–max in brackets. All metrics, thresholds and the best-model rule were fixed in
[PREREGISTRATION.md](PREREGISTRATION.md) before the first test-set run.

| | GLM-5.3-Flash (best) | Claude Opus 5.5 | Nemotron 3 Ultra |
|---|---|---|---|
| Valid runs | 3 | 2 (3 with D1) | 3 |
| Code accuracy, 296 rows | **99.1%** (98.6–99.7) | 97.3% (97.0–97.6) | 97.3% (96.6–98.0) |
| Demo Company accuracy (copying Xero's codes: 90.3%) | 98.9% | 97.6% | 97.9% |
| Wrong Xero codes fixed (of 14) | 13.7 | 13.5 | 13.7 |
| Correct Xero codes broken (of 131) | 0 | 0 | 1.7 |
| Summed 1B error, both businesses | $258.94 | $279.29 | $388.45 |
| Abstained ("check with your accountant") | 0.5% | 1.0% | 0.3% |
| Flag precision / recall | 53.1% / 88.1% | 63.4% / 92.9% | 39.1% / 95.2% |
| Made-up items per run | 0 | 0 | 0.3 (one item in one run) |
| Same answer across runs | 97.4% | 98.3% | 94.7% |
| Tokens per run | 395k | 298k | 1.21M |
| Cost per run | $0 (NVIDIA free trial) | $2.06 | $0 (NVIDIA free trial) |
| Time per run | 45 min | 7 min | 28 min |

| Hypothesis | Verdict | Numbers |
|---|---|---|
| H1: best model codes ≥ 90% correctly | Supported | 99.1% |
| H1b: beats copying Xero's codes on the demo data | Supported | 98.9% vs 90.3%; fixes 13.7 of 14 wrong codes, breaks 0 of 131 correct ones |
| H2: AI-reviewed hard rows are ≥ 15 points harder | **Not supported** | 99.3% on hard rows vs 99.1% on the rest |
| H3: 1B within 5% for each business | Supported | 2.78% (Fictional Floors), 0.33% (Demo Company) |
| H4: allowing "not sure" beats forcing an answer | Supported | 1B error $258.94 with abstention vs $291.26 forced; abstention 0.45% |
| H5: no made-up items in any run | **Not supported** | 1 (Nemotron, one run) |

The verdicts are the same whether or not Claude's extra D1 run is included (see [Deviations](#deviations)).
The full report, with per-category accuracy, per-flag scores and every attempt including failed
ones, is in [results/test_set/REPORT.md](results/test_set/REPORT.md).

### Key findings

1. **All three models cleared the 90% bar, and the cheapest one won.** GLM-5.3-Flash, an open
   model run on NVIDIA's free trial, coded 99.1% of rows correctly. Claude Opus 5.5 and Nemotron 3
   Ultra each coded 97.3% correctly.
2. **The agents did better than trusting the existing bookkeeping.** On Xero's demo company,
   keeping the codes already in Xero scores 90.3%. The agents scored 97.6–98.9% and fixed about 13.5
   of the 14 wrong codes. GLM and Claude changed none of the 131 correct codes; Nemotron changed
   1.7 per run on average.
3. **The BAS drafts were close, and saying "not sure" helped.** GST credits (1B) were within 5% for
   both businesses. However, every model overstated Fictional Floors' 1B by about $250 (2.7–3.0%)
   in every run. That error is consistent and a reviewer should look for it. When the model was
   forced to answer every row, the 1B error rose from $259 to $291.
4. **It is not ready to run unattended.** Many flags were false alarms: only 39–63% of flags were
   correct.
   - In one run, Nemotron returned a wrong amount for one transaction, which counts as a made-up
     item, so H5 fails.
   - In every run, Claude coded export sales as domestic GST-free sales (exploratory finding).
   - The "hard" rows were not harder for the models. See the caveat below.

### Caveat: the 53 AI-reviewed hard rows

The labels come from three sources:

- 124 synthetic rows were labelled by the generator's own rules.
- 125 demo rows use the demo company's existing Xero code.
- **53 hard rows were labelled by an AI review against ATO guidance.**

None of the labels was verified by a registered BAS agent. Six of the 53 hard rows are marked
uncertain and are left out of accuracy, leaving 47 scored rows.

Because AI review set these labels, a high score on them may partly measure agreement between AI
systems rather than correctness. That may be why H2 failed. Read results on these rows as
agreement with an AI reviewer, not as verified accuracy.

## Demo

A small web page replays the saved test-set runs. It makes no model calls and never contacts Xero.
You can:

- pick a business, a model and a run;
- read each row's code, confidence, reason and flags. Rows the model abstained on are highlighted
  as "Check with your accountant";
- click G1, 1A or 1B to see the rows behind that figure;
- compare the three models on the Scorecard tab.

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.demo:app --port 8000
# open http://localhost:8000
```

The demo needs no API keys and no `.env`. It reads `logs/test_runs/`, `data/labels/to_label.csv` and
`results/test_set/metrics.json` from the repository. It recomputes the rows behind each BAS figure
with the same rules as `app/agent/bas.py`, and refuses to show a run whose recomputed totals differ
from the saved ones.

| | |
|---|---|
| ![1B drill-down with flagged rows](docs/screenshots/2-bas-drilldown.png) | ![Rows to check with your accountant](docs/screenshots/3-check-with-accountant.png) |
| ![Scorecard](docs/screenshots/4-scorecard.png) | |

## How it works

`app/agent/` reads one business's quarter from frozen files, never from live Xero. Rows are sent to
the model in batches of 20. For each row the model returns one of:

- a tax code, a confidence from 0 to 1, a short reason and any flags;
- an abstention, shown as "check with your accountant".

The model works through tool calls against a frozen GST rulebook (`docs/gst-rules.md`) and the
organisation's tax-code list (`data/tax_codes.json`).

G1, 1A and 1B are then computed in code (`app/agent/bas.py`), never by the model:

- `business_use_pct` is applied to GST credits;
- GST on rows flagged `no_tax_invoice` is held back from 1B;
- rows flagged `possible_duplicate` are counted once;
- rows flagged `out_of_period` are left out;
- rows the model abstained on are left out and listed for review.

The models:

- `claude-opus-5-5`, through Anthropic's Messages API, at the API's default temperature because it
  rejects temperature 0;
- `z-ai/glm-5.3-flash` and `nvidia/nemotron-3-ultra-550b-a55b`, through NVIDIA's OpenAI-compatible
  API catalog, at temperature 0.

The adapters use raw `httpx` (`app/agent/providers.py`). HTTP 429 is retried with backoff and no
retry cap, and every wait is recorded. A run fails only if it passes its 4-hour limit. The OpenAI
Responses and Gemini adapters are kept in the code but are not in the run path (Amendment 2).

**Integrity.** These files are frozen:

- the prompts, tool definitions and harness;
- the rulebook and the tax-code list;
- the test set.

Their SHA-256 values are logged in `logs/criteria_hashes.log`. `run_agent.py --test-set` refuses to
start if any of them differs from its logged hash.

## How to reproduce

Re-scoring the saved runs needs no keys:

    .venv/bin/python scripts/score_test_set.py     # -> results/test_set/metrics.json and REPORT.md
    .venv/bin/python -m pytest -q tests            # offline tests, no model calls

Re-running the models needs `ANTHROPIC_API_KEY` and `NVIDIA_API_KEY` in `.env`. Never commit `.env`.

    .venv/bin/python scripts/check_model_ids.py                       # one small call per model
    .venv/bin/python scripts/run_test_set.py --model z-ai/glm-5.3-flash
    .venv/bin/python scripts/run_test_set.py --model claude-opus-5-5
    .venv/bin/python scripts/run_test_set.py --model nvidia/nemotron-3-ultra-550b-a55b
    .venv/bin/python scripts/run_test_set.py --model <best model> --forced   # H4 forced arm

`run_test_set.py` runs each model until it has 3 valid main runs, allowing up to 2 failed attempts.
Each run covers both businesses. Every attempt is saved, including failed ones: raw outputs,
stdout and stderr go to `logs/test_runs/<model>/<arm>/attempt<N>/`. The script stops at once on a
billing or quota error.

Test-set run costs: Claude Opus 5.5 cost about $2 per run, about $7.20 across all its attempts. The
NVIDIA-hosted models ran on a free trial key, where token use is recorded but nothing is charged.
Runs are long; keep the computer awake and on power. See note N1 under Deviations.

## Deviations

Everything is recorded in [logs/deviations.md](logs/deviations.md). PREREGISTRATION.md itself is
unchanged after the runs began.

- **D1, one extra Claude main run.** A billing error (Anthropic credit ran out) caused Claude
  attempts 3–5 to fail, using up both preregistered replacements. One extra run was allowed. The
  preregistered results above use Claude's 2 valid runs. Results with the extra run are reported
  alongside and change no verdict and not the best model.
- **Run order.** The best model was picked from the main runs. Only that model, GLM-5.3-Flash, got
  the H4 forced arm.
- **N1 and N2, machine sleep (not deviations).** Three attempts failed because the Mac slept mid-run
  or lost its network on waking:
  - Nemotron main attempt 3;
  - GLM forced attempts 1 and 2.

  The preregistered replacement rule covered them, and nothing else changed.
- **Claude's temperature.** Claude ran at the API's default temperature, because it rejects
  temperature 0.
- **Amendments 1–3** were made before any test-set run and are hashed:
  - A1 added H1b and the confidence field;
  - A2 changed the model line-up and added rate-limit handling;
  - A3 replaced Kimi, which gave no response, with GLM-5.3-Flash.
- **History rewrite.** On 2026-12-23 a commit-message trailer was removed from past commits. File
  contents and hashes are unchanged, and old commit IDs map to new ones in
  `logs/commit_id_map.csv`. See [logs/history_rewrite.md](logs/history_rewrite.md).

## Data and setup details

`data/labels/to_label.csv` holds the 302 labelled rows. `label_source` says where each label came
from: `generator_rule`, `xero_demo` or `ai_review` (see the caveat above).

The demo-company data was read from Xero through a read-only PKCE login and saved as a snapshot,
so Xero's 28-day demo reset can't change the test set:

    cp .env.example .env    # set XERO_CLIENT_ID (PKCE app, no secret). Never commit .env.
    .venv/bin/python -m app.xero_auth login        # connect only Demo Company (AU); redirect http://localhost:8080/callback
    .venv/bin/python scripts/snapshot_demo.py      # full data -> data/demo_snapshot/<date>/ (gitignored)
    .venv/bin/python scripts/demo_data_check.py    # summary -> docs/demo-data-check.md
    .venv/bin/python scripts/make_synthetic_ledger.py
    .venv/bin/python scripts/make_label_set.py     # refuses to overwrite once labels exist
    .venv/bin/python scripts/check_labels.py

Only read scopes are requested, so Xero refuses writes. Tokens are kept in `.xero_tokens.json`
(gitignored, mode 600). `app/xero_api.py` implements only GET. `scripts/run_xero_mcp.py` starts
Xero's MCP server for Claude Code, and `.claude/settings.json` denies its write tools.

`app/main.py` is the original API: `GET /health`, and `POST /agent/review`, which reads example
files in `data/examples/` only. The 10 made-up example rows are not in the test set.
