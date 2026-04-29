"""FastAPI service exposing ``/chat`` for the Node WhatsApp bridge.

Same wire contract as before — the bridge code does not need to change:

* Request:  ``POST /chat``  — ``{session_id, message, sender_name?}``
* Response: ``200``          — ``{reply}``

Errors are caught and returned as 200 with a friendly fallback reply so the
bridge can always deliver something to the user.
"""
from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agent.config import get_settings
from agent.logging_conf import configure_logging, get_logger

log = get_logger(__name__)


class ChatRequest(BaseModel):
    """Incoming payload from the WhatsApp bridge."""

    session_id: str = Field(..., description="Stable thread id, typically the WhatsApp chat id.")
    message: str = Field(..., min_length=1, description="User message body.")
    sender_name: str = Field(default="", description="Display name from WhatsApp, if any.")


class ChatResponse(BaseModel):
    reply: str


class HealthResponse(BaseModel):
    status: str
    provider: str
    model: str
    mcp_url: str


FALLBACK_REPLY = "Sorry, I hit a snag answering that. Please try again in a moment."


async def _create_runner():
    """Factory used by the lifespan. Patched in tests to return a stub."""
    from agent.agent import build_agent
    from agent.runner import AgentRunner

    agent, toolset = build_agent()
    return AgentRunner(agent=agent, toolset=toolset)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)

    app.state.settings = settings
    app.state.runner = await _create_runner()

    log.info(
        "agent_started",
        provider=settings.model_provider,
        model=settings.active_model_id,
        host=settings.agent_host,
        port=settings.agent_port,
        mcp_url=settings.mcp_elastic_apm_url,
    )
    try:
        yield
    finally:
        log.info("agent_stopping")
        try:
            await app.state.runner.aclose()
        except Exception as exc:  # noqa: BLE001
            log.warning("runner_close_failed", error=str(exc))


app = FastAPI(
    title="Holocron Elastic APM WhatsApp Agent",
    version="0.2.0",
    description=(
        "Google ADK agent specialised in Elastic APM remote trace investigation, "
        "fronted by FastAPI for the whatsapp-web.js bridge."
    ),
    lifespan=lifespan,
)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    s = get_settings()
    return HealthResponse(
        status="ok",
        provider=s.model_provider,
        model=s.active_model_id,
        mcp_url=s.mcp_elastic_apm_url,
    )


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()

    log.info(
        "chat_request",
        request_id=request_id,
        session_id=req.session_id,
        sender_name=req.sender_name or None,
        message_len=len(req.message),
    )

    try:
        reply = await app.state.runner.chat(
            user_id=req.session_id,  # one ADK user per WhatsApp chat
            session_id=req.session_id,
            message=req.message,
        )
        if not reply:
            reply = FALLBACK_REPLY
    except Exception as exc:  # noqa: BLE001
        log.error(
            "chat_error",
            request_id=request_id,
            session_id=req.session_id,
            error=str(exc),
            exc_info=True,
        )
        return ChatResponse(reply=FALLBACK_REPLY)

    latency_ms = int((time.perf_counter() - started) * 1000)
    log.info(
        "chat_response",
        request_id=request_id,
        session_id=req.session_id,
        latency_ms=latency_ms,
        reply_len=len(reply),
    )
    return ChatResponse(reply=reply)


@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled_exception", path=request.url.path, error=str(exc), exc_info=True)
    return JSONResponse(status_code=200, content={"reply": FALLBACK_REPLY})
