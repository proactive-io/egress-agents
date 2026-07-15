"""A Claude Code agent: the Claude Agent SDK, zero keys in the runtime.

The Claude Agent SDK (which bundles the Claude Code CLI) is pointed at egress
entirely through its standard environment variables:

    ANTHROPIC_BASE_URL   — egress instead of api.anthropic.com
                           (the CLI appends /v1/messages itself)
    ANTHROPIC_AUTH_TOKEN — the short-lived scoped token, sent as
                           Authorization: Bearer

No ANTHROPIC_API_KEY exists anywhere in this container. The agentic loop —
turns, streaming, token counting — is unchanged; egress proxies the Anthropic
wire format byte-for-byte and attaches YOUR vaulted key at the wall.
"""

from __future__ import annotations

import os
import time

import httpx
from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, TextBlock, query
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

EGRESS_BASE_URL = os.environ.get("EGRESS_BASE_URL", "https://egress.proactive.io").rstrip("/")
TOKEN_SERVICE_URL = os.environ.get("TOKEN_SERVICE_URL", "http://token-service:8000").rstrip("/")
MODEL = os.environ.get("CLAUDE_AGENT_MODEL", "claude-sonnet-4-6")
# Claude Code makes internal helper calls on a small/fast model; pin it to
# something your tenant's messages provider serves (default: same model).
SMALL_FAST_MODEL = os.environ.get("CLAUDE_SMALL_FAST_MODEL", MODEL)
END_USER = os.environ.get("END_USER", "demo-user")
AGENT_ID = os.environ.get("AGENT_ID", "claude-code-demo")

SYSTEM_PROMPT = "You are a concise demo agent running with zero credentials in your runtime."

app = FastAPI(title="egress-example-claude-code-agent")

_token: str = ""
_token_expires_at: float = 0.0


def _fresh_token() -> str:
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


def _options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=SYSTEM_PROMPT,
        max_turns=1,
        allowed_tools=[],
        env={
            "ANTHROPIC_BASE_URL": EGRESS_BASE_URL,
            "ANTHROPIC_AUTH_TOKEN": _fresh_token(),
            "ANTHROPIC_SMALL_FAST_MODEL": SMALL_FAST_MODEL,
            "DISABLE_TELEMETRY": "1",
            "DISABLE_ERROR_REPORTING": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        },
    )


class ChatRequest(BaseModel):
    message: str


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "model": MODEL}


@app.post("/chat")
async def chat(req: ChatRequest) -> dict[str, str]:
    parts: list[str] = []
    try:
        async for message in query(prompt=req.message, options=_options()):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        parts.append(block.text)
    except Exception as e:  # surface egress/provider errors to the caller
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"reply": "\n".join(parts).strip(), "model": MODEL}
