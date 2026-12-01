"""OpenRouter chat-completions client with tool calling (OpenAI-compatible format)."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from pathlib import Path

import httpx

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-sonnet-5.5"


def load_env(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, existing environment wins."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, u: dict | None) -> None:
        self.calls += 1
        if not u:
            return
        self.prompt_tokens += int(u.get("prompt_tokens") or 0)
        self.completion_tokens += int(u.get("completion_tokens") or 0)
        self.cost_usd += float(u.get("cost") or 0.0)


@dataclass
class OpenRouterLLM:
    api_key: str
    model: str = DEFAULT_MODEL
    temperature: float = 0.0
    max_tokens: int = 1500
    usage: Usage = field(default_factory=Usage)
    _client: httpx.AsyncClient | None = None

    @classmethod
    def from_env(cls) -> "OpenRouterLLM":
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not key:
            raise SystemExit("OPENROUTER_API_KEY is empty. Paste your key into .env and run again.")
        return cls(api_key=key, model=os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL)

    async def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=120)
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "usage": {"include": True},
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "lisbon-agent-team"}
        delay = 2.0
        for attempt in range(5):
            try:
                r = await self._client.post(OPENROUTER_URL, json=body, headers=headers)
            except httpx.TransportError:
                if attempt == 4:
                    raise
                await asyncio.sleep(delay)
                delay *= 2
                continue
            if r.status_code in (408, 429, 500, 502, 503, 504) and attempt < 4:
                await asyncio.sleep(delay)
                delay *= 2
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"OpenRouter HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
            if "error" in data:
                raise RuntimeError(f"OpenRouter error: {str(data['error'])[:300]}")
            self.usage.add(data.get("usage"))
            return data["choices"][0]["message"]
        raise RuntimeError("OpenRouter: retries exhausted")

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
