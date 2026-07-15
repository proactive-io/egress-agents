"""Token service — the ONLY component in this stack that holds a credential.

Mints short-lived, scoped egress tokens for the agent containers. Two modes:

  TOKEN_MODE=exchange  (default)
      Calls POST {EGRESS_BASE_URL}/v1/token with the tenant master key;
      egress signs the token with the tenant's hosted key.

  TOKEN_MODE=local
      Signs the JWT locally with your Ed25519 private key. The public half
      must be registered with your tenant (kid = EGRESS_SIGNING_KID). No
      master key needed at runtime.

In production this logic lives in YOUR backend — anywhere you already
authenticate your end users. The point is architectural: agents ask a trusted
service for a token; they never see the credential that minted it.
"""

from __future__ import annotations

import os
import time

import httpx
import jwt
from fastapi import FastAPI, HTTPException

EGRESS_BASE_URL = os.environ.get("EGRESS_BASE_URL", "https://egress.proactive.io").rstrip("/")
TENANT_ID = os.environ.get("EGRESS_TENANT_ID", "")
MASTER_KEY = os.environ.get("EGRESS_MASTER_KEY", "")
TOKEN_MODE = os.environ.get("TOKEN_MODE", "exchange")
SIGNING_KID = os.environ.get("EGRESS_SIGNING_KID", "")
PRIVATE_KEY_FILE = os.environ.get("EGRESS_PRIVATE_KEY_FILE", "")
TOKEN_TTL_SECONDS = int(os.environ.get("TOKEN_TTL_SECONDS", "3600"))

AUDIENCE = "proactive-egress"

app = FastAPI(title="egress-example-token-service")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "mode": TOKEN_MODE}


@app.get("/token")
async def token(sub: str = "demo-user", agent_id: str = "demo-agent", scope: str = "llm") -> dict:
    """Mint a token for one end user + agent. In a real deployment, derive
    `sub` from YOUR authenticated session — never let the agent choose it."""
    if TOKEN_MODE == "local":
        return _sign_local(sub=sub, agent_id=agent_id, scope=scope)
    return await _exchange(sub=sub, agent_id=agent_id, scope=scope)


async def _exchange(*, sub: str, agent_id: str, scope: str) -> dict:
    if not MASTER_KEY:
        raise HTTPException(status_code=503, detail="EGRESS_MASTER_KEY is not set")
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            f"{EGRESS_BASE_URL}/v1/token",
            headers={"Authorization": f"Bearer {MASTER_KEY}"},
            json={
                "sub": sub,
                "agent_id": agent_id,
                "scope": scope,
                "ttl_seconds": TOKEN_TTL_SECONDS,
            },
        )
    if r.status_code != 200:
        raise HTTPException(
            status_code=502, detail={"egress_status": r.status_code, "egress_body": r.text}
        )
    body = r.json()
    return {"access_token": body["access_token"], "expires_in": body["expires_in"]}


def _sign_local(*, sub: str, agent_id: str, scope: str) -> dict:
    if not (TENANT_ID and SIGNING_KID and PRIVATE_KEY_FILE):
        raise HTTPException(
            status_code=503,
            detail="local mode needs EGRESS_TENANT_ID, EGRESS_SIGNING_KID, EGRESS_PRIVATE_KEY_FILE",
        )
    try:
        with open(PRIVATE_KEY_FILE, encoding="utf-8") as f:
            private_pem = f.read()
    except OSError as e:
        raise HTTPException(status_code=503, detail=f"cannot read private key: {e}") from e
    now = int(time.time())
    payload = {
        "iss": f"tenant:{TENANT_ID}",
        "aud": AUDIENCE,
        "sub": sub,
        "agent_id": agent_id,
        "scope": scope,
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    token = jwt.encode(payload, private_pem, algorithm="EdDSA", headers={"kid": SIGNING_KID})
    return {"access_token": token, "expires_in": TOKEN_TTL_SECONDS}
