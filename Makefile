.PHONY: help install install-bridge run-agent run-bridge test lint format

help:
	@echo "Targets:"
	@echo "  install         Install Python deps (use a venv first)"
	@echo "  install-bridge  npm install inside bridge/"
	@echo "  run-agent       Start FastAPI ADK agent on AGENT_PORT (default 8000)"
	@echo "  run-bridge      Start Node WhatsApp bridge"
	@echo "  test            Run pytest"
	@echo "  lint            Run ruff check"
	@echo "  format          Run ruff format"

install:
	python -m pip install --upgrade pip
	pip install -r requirements.txt

install-bridge:
	cd bridge && npm install

run-agent:
	uvicorn agent.app:app --host $${AGENT_HOST:-0.0.0.0} --port $${AGENT_PORT:-8000} --reload

run-bridge:
	node bridge/whatsapp_bridge.js

test:
	pytest

lint:
	ruff check .

format:
	ruff format .
