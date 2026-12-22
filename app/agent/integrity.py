"""SHA-256 checks for the frozen evaluation files (PREREGISTRATION.md sections 1, 2 and 6).

FROZEN lists every file whose content can change a model's answers or the scoring: the prompts,
the tool definitions, the agent harness and the rulebook and tax codes embedded in the prompt.
scripts/log_frozen_hashes.py appends their hashes to logs/criteria_hashes.log; before a test-set
run, verify_for_test_run() refuses to start if the test set or any frozen file differs from the
latest logged hash.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app.agent.schema import ROOT

TEST_SET_SHA256 = "2adafe1d2539503ae789b9a3cdf89ac4f4a14b55e1c48574fe935c95f64ea092"
LOG = ROOT / "logs" / "criteria_hashes.log"
FROZEN = [
    "app/agent/prompts/system.md",
    "app/agent/prompts/system_forced.md",
    "app/agent/tools.json",
    "app/agent/tools_forced.json",
    "app/agent/__init__.py",
    "app/agent/schema.py",
    "app/agent/quarter.py",
    "app/agent/tools.py",
    "app/agent/providers.py",
    "app/agent/runner.py",
    "app/agent/bas.py",
    "app/agent/integrity.py",
    "scripts/run_agent.py",
    "docs/gst-rules.md",
    "data/tax_codes.json",
    "data/synthetic/ledger.csv",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_hashes() -> dict[str, str]:
    return {p: sha256(ROOT / p) for p in FROZEN}


def logged_hashes() -> dict[str, str]:
    """Latest logged hash per file. Log lines look like: '<utc>  sha256=<hex>  <path>  ...'."""
    out: dict[str, str] = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            m = re.match(r"\S+\s+sha256=([0-9a-f]{64})\s+(\S+)", line)
            if m:
                out[m.group(2)] = m.group(1)
    return out


def verify_for_test_run() -> dict[str, str]:
    problems = []
    if sha256(ROOT / "data" / "labels" / "to_label.csv") != TEST_SET_SHA256:
        problems.append("data/labels/to_label.csv does not match the preregistered SHA-256")
    logged, now = logged_hashes(), current_hashes()
    for p, h in now.items():
        if p not in logged:
            problems.append(f"{p} has no hash in logs/criteria_hashes.log")
        elif logged[p] != h:
            problems.append(f"{p} differs from its logged hash")
    if problems:
        raise RuntimeError("integrity check failed:\n  " + "\n  ".join(problems))
    return now
