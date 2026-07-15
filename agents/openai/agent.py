"""A Hermes-style agent: any OpenAI-compatible SDK, zero keys in the runtime.

The only difference from talking to OpenAI directly is the client
constructor — base_url points at egress and api_key is a short-lived scoped
token fetched from the token service. This is the same wiring Proactive's
Hermes runtime uses (an OpenAI-shape provider with base_url = egress /v1).

Inspect this container's environment: there is no provider key anywhere.
"""

from __future__ import annotations

import os
import time

import httpx
from fastapi import FastAPI, HTTPException
from openai import OpenAI
from pydantic import BaseModel

EGRESS_BASE_URL = os.environ.get("EGRESS_BASE_URL", "https://egress.proactive.io").rstrip("/")
TOKEN_SERVICE_URL = os.environ.get("TOKEN_SERVICE_URL", "http://token-service:8000").rstrip("/")
MODEL = os.environ.get("OPENAI_AGENT_MODEL", "gpt-5.4-mini")
# Optional pin: which of your tenant's configured providers serves this call.
# Unset = your tenant's default provider for the chat shape.
EGRESS_PROVIDER = os.environ.get("EGRESS_PROVIDER", "")
END_USER = os.environ.get("END_USER", "demo-user")
AGENT_ID = os.environ.get("AGENT_ID", "openai-demo")

SYSTEM_PROMPT = "You are a concise demo agent running with zero credentials in your runtime."

app = FastAPI(title="egress-example-openai-agent")

_token: str = ""
_token_expires_at: float = 0.0


def _fresh_token() -> str:
    """Fetch (and cache) a scoped token from the token service. Refreshes a
    minute before expiry — the agent never holds anything long-lived."""
    global _token, _token_expires_at
    if _token and time.time() < _token_expires_at - 60:
        return _token
    r = httpx.get(
        f"{TOKEN_SERVICE_URL}/token",
        params={"sub": END_USER, "agent_id": AGENT_ID, "scope": "llm"},
        timeout=15.0,
    )
    r.raise_for_status()
    body = r.json()
    _token = body["access_token"]
    _token_expires_at = time.time() + float(body["expires_in"])
    return _token


def _client() -> OpenAI:
    headers = {"X-Egress-Provider": EGRESS_PROVIDER} if EGRESS_PROVIDER else None
    return OpenAI(
        base_url=f"{EGRESS_BASE_URL}/v1",  # ← egress, not api.openai.com
        api_key=_fresh_token(),  # ← scoped token, not a provider key
        default_headers=headers,
    )


class ChatRequest(BaseModel):
    message: str


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "model": MODEL}


@app.post("/chat")
def chat(req: ChatRequest) -> dict[str, str]:
    try:
        completion = _client().chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": req.message},
            ],
        )
    except Exception as e:  # surface egress/provider errors to the caller
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"reply": completion.choices[0].message.content or "", "model": completion.model}
