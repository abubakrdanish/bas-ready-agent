"""bas-ready-agent: FastAPI skeleton (Day 1)."""
import os

from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

app = FastAPI(title="bas-ready-agent", version="0.0.1")


@app.get("/health")
def health() -> dict:
    # Report only whether credentials are configured, never their values.
    return {
        "status": "ok",
        "xero_credentials_configured": bool(
            os.getenv("XERO_CLIENT_ID") and os.getenv("XERO_CLIENT_SECRET")
        ),
    }
