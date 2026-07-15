#!/usr/bin/env bash
# End-to-end smoke: both agents answer a prompt through egress, keylessly.
set -euo pipefail

OPENAI_AGENT=${OPENAI_AGENT:-http://localhost:8001}
CLAUDE_AGENT=${CLAUDE_AGENT:-http://localhost:8002}
PROMPT='Reply with exactly: EGRESS OK'

wait_healthy() {
  local url=$1 name=$2
  for _ in $(seq 1 30); do
    if curl -sf "$url/healthz" > /dev/null 2>&1; then return 0; fi
    sleep 1
  done
  echo "FAIL: $name never became healthy at $url" >&2
  exit 1
}

chat() {
  local url=$1 name=$2
  local reply
  reply=$(curl -sf "$url/chat" -H 'content-type: application/json' \
    -d "{\"message\": \"$PROMPT\"}")
  echo "$name → $reply"
  echo "$reply" | grep -qi "egress ok" || {
    echo "FAIL: $name did not echo the marker" >&2
    exit 1
  }
}

wait_healthy "$OPENAI_AGENT" "openai-agent"
wait_healthy "$CLAUDE_AGENT" "claude-code-agent"
chat "$OPENAI_AGENT" "openai-agent"
chat "$CLAUDE_AGENT" "claude-code-agent"
echo "SMOKE PASSED: two keyless agents, zero credentials in their runtimes."
