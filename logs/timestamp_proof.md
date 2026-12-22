# Timestamp proof: preregistration pushed before any model run

Repository: https://github.com/abubakrdanish/bas-ready-agent (public)

| What | Value |
|---|---|
| Commit pushed | `531d33d150e2fa49aa2b549e23f54def35cb292e` (contains `PREREGISTRATION.md` from `5863926` and its hash log) |
| `PREREGISTRATION.md` SHA-256 | `00e9415f0a567eee192adefda94cb86423aa70ed488228d63ca84774e53456c0` |
| Test set (`data/labels/to_label.csv` at `65f23de`) SHA-256 | `2adafe1d2539503ae789b9a3cdf89ac4f4a14b55e1c48574fe935c95f64ea092` |
| Repo created (GitHub `created_at`) | 2026-12-22T00:35:56Z |
| Push time (GitHub `pushed_at`) | 2026-12-22T00:36:01Z |
| Push time (GitHub repository activity, `branch_creation` of `refs/heads/master` at `531d33d`) | 2026-12-22T00:36:01Z |
| Local clock around the push (UTC) | 2026-12-22T00:35:56Z to 2026-12-22T00:36:02Z |

The GitHub times are set by GitHub's servers, not by the local clock, so they can't be backdated.
To check them:

    gh api repos/abubakrdanish/bas-ready-agent/activity --jq '.[] | select(.after=="531d33d150e2fa49aa2b549e23f54def35cb292e")'
    git show 65f23de:data/labels/to_label.csv | shasum -a 256
    git show 5863926:PREREGISTRATION.md | shasum -a 256

No model had been run on the test set at the time of this push.
