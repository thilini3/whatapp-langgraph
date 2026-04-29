# Holocron — Elastic APM WhatsApp Agent (Google ADK)

A WhatsApp chat agent that investigates **Elastic APM** traces in plain
English. Built on the [Google Agent Development Kit][adk] (ADK) and the
[Model Context Protocol][mcp], with a `whatsapp-web.js` bridge for the
chat surface.

[adk]: https://adk.dev/get-started/python/
[mcp]: https://modelcontextprotocol.io/

Ask things like:

- "List the services we are monitoring."
- "Top 3 slowest services in the last 24 hours."
- "Show recent errors for opbeans-go."
- "What's the p95 latency of the checkout transaction in production?"

Replies come back as **mobile-friendly plain text** — no markdown, no
formatting that WhatsApp can't render — short, scannable, and grounded in
real APM data via the MCP server.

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
                       agent/agent.py  (ADK LlmAgent)
                                      │
                       ┌──────────────┴──────────────┐
                       ▼                             ▼
            Model (Gemini / OpenRouter)   MCPToolset (streamable HTTP)
                                                     │
                                                     ▼
                                       Elastic APM MCP server
                                       (http://0.0.0.0:8008/mcp)
```

Conversation memory is keyed on the WhatsApp chat id — each user gets
their own ADK session, kept in memory until the agent restarts.

## Prerequisites

- Python 3.10+ (3.12/3.13 recommended; 3.14 also works)
- Node.js 18+
- A running **Elastic APM MCP server** reachable at `MCP_ELASTIC_APM_URL`
- Either an **OpenRouter** API key or a **Google AI Studio** key

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
make install
make install-bridge

cp .env.example .env
# edit .env — at minimum set OPENROUTER_API_KEY (or GOOGLE_API_KEY)

# terminal 1
make run-agent

# terminal 2
make run-bridge       # scan the QR with WhatsApp once
```

### Smoke test without WhatsApp

```bash
curl -s http://localhost:8000/health | jq
curl -s -X POST http://localhost:8000/chat \
  -H 'content-type: application/json' \
  -d '{"session_id":"demo","message":"List the services in APM","sender_name":"me"}' | jq
```

## Configuration

All settings live in `.env` (see `.env.example`).

| Key                       | Default                          | Purpose |
| ------------------------- | -------------------------------- | ------- |
| `MODEL_PROVIDER`          | `openrouter`                     | `openrouter` (LiteLLM) or `gemini` (Google AI Studio) |
| `OPENROUTER_API_KEY`      | —                                | Required when `MODEL_PROVIDER=openrouter`. |
| `OPENROUTER_MODEL`        | `google/gemini-2.5-flash`        | Any OpenRouter model id. |
| `GOOGLE_API_KEY`          | —                                | Required when `MODEL_PROVIDER=gemini`. |
| `GEMINI_MODEL`            | `gemini-2.0-flash`               | Gemini model id. |
| `LLM_TEMPERATURE`         | `0.4`                            | Sampling temperature. |
| `LLM_MAX_TOKENS`          | `512`                            | Output cap. |
| `MCP_ELASTIC_APM_URL`     | `http://0.0.0.0:8008/mcp`        | Streamable-HTTP MCP endpoint. |
| `MCP_TIMEOUT_SECONDS`     | `30`                             | Per-call MCP timeout. |
| `ADK_APP_NAME`            | `holocron-elastic-apm-agent`     | ADK app name (used for session scoping). |
| `AGENT_HOST` / `AGENT_PORT` | `0.0.0.0` / `8000`             | FastAPI bind address. |
| `LOG_LEVEL`               | `INFO`                           | structlog level. |
| `PYTHON_AGENT_URL`        | `http://localhost:8000/chat`     | Where the Node bridge POSTs. |
| `BRIDGE_PORT`             | `3000`                           | Node bridge HTTP port. |
| `WHATSAPP_WHITELIST`      | (empty = allow all)              | Comma-separated allowed numbers. |

## Project layout

```
holocron/
├── agent/
│   ├── app.py            # FastAPI app: /chat and /health
│   ├── agent.py          # ADK LlmAgent + Elastic APM MCPToolset (streamable HTTP)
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
`MCP_ELASTIC_APM_URL` over the streamable-HTTP transport. ADK lists the
tools the server exposes, generates JSON schemas for them, and binds them
to the `LlmAgent`. At inference time the model decides whether to call a
tool; ADK executes the call and feeds the result back into the same turn
until the model produces a final text response.

The number of tool calls per turn is logged as
`agent_tool_calls{count=…}` so you can see whether a given reply was
grounded in MCP data or not.

## Switching the model

Three quick paths:

1. **Stay on OpenRouter, change model:**
   ```
   OPENROUTER_MODEL=openai/gpt-4o-mini
   ```
2. **Use Gemini directly** (Google AI Studio key, often the lowest TTFT
   for Gemini models):
   ```
   MODEL_PROVIDER=gemini
   GOOGLE_API_KEY=...
   GEMINI_MODEL=gemini-2.0-flash
   ```
3. **Use Vertex AI** — drop the `LiteLlm` wrapper and follow the ADK Vertex
   guide; only `agent/agent.py::_build_model` needs to change.

## Tests

```bash
make test
```

Tests stub out the ADK runner so they run offline and don't require an MCP
server.

## Operational notes

- **Group chats & status updates** are filtered out in the bridge.
- **Media messages** are ignored. Add `msg.hasMedia` handling in
  `bridge/whatsapp_bridge.js` if you want to forward attachments.
- **Graceful fallback**: any unhandled error returns HTTP 200 with a short
  apology so the bridge always has something to send.
- **No fabricated data**: the system prompt forbids inventing service
  names, latencies, or trace ids. If the MCP call fails the user is told
  honestly.
- **Observability**: structured JSON logs include `request_id`,
  `session_id`, `latency_ms`, `reply_len`, and `agent_tool_calls`.

## Security

- Never commit `.env` or `bridge/.wwebjs_auth/` — both are in `.gitignore`.
- `bridge/.wwebjs_auth/` is your logged-in WhatsApp session — treat it
  like a password.
- Firewall port 8000 — the agent assumes trusted callers.

## License

MIT
