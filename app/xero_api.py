"""Minimal read-only Xero Accounting API client. Only GET is implemented, on purpose."""
from __future__ import annotations

import time

import httpx

from app.xero_auth import connections, get_access_token

BASE = "https://api.xero.com/api.xro/2.0"


class XeroReadOnly:
    def __init__(self, expected_tenant: str = "Demo Company (AU)"):
        conns = connections()
        match = [c for c in conns if c.get("tenantName") == expected_tenant]
        if not match:
            raise SystemExit(f"Tenant {expected_tenant!r} not connected; got "
                             f"{[c.get('tenantName') for c in conns]}")
        self.tenant_name = expected_tenant
        self.tenant_id = match[0]["tenantId"]
        self.calls = 0

    def get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(5):
            r = httpx.get(f"{BASE}/{path}", params=params, timeout=60, headers={
                "Authorization": f"Bearer {get_access_token()}",
                "Xero-tenant-id": self.tenant_id,
                "Accept": "application/json",
            })
            self.calls += 1
            if r.status_code == 429:  # rate limit: 60 calls/min per tenant
                time.sleep(int(r.headers.get("Retry-After", "5")) + 1)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"rate-limited repeatedly on {path}")

    def paged(self, path: str, key: str, params: dict | None = None) -> list[dict]:
        """Paged list endpoints return full records (line items included), 100 per page."""
        out, page = [], 1
        while True:
            batch = self.get(path, {**(params or {}), "page": page}).get(key, [])
            out += batch
            if len(batch) < 100:
                return out
            page += 1
