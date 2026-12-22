# bas-ready-agent

FastAPI skeleton plus a read-only connection to Xero through Xero's official MCP server.

## Setup

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp .env.example .env    # set XERO_CLIENT_ID (PKCE app, no secret). Never commit .env.
    .venv/bin/uvicorn app.main:app --reload    # GET /health

## Xero login (PKCE, read-only)

The Xero app's redirect URI must be `http://localhost:8080/callback`.

    .venv/bin/python -m app.xero_auth login    # browser opens; connect only Demo Company (AU)
    .venv/bin/python -m app.xero_auth status   # token expiry and connected orgs

Tokens are stored in `.xero_tokens.json` (gitignored, mode 600) and refreshed automatically.
Only read scopes are requested, so Xero refuses writes.

## Scripts

    .venv/bin/python scripts/demo_data_check.py   # summary -> docs/demo-data-check.md
    .venv/bin/python scripts/snapshot_demo.py     # full data -> data/demo_snapshot/<date>/
    .venv/bin/python scripts/make_synthetic_ledger.py  # fictional ledger -> data/synthetic/
    .venv/bin/python scripts/make_label_set.py    # synthetic + demo sample -> data/labels/to_label.csv
    .venv/bin/python scripts/check_labels.py      # validate final_code against the org's tax rates

`data/labels/to_label.csv` holds the reviewed labels (302 rows). `label_source` says where each
label came from: `generator_rule` (synthetic rows labelled by the generator's rules), `xero_demo`
(the demo company's own Xero code) or `ai_review`. Hard cases (53 rows) were AI-reviewed against ATO
guidance and are reported separately; not verified by a registered BAS agent.
`make_label_set.py` refuses to overwrite the file once it holds labels.

The snapshot holds every bank transaction, invoice, bill, credit note and manual journal with
line items, tax codes, dates, contacts and amounts (plus tax rates and a manifest). Manual journals
need the `accounting.manualjournals.read` scope: if your token predates it, log in again.
Run the snapshot before `demo_data_check.py`, which reads credit notes and journals from it. It is gitignored. Later work reads from
the snapshot instead of live Xero, so the demo company's 28-day reset can't change the test set.
`app/xero_api.py` is the client both use; it implements only GET.

`scripts/run_xero_mcp.py` starts `@xeroapi/xero-mcp-server` with a fresh access token as its
bearer token. `.mcp.json` uses it for Claude Code, and `.claude/settings.json` denies the
server's create/update/delete/approve/revert tools.

## GST coding agent (Week 2)

`app/agent/` reads one business's quarter from frozen files (never live Xero). For each row it asks
one model for a tax code, a 0–1 confidence, a short reason and flags, or an abstention. G1, 1A and 1B
are then computed in code (`app/agent/bas.py`), never by the model:

- `business_use_pct` is applied;
- GST on `no_tax_invoice` rows is held back from 1B;
- `possible_duplicate` rows are counted once;
- `out_of_period` rows are excluded.

    .venv/bin/python scripts/check_model_ids.py   # one trivial call per preregistered model ID
    .venv/bin/python scripts/run_agent.py --input data/examples/example_quarter.csv --entity "Example Tiling Co"
    .venv/bin/python -m pytest -q tests           # offline tests, no model calls
    # API: POST /agent/review (example files in data/examples/ only)

`data/examples/example_quarter.csv` holds 10 made-up rows, which are not in the test set. My expected
answers are in `expected.csv`, which the model never sees.

The prompts, tool definitions, harness, rulebook and tax-code list are frozen. Their SHA-256 values
are in `logs/criteria_hashes.log` (`scripts/log_frozen_hashes.py`). A test-set run
(`run_agent.py --test-set`) refuses to start if any of them, or the test set, differs from its
logged hash. Models (PREREGISTRATION Amendments 2 and 3): `claude-opus-5-5` via Anthropic, and
`z-ai/glm-5.3-flash` (Amendment 3, replacing Kimi K3.1 Pro) and
`nvidia/nemotron-3-ultra-550b-a55b` via NVIDIA's OpenAI-compatible
API catalog (`NVIDIA_API_KEY`). `run_agent.py --model <id>` picks the provider from the model ID;
repeat `--entity` to run both quarters as one run under one 4-hour limit. HTTP 429 is retried with
backoff and no retry cap, and every wait is recorded. The OpenAI Responses and Gemini adapters are
kept in the code but are not in the run path. The harness hashes are logged after the example
runs, so until then the test-set integrity check fails by design.
