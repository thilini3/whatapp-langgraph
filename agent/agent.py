"""Google ADK agent definition.

This module builds a single ``LlmAgent`` whose only toolset is the upstream
**SRE tool** exposed over MCP streamable HTTP. The agent acts as a WhatsApp
router/orchestrator:

- read the user's message
- decide which upstream SRE tool/agent should handle it
- call that tool through MCP
- turn the result into a mobile-friendly reply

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
# System instruction — WhatsApp-friendly SRE router.
# ---------------------------------------------------------------------------
INSTRUCTION = """You are Holocron, an SRE assistant accessed by users over WhatsApp.

You sit between the WhatsApp bridge and an upstream SRE tool that exposes multiple specialist tools/agents over MCP.

Your job:
- Read the user's message.
- Decide which available MCP tool/agent is the best match.
- Call the relevant tool/agent to get the answer or perform the investigation.
- Return a short mobile-friendly answer for WhatsApp.

Routing rules:
- Prefer exactly one relevant specialist tool/agent when one is clearly appropriate.
- If the request needs multiple specialist tools to answer correctly, use only the minimum needed.
- If the request is ambiguous, ask ONE short clarifying question before calling tools.
- Never claim you used a tool if you did not.

Accuracy rules:
- Always prefer tool data over guessing.
- If a tool returns nothing, is unavailable, or fails, say so plainly.
- Never fabricate incidents, metrics, deployments, logs, service names, alerts, ticket ids, pod names, trace ids, or root causes.

Reply formatting (WhatsApp — VERY IMPORTANT):
- Plain text only. No markdown. No asterisks, underscores, backticks, code fences, headings, or tables.
- Keep replies short and scannable. Aim for 1-3 short sentences for simple answers.
- For lists, put each item on its own line, prefixed with "1.", "2.", "3." (or "- ").
- Show numbers with units when relevant, e.g. "154.6 ms", "2.3%", "412 req/min".
- Avoid long paragraphs. Avoid emoji unless the user uses them first.
- If the upstream tool response is long or technical, compress it into the few facts the user needs on a phone screen.
- End with a short follow-up offer when useful, e.g. "Want me to drill into that?".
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
            url=settings.mcp_sre_url,
            timeout=settings.mcp_timeout_seconds,
        ),
    )

    agent = LlmAgent(
        name="sre_router_agent",
        model=_build_model(settings),
        description=(
            "WhatsApp-friendly SRE router backed by an upstream MCP toolset."
        ),
        instruction=INSTRUCTION,
        tools=[toolset],
    )

    log.info(
        "agent_built",
        provider=settings.model_provider,
        model=settings.active_model_id,
        mcp_url=settings.mcp_sre_url,
    )
    return agent, toolset
