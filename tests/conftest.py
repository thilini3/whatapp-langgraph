"""Shared test fixtures.

We set safe default env vars before ``agent.config`` is imported anywhere so
``Settings`` validation does not fail and the test process never tries to
reach a real MCP server or LLM.
"""
from __future__ import annotations

import os

os.environ.setdefault("MODEL_PROVIDER", "openrouter")
os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-test-key")
os.environ.setdefault("OPENROUTER_MODEL", "google/gemini-2.5-flash")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("MCP_ELASTIC_APM_URL", "http://127.0.0.1:1/mcp")  # unreachable on purpose

import pytest  # noqa: E402

from agent.config import get_settings  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
