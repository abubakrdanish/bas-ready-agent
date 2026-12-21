"""Start Xero's official MCP server with a fresh PKCE access token as its bearer token.

Used by .mcp.json (Claude Code) and by scripts/demo_data_check.py. Refreshes the token first;
the token goes only into the child process environment, never to stdout.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.xero_auth import get_access_token  # noqa: E402

MCP_PACKAGE = "@xeroapi/xero-mcp-server@0.0.18"

if __name__ == "__main__":
    env = {k: v for k, v in os.environ.items()
           if k not in ("XERO_CLIENT_ID", "XERO_CLIENT_SECRET")}  # force bearer-token mode
    env["XERO_CLIENT_BEARER_TOKEN"] = get_access_token()
    os.execvpe("npx", ["npx", "-y", MCP_PACKAGE], env)
