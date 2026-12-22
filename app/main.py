"""bas-ready-agent API."""
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

load_dotenv()

app = FastAPI(title="bas-ready-agent", version="0.1.0")
ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "data" / "examples"


@app.get("/health")
def health() -> dict:
    # Report only whether credentials are configured, never their values.
    return {
        "status": "ok",
        "xero_credentials_configured": bool(
            os.getenv("XERO_CLIENT_ID") and os.getenv("XERO_CLIENT_SECRET")
        ),
        "anthropic_key_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
        "nvidia_key_configured": bool(os.getenv("NVIDIA_API_KEY")),
    }


class ReviewRequest(BaseModel):
    input: str = Field("example_quarter.csv", description="a CSV file name in data/examples/")
    entity: str = "Example Tiling Co"
    period_start: date = date(2026, 10, 1)
    period_end: date = date(2026, 12, 31)
    provider: str = "anthropic"
    model: str = "claude-opus-5-5"
    allow_abstain: bool = True


@app.post("/agent/review")
def review(req: ReviewRequest) -> dict:
    """Code one quarter from a frozen example file and return per-row results plus BAS totals
    computed in code. The test set is not reachable from the API."""
    from app.agent.providers import make_provider
    from app.agent.quarter import load_input_csv
    from app.agent.runner import run_quarter

    path = (EXAMPLES / req.input).resolve()
    if path.parent != EXAMPLES.resolve() or path.suffix != ".csv" or not path.exists():
        raise HTTPException(400, "input must be an existing .csv file in data/examples/")
    try:
        q = load_input_csv(path, req.entity, req.period_start, req.period_end)
        provider = make_provider(req.provider, req.model)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400 if isinstance(e, ValueError) else 503, str(e)) from e
    run = run_quarter(q, provider, allow_abstain=req.allow_abstain)
    run.pop("batches")  # raw transcripts stay out of the API response
    return run
