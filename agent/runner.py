"""Thin wrapper around the ADK ``Runner`` for one-shot WhatsApp turns.

Each WhatsApp chat id maps to a stable ADK ``session_id`` so multi-turn
conversation memory is preserved per user (in-memory; reset on restart).
"""
from __future__ import annotations

import inspect
from typing import TYPE_CHECKING

from agent.config import get_settings
from agent.logging_conf import get_logger

if TYPE_CHECKING:
    from google.adk.agents import LlmAgent
    from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset

log = get_logger(__name__)


async def _maybe_await(value):
    """Await ``value`` if it is awaitable, else return it as-is.

    ADK's ``InMemorySessionService`` switched to async between releases; this
    keeps us compatible with both shapes.
    """
    if inspect.isawaitable(value):
        return await value
    return value


class AgentRunner:
    """Holds the ADK ``Runner`` + session service, exposes ``chat()``."""

    def __init__(self, agent: "LlmAgent", toolset: "MCPToolset") -> None:
        from google.adk.runners import Runner
        from google.adk.sessions import InMemorySessionService

        settings = get_settings()
        self._app_name = settings.adk_app_name
        self._toolset = toolset
        self._session_service = InMemorySessionService()
        self._runner = Runner(
            agent=agent,
            app_name=self._app_name,
            session_service=self._session_service,
        )

    async def _ensure_session(self, user_id: str, session_id: str) -> None:
        existing = await _maybe_await(
            self._session_service.get_session(
                app_name=self._app_name, user_id=user_id, session_id=session_id,
            )
        )
        if existing is None:
            await _maybe_await(
                self._session_service.create_session(
                    app_name=self._app_name, user_id=user_id, session_id=session_id,
                )
            )

    async def chat(self, *, user_id: str, session_id: str, message: str) -> str:
        """Run one user turn through the agent and return the final reply text."""
        from google.genai import types

        await self._ensure_session(user_id=user_id, session_id=session_id)

        content = types.Content(role="user", parts=[types.Part(text=message)])

        final_text = ""
        tool_calls = 0
        async for event in self._runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=content,
        ):
            # Count tool invocations for observability.
            if getattr(event, "content", None) and getattr(event.content, "parts", None):
                for part in event.content.parts:
                    if getattr(part, "function_call", None) is not None:
                        tool_calls += 1

            if event.is_final_response() and event.content and event.content.parts:
                final_text = "".join((p.text or "") for p in event.content.parts)

        if tool_calls:
            log.info("agent_tool_calls", session_id=session_id, count=tool_calls)

        return final_text.strip()

    async def aclose(self) -> None:
        """Close the MCP toolset (best-effort)."""
        try:
            await self._toolset.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("mcp_toolset_close_failed", error=str(exc))
