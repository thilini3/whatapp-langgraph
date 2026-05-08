# Holocron — SRE WhatsApp Router (Google ADK)

A WhatsApp chat agent that sits between the WhatsApp bridge and an upstream
SRE tool with multiple specialist agents exposed over the
[Model Context Protocol][mcp]. It is built on the
[Google Agent Development Kit][adk] (ADK), with a `whatsapp-web.js` bridge
for the chat surface.

[adk]: https://adk.dev/get-started/python/
[mcp]: https://modelcontextprotocol.io/

Typical flow:

- User sends a WhatsApp message.
- This ADK project decides which upstream SRE specialist should handle it.
- It calls the relevant MCP tool or agent.
- It compresses the result into a short, mobile-friendly reply for WhatsApp.

Replies come back as plain text only: short, scannable, and suitable for a
phone screen.

## Architecture

```
WhatsApp mobile
      │
      ▼
WhatsApp Web ──Puppeteer──▶  bridge/whatsapp_bridge.js   (Node, port 3000)
                                      │ POST /chat
                                      ▼
                       agent/app.py  (FastAPI, port 8000)
                                      │
                                      ▼
                       agent/runner.py  (ADK Runner + Sessions)
                                      │
                                      ▼
                       agent/agent.py  (ADK router agent)
                                      │
                       ┌──────────────┴──────────────┐
                       ▼                             ▼
            Model (Gemini / OpenRouter)   MCPToolset (streamable HTTP)
                                                     │
                                                     ▼
                                      Upstream SRE MCP server
                                      (multiple specialist agents/tools)
```

Conversation memory is keyed on the WhatsApp chat id. Each user gets their
own ADK session, kept in memory until the agent restarts.

## Prerequisites

- Python 3.10+ (3.12/3.13 recommended; 3.14 also works)
- Node.js 18+
- A running SRE MCP server reachable at `MCP_SRE_URL`
- Either an OpenRouter API key or a Google AI Studio key

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
make install
make install-bridge

cp .env.example .env
# edit .env
# at minimum set OPENROUTER_API_KEY (or GOOGLE_API_KEY)
# and point MCP_SRE_URL at your upstream SRE MCP server

# terminal 1
make run-agent

# terminal 2
make run-bridge
```

### Smoke test without WhatsApp

```bash
curl -s http://localhost:8000/health | jq
curl -s -X POST http://localhost:8000/chat \
  -H 'content-type: application/json' \
  -d '{"session_id":"demo","message":"Check the latest production alerts","sender_name":"me"}' | jq
```

## Configuration

All settings live in `.env` (see `.env.example`).

| Key | Default | Purpose |
| --- | --- | --- |
| `MODEL_PROVIDER` | `openrouter` | `openrouter` (LiteLLM) or `gemini` (Google AI Studio) |
| `OPENROUTER_API_KEY` | — | Required when `MODEL_PROVIDER=openrouter`. |
| `OPENROUTER_MODEL` | `google/gemini-2.5-flash` | Any OpenRouter model id. |
| `GOOGLE_API_KEY` | — | Required when `MODEL_PROVIDER=gemini`. |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Gemini model id. |
| `LLM_TEMPERATURE` | `0.4` | Sampling temperature. |
| `LLM_MAX_TOKENS` | `512` | Output cap. |
| `MCP_SRE_URL` | `http://0.0.0.0:8008/mcp` | Streamable-HTTP endpoint for the upstream SRE tool. |
| `MCP_TIMEOUT_SECONDS` | `30` | Per-call MCP timeout. |
| `ADK_APP_NAME` | `holocron-sre-router-agent` | ADK app name used for session scoping. |
| `AGENT_HOST` / `AGENT_PORT` | `0.0.0.0` / `8000` | FastAPI bind address. |
| `LOG_LEVEL` | `INFO` | structlog level. |
| `PYTHON_AGENT_URL` | `http://localhost:8000/chat` | Where the Node bridge POSTs. |
| `BRIDGE_PORT` | `3000` | Node bridge HTTP port. |
| `WHATSAPP_WHITELIST` | empty | Comma-separated allowed numbers. |

## Project layout

```
holocron/
├── agent/
│   ├── app.py            # FastAPI app: /chat and /health
│   ├── agent.py          # ADK router agent + upstream SRE MCPToolset
│   ├── runner.py         # ADK Runner + per-chat sessions
│   ├── config.py         # pydantic-settings
│   └── logging_conf.py   # structlog JSON logging
├── bridge/
│   ├── whatsapp_bridge.js
│   └── package.json
├── tests/
├── Makefile
├── pyproject.toml
├── requirements.txt
└── .env.example
```

## How tool use works

On startup, `agent/agent.py` builds an `MCPToolset` pointed at
`MCP_SRE_URL` over the streamable-HTTP transport. ADK lists the tools the
server exposes, generates JSON schemas for them, and binds them to the
router agent.

At inference time the model decides which tool or specialist agent to call.
ADK executes the call and feeds the result back into the same turn until
the model produces a final WhatsApp-friendly text response.

The number of tool calls per turn is logged as
`agent_tool_calls{count=...}` so you can see whether a given reply was
grounded in upstream tool data or not.

## Design intent

This project is intended to be the intermediate layer you described:

1. Accept a user message from the bridge.
2. Route it to the most relevant upstream SRE specialist.
3. Receive the specialist response.
4. Rewrite that response for a mobile WhatsApp user.
5. Return it to the bridge unchanged except for final formatting.

## Tests

```bash
make test
```

Tests stub out the ADK runner so they run offline and do not require a real
MCP server or model API.

## Operational notes

- Group chats and status updates are filtered out in the bridge.
- Media messages are ignored by default.
- Any unhandled backend error returns HTTP 200 with a short fallback reply so the bridge always has something to send.
- The system prompt forbids fabricating incidents, metrics, logs, trace ids, deployments, or root causes.
- Structured JSON logs include `request_id`, `session_id`, `latency_ms`, `reply_len`, and `agent_tool_calls`.

## Security

- Never commit `.env` or `bridge/.wwebjs_auth/`.
- `bridge/.wwebjs_auth/` is your logged-in WhatsApp session and should be treated like a password.
- Port 8000 should only be reachable by trusted callers.

## License

MIT
