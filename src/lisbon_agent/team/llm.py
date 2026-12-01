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


class RateLimiter:
    """Spaces request starts so the run stays under a requests-per-minute cap."""

    def __init__(self, rpm: float) -> None:
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            start = max(now, self._next)
            self._next = start + self.interval
        await asyncio.sleep(max(0.0, start - now))


@dataclass
class OpenRouterLLM:
    api_key: str
    model: str = DEFAULT_MODEL
    temperature: float = 0.0
    max_tokens: int = 1500
    rpm: float = 18.0  # new OpenRouter accounts: 20 requests/minute per model
    usage: Usage = field(default_factory=Usage)
    _client: httpx.AsyncClient | None = None
    _limiter: RateLimiter | None = None

    @classmethod
    def from_env(cls) -> "OpenRouterLLM":
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not key:
            raise SystemExit("OPENROUTER_API_KEY is empty. Paste your key into .env and run again.")
        return cls(api_key=key, model=os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL,
                   rpm=float(os.environ.get("OPENROUTER_RPM") or 18))

    async def preflight(self) -> None:
        """Fail fast, before any ticket is touched, if the account cannot pay for the run."""
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get("https://openrouter.ai/api/v1/credits",
                            headers={"Authorization": f"Bearer {self.api_key}"})
        if r.status_code == 200:
            d = r.json().get("data", {})
            balance = float(d.get("total_credits") or 0) - float(d.get("total_usage") or 0)
            if balance < 0.5:
                raise SystemExit(f"OpenRouter credit balance is USD {balance:.2f}. Add credits at "
                                 "https://openrouter.ai/settings/credits (about USD 5 covers a full run).")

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
        if self._limiter is None:
            self._limiter = RateLimiter(self.rpm)
        delay = 5.0
        attempts = 8
        for attempt in range(attempts):
            await self._limiter.wait()
            try:
                r = await self._client.post(OPENROUTER_URL, json=body, headers=headers)
            except httpx.TransportError:
                if attempt == attempts - 1:
                    raise
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            in_flight = r.status_code == 402 and "in_flight" in r.text
            if (r.status_code in (408, 429, 500, 502, 503, 504) or in_flight) and attempt < attempts - 1:
                retry_after = r.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else delay
                await asyncio.sleep(min(max(wait, delay), 60))
                delay = min(delay * 2, 60)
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
