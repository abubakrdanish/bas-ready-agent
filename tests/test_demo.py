"""The demo replays saved runs only: every saved valid run must load and reproduce its saved BAS."""
from fastapi.testclient import TestClient

from app.demo import app

client = TestClient(app)


def test_every_saved_run_replays_with_matching_bas():
    opts = client.get("/api/options").json()
    n = 0
    for m in opts["models"]:
        assert m["runs"], m["id"]
        for run in m["runs"]:
            for e in opts["entities"]:
                r = client.get("/api/run", params={"model": m["id"], "entity": e["id"],
                                                   "attempt": run["attempt"]})
                assert r.status_code == 200, r.text  # 500 if recomputed totals differ from saved
                j = r.json()
                assert j["rows"] and all(x["txn_id"] for x in j["rows"])
                n += 1
    assert n == 18  # 3 models x 3 valid main runs x 2 businesses


def test_scorecard_and_bad_input():
    s = client.get("/api/scorecard").json()
    assert s["best_model"] == "z-ai/glm-5.3-flash" and len(s["models"]) == 3
    assert client.get("/api/run", params={"model": "x", "entity": "fictional-floors"}).status_code == 400
    assert client.get("/").status_code == 200
