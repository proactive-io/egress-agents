# Egress as a Service — example agents

Two dockerized agents that run with **zero credentials in their runtime**, by
routing every LLM call through [Proactive Egress](https://proactive.io/egress/)
(`egress.proactive.io`). Your provider keys live in the egress vault; your
agents hold a short-lived, scoped token and nothing else.

```
┌──────────────┐   short-lived token    ┌──────────────┐
│ token-service│ ─────────────────────▶ │  your agents │
│ (master key) │                        │  (no keys!)  │
└──────────────┘                        └──────┬───────┘
                                               │ Bearer <token>
                                               ▼
                                     ┌───────────────────┐     ┌────────────┐
                                     │ egress.proactive.io│ ──▶ │ api.openai │
                                     │  verifies identity │     │ api.anthropic
                                     │  injects YOUR keys │     │ openrouter │
                                     └───────────────────┘     └────────────┘
```

Included:

| Directory | What it shows |
|---|---|
| `token-service/` | The **only** component that holds a tenant credential. Mints short-lived agent tokens — via the hosted token exchange (`/v1/token`) or by signing locally with your registered Ed25519 key. |
| `agents/openai/` | A Hermes-style agent: any **OpenAI-compatible SDK** pointed at egress with `base_url` + the token as `api_key`. |
| `agents/claude-code/` | A **Claude Code** agent: the Claude Agent SDK pointed at egress with `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`. |

## Prerequisites

1. An early-access egress tenant (tenant id + master key) — request one from
   the [developer console](https://developers.proactive.io).
2. At least one provider configured for your tenant (your OpenAI / Anthropic /
   OpenRouter key vaulted, with a default per API shape).
3. Docker + Docker Compose.

## Quickstart

```bash
cp .env.example .env      # fill in EGRESS_TENANT_ID + EGRESS_MASTER_KEY
docker compose up --build
```

Then talk to your keyless agents:

```bash
# Hermes-style OpenAI-SDK agent
curl -s localhost:8001/chat -H 'content-type: application/json' \
  -d '{"message": "Say hello in five words."}'

# Claude Code agent
curl -s localhost:8002/chat -H 'content-type: application/json' \
  -d '{"message": "Say hello in five words."}'
```

Or run the smoke test:

```bash
./scripts/smoke.sh
```

## How it works

### 1. Only the token service holds a credential

`token-service` holds your tenant **master key** (or your Ed25519 private
key). The agent containers get neither — check their env in
`docker-compose.yml`. At startup (and on expiry) each agent asks the token
service for a fresh token scoped to `llm`:

```
GET http://token-service:8000/token?sub=user-42&agent_id=demo
→ { "access_token": "eyJ…", "expires_in": 3600 }
```

Two minting modes (set `TOKEN_MODE` in `.env`):

- `exchange` (default): the token service calls
  `POST {EGRESS_BASE_URL}/v1/token` with the master key; egress signs the
  token with your tenant's hosted key.
- `local`: the token service signs the JWT itself with your Ed25519 private
  key (`iss: tenant:<your-tenant>`, `aud: proactive-egress`). Register the
  public half with your tenant first. The master key never needs to exist at
  runtime at all.

### 2. The OpenAI-SDK agent (Hermes-style)

Exactly two lines differ from talking to OpenAI directly:

```python
client = OpenAI(
    base_url=f"{EGRESS_BASE_URL}/v1",   # ← egress, not api.openai.com
    api_key=token,                       # ← scoped token, not a provider key
)
client.chat.completions.create(model=MODEL, messages=[...])
```

This is the same wiring Proactive's own Hermes runtime uses — any framework
that speaks the OpenAI chat-completions API works identically.

### 3. The Claude Code agent

The Claude Agent SDK (which bundles the Claude Code CLI) is pointed at egress
through its standard environment variables — no code changes to the SDK loop:

```python
options = ClaudeAgentOptions(
    env={
        "ANTHROPIC_BASE_URL": EGRESS_BASE_URL,   # CLI appends /v1/messages
        "ANTHROPIC_AUTH_TOKEN": token,            # sent as Authorization: Bearer
    },
    ...
)
```

The stock Anthropic SDK works the same way
(`Anthropic(base_url=EGRESS_BASE_URL, api_key=token)` — egress accepts the
token via `x-api-key` too).

### 4. Provider routing

Which upstream serves a request is your **tenant's** configuration, not the
agent's code: each API shape (`chat`, `messages`) has a default provider, and
a request can pin one explicitly with the `X-Egress-Provider` header (see
`EGRESS_PROVIDER` in `.env.example`). Keys are attached at the egress wall,
per request; responses stream back byte-for-byte.

## Configuration

All knobs live in `.env` (see `.env.example`):

| Variable | Used by | Meaning |
|---|---|---|
| `EGRESS_BASE_URL` | all | Egress endpoint (default `https://egress.proactive.io`) |
| `EGRESS_TENANT_ID` | token-service | Your tenant id |
| `EGRESS_MASTER_KEY` | token-service | Master key (`exchange` mode) — never give this to an agent |
| `TOKEN_MODE` | token-service | `exchange` (hosted) or `local` (sign with your own key) |
| `EGRESS_SIGNING_KID` / `EGRESS_PRIVATE_KEY_FILE` | token-service | `local` mode: the registered kid + Ed25519 private key PEM |
| `OPENAI_AGENT_MODEL` | openai agent | Model id your default `chat` provider understands |
| `CLAUDE_AGENT_MODEL` | claude-code agent | Model id your default `messages` provider understands |
| `EGRESS_PROVIDER` | agents | Optional `X-Egress-Provider` pin (e.g. `openrouter`) |

## Security notes

- Agent containers receive **no** `EGRESS_MASTER_KEY`, no provider keys, and
  no long-lived secrets — inspect `docker-compose.yml` to confirm.
- Tokens are scoped (`llm` only here) and expire within an hour; agents
  refresh from the token service, which is the trust boundary you host.
- There is no egress API that returns a stored provider key to any caller.
  A fully compromised agent container can spend your budget until you revoke
  it — and that's all it can do. Budgets are per-tenant, per-day.

## Beyond LLM calls: user OAuth connections

The same wall handles your users' OAuth accounts: search the provider
catalog (`GET /v1/oauth/catalog?q=hubspot` — 200+ providers), register your
OAuth client for one (`PUT /v1/tenant/oauth-apps/{provider}` with the master
key), then start connects for your users
(`POST /v1/oauth/connect/{provider}/start` → send them to the returned
`authorize_url`). Egress runs the callback, stores and refreshes the tokens,
and injects the live access token into your agents' calls — no token ever
enters your runtime. See the
[developer guide](https://proactive.io/egress/docs/#oauth) for the full flow.

---

Built against the Proactive Egress early-access API. Docs:
[proactive.io/egress/docs](https://proactive.io/egress/docs/).
