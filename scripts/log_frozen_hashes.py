"""Append the SHA-256 of every frozen evaluation file to logs/criteria_hashes.log.

    .venv/bin/python scripts/log_frozen_hashes.py "<label>"

Run after committing the files (the log records HEAD) and before any test-set run. Refuses if a
frozen file has uncommitted changes, so every logged hash matches a commit.
"""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.agent.integrity import FROZEN, LOG, current_hashes  # noqa: E402
from app.agent.schema import ROOT  # noqa: E402


def main() -> int:
    label = sys.argv[1] if len(sys.argv) > 1 else "frozen files"
    dirty = subprocess.run(["git", "status", "--porcelain", "--", *FROZEN], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.strip()
    if dirty:
        raise SystemExit(f"commit these first:\n{dirty}")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.strip()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [f"{now}  sha256={h}  {p}  commit={commit}  ({label})"
             for p, h in current_hashes().items()]
    with LOG.open("a") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
