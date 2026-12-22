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
