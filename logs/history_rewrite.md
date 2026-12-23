# History rewrite: removal of the Claude co-author trailer

**Date:** 2026-12-23 (UTC). Done after the test-set run was finished, committed and pushed.
The last pre-rewrite head was `6316ffd725700a8d776d37deb69d8961bf318407`.

## What was removed

The trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` was removed from the messages of the 24 commits that carried it.
This was done with `git filter-repo --message-callback`, using the pattern `^Co-Authored-By: Claude...`.
The blank line that came before the trailer was trimmed with it.
Nothing else in any message changed. A check comparing each old message, minus the trailer, with its new message found 0 differences across all 31 commits.

## What did not change

- **File contents.** Every commit has the same tree as before; the final tree is `fd797c1614bae20be8bdb840f57550db865ce3a2` both before and after. Every file's SHA-256 is therefore unchanged.
- **Authors, committers and dates.** Author name and email, committer name and email, and author and committer dates are identical for all 31 commits.
- **PREREGISTRATION.md** was not edited.

## Commit IDs

Changing a message changes the commit ID, so every commit has a new ID.
`logs/commit_id_map.csv` maps each old ID to its new ID; it was generated from filter-repo's `commit-map`.
Every commit ID quoted in PREREGISTRATION.md and in the logs is an old (pre-rewrite) ID and maps through that file:
- `logs/criteria_hashes.log`, `logs/timestamp_proof.md` and PREREGISTRATION.md contain 14 distinct references. All 14 map.
- The run records and results contain no commit IDs.

## Hash verification after the rewrite

- All 52 SHA-256 entries in `logs/criteria_hashes.log` match the file as it was at the logged commit (the old ID, mapped to the new one).
- The latest entry for each of the 17 files matches the current working tree.
- `verify_for_test_run()` passes.

## Evidence saved before the rewrite

- `logs/pre_rewrite_commits.txt`: every commit as it was before the rewrite (ID, author, author and committer dates, full message).
- `logs/pre_rewrite_push_events.json`: `gh api repos/abubakrdanish/bas-ready-agent/events`. GitHub returned only 4 PushEvents, the earliest at 2026-12-22T00:36:22Z. The public events feed does not include every push.
- `logs/pre_rewrite_repo_activity.json`: `gh api repos/abubakrdanish/bas-ready-agent/activity`. This was saved as well because it lists all 16 ref updates on master (the branch creation and 15 pushes), each with old and new commit IDs and a GitHub timestamp. For example:
  - the preregistration and harness commits were pushed starting at branch creation, 2026-12-22T00:36:01Z;
  - harness v3 hashes were pushed at 08:32:22Z;
  - the orchestrator and scorer were pushed at 08:37:28Z, before the first test-set run.
- A local backup bundle of the full pre-rewrite history: `../bas-ready-agent-backup.bundle`. It is not pushed.

Since the rewrite, the proof that the preregistration and frozen files were in place before the runs rests on four things:
- GitHub's timestamps in the two saved files above, which name the old commit IDs;
- `logs/commit_id_map.csv`, which links each old ID to its new one;
- unchanged trees and SHA-256 values;
- the backup bundle.

Commit dates on their own are set by the committer and prove nothing.

## Going forward

`.claude/settings.json` now sets `includeCoAuthoredBy: false` and `attribution.commit: ""`, so new commits carry no trailer.
