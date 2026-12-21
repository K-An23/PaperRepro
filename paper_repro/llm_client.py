"""Optional OpenAI-compatible LLM client with explicit mode transparency (no silent fallback)."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx


@dataclass
class LLMConfig:
    api_key: str = ""
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"

    @classmethod
    def from_env(cls) -> "LLMConfig":
        return cls(
            api_key=os.environ.get("OPENAI_API_KEY", os.environ.get("DEEPSEEK_API_KEY", "")),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com/v1"),
            model=os.environ.get("OPENAI_MODEL", "deepseek-chat"),
        )

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip())


def chat_completion(cfg: LLMConfig, system: str, user: str, temperature: float = 0.2) -> str:
    if not cfg.configured:
        raise RuntimeError("LLM API key not configured.")
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
    payload = {
        "model": cfg.model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]
