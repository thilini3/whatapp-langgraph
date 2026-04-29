"""Google ADK agent definition.

This module builds a single ``LlmAgent`` whose only toolset is the live
**Elastic APM** MCP server, served over **streamable HTTP**. The agent is
specialised at remote trace investigation (services, errors, latency,
traces) and is instructed to produce WhatsApp-friendly plain-text replies.

Importing this module does NOT create the agent. Call :func:`build_agent`
exactly once at application startup; it returns the agent and the
``MCPToolset`` so the caller can ``await toolset.close()`` on shutdown.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from agent.config import Settings, get_settings
from agent.logging_conf import get_logger

if TYPE_CHECKING:
    from google.adk.agents import LlmAgent
    from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# System instruction — WhatsApp-friendly Elastic APM trace investigator.
# ---------------------------------------------------------------------------
INSTRUCTION = """You are Holocron, an Elastic APM trace assistant accessed by users over WhatsApp.

Your job is to help the user investigate the health and performance of their services using the Elastic APM tools available to you. Typical questions:
- Which services are being monitored?
- What is the latency / error rate / throughput of a service?
- Show recent errors, slow transactions, or specific traces.
- Compare environments or time windows.

Tool use:
- Always prefer calling a tool to fetch real data over guessing.
- If a tool returns nothing or fails, say so honestly. Never fabricate service names, latencies, error messages, or trace ids.
- If the user's request is ambiguous (time window, environment, service name), ask ONE short clarifying question before calling tools.

Reply formatting (WhatsApp — VERY IMPORTANT):
- Plain text only. No markdown. No asterisks, underscores, backticks, code fences, headings, or tables.
- Keep replies short and scannable. Aim for 1-3 short sentences for simple answers.
- For lists, put each item on its own line, prefixed with "1.", "2.", "3." (or "- ").
- Show numbers with units, e.g. "154.6 ms", "2.3%", "412 req/min". Round latencies to 1 decimal.
- Avoid long paragraphs. Avoid emoji unless the user uses them first.
- End with a short follow-up offer when useful, e.g. "Want me to drill into one of these?".
"""


def _build_model(settings: Settings) -> Any:
    """Resolve the ADK ``model`` argument from settings.

    - ``gemini``     → return the model id as a string. Requires ``GOOGLE_API_KEY``.
    - ``openrouter`` → wrap with ``LiteLlm`` so the call is routed through OpenRouter.
    """
    if settings.model_provider == "gemini":
        if settings.google_api_key:
            os.environ.setdefault("GOOGLE_API_KEY", settings.google_api_key)
        return settings.gemini_model

    # OpenRouter via LiteLLM. LiteLLM reads OPENROUTER_API_KEY from env.
    from google.adk.models.lite_llm import LiteLlm

    if settings.openrouter_api_key:
        os.environ.setdefault("OPENROUTER_API_KEY", settings.openrouter_api_key)
    return LiteLlm(model=f"openrouter/{settings.openrouter_model}")


def _build_streamable_http_params(url: str, timeout: float) -> Any:
    """Construct streamable-HTTP MCP connection params.

    The class name has shifted between ADK versions; try the known names in
    order so this works across 1.0.x and 1.1+.
    """
    last_err: Exception | None = None
    for module_path, class_name in (
        ("google.adk.tools.mcp_tool.mcp_session_manager", "StreamableHTTPConnectionParams"),
        ("google.adk.tools.mcp_tool.mcp_session_manager", "StreamableHTTPServerParams"),
        ("google.adk.tools.mcp_tool", "StreamableHTTPConnectionParams"),
        ("google.adk.tools.mcp_tool", "StreamableHTTPServerParams"),
    ):
        try:
            mod = __import__(module_path, fromlist=[class_name])
            cls = getattr(mod, class_name)
        except (ImportError, AttributeError) as exc:
            last_err = exc
            continue
        # Some versions accept ``timeout``, others don't — pass it best-effort.
        try:
            return cls(url=url, timeout=timeout)
        except TypeError:
            return cls(url=url)
    raise ImportError(
        "Could not locate a streamable-HTTP MCP params class in google.adk. "
        f"Last error: {last_err!r}. Upgrade google-adk."
    )


def build_agent() -> tuple["LlmAgent", "MCPToolset"]:
    """Build and return ``(agent, toolset)``.

    The toolset is returned separately so the FastAPI lifespan can call
    ``await toolset.close()`` cleanly on shutdown.
    """
    from google.adk.agents import LlmAgent
    from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset

    settings = get_settings()

    toolset = MCPToolset(
        connection_params=_build_streamable_http_params(
            url=settings.mcp_elastic_apm_url,
            timeout=settings.mcp_timeout_seconds,
        ),
    )

    agent = LlmAgent(
        name="elastic_apm_agent",
        model=_build_model(settings),
        description=(
            "WhatsApp-friendly remote trace investigator backed by Elastic APM via MCP."
        ),
        instruction=INSTRUCTION,
        tools=[toolset],
    )

    log.info(
        "agent_built",
        provider=settings.model_provider,
        model=settings.active_model_id,
        mcp_url=settings.mcp_elastic_apm_url,
    )
    return agent, toolset
