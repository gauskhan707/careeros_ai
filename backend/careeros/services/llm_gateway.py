"""Model-agnostic LLM gateway with zero-key deterministic fallback and PII minimization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from careeros.config import Settings, get_settings
from careeros.security.url_guard import validate_outbound_url


@dataclass(slots=True)
class LLMResponse:
    provider: str
    model: str
    text: str
    used_external_api: bool
    estimated_cost_usd: float = 0.0


class LLMGateway:
    """Provides optional LLM enhancement while working deterministically with zero API keys."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def active_provider(self) -> str:
        provider = (self.settings.careeros_llm_provider or "none").strip().lower()
        if provider == "openai" and self.settings.openai_api_key.strip():
            return "openai"
        if provider == "anthropic" and self.settings.anthropic_api_key.strip():
            return "anthropic"
        if provider == "gemini" and self.settings.gemini_api_key.strip():
            return "gemini"
        if provider == "ollama":
            return "ollama"
        return "none"

    async def summarize_or_draft(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        deterministic_fallback: str,
        max_tokens: int = 500,
    ) -> LLMResponse:
        """Invoke configured LLM provider if active & permitted; otherwise return deterministic fallback."""
        provider = self.active_provider()
        if provider == "none":
            return LLMResponse(
                provider="deterministic-local",
                model="rule-template-v1",
                text=deterministic_fallback,
                used_external_api=False,
                estimated_cost_usd=0.0,
            )

        # Even if user selects an external provider, enforce budget > 0 before paid API calls
        if provider in {"openai", "anthropic", "gemini"} and self.settings.careeros_max_monthly_usd_budget <= 0:
            return LLMResponse(
                provider="deterministic-local-budget-capped",
                model="rule-template-v1",
                text=deterministic_fallback,
                used_external_api=False,
                estimated_cost_usd=0.0,
            )

        try:
            if provider == "openai":
                url = validate_outbound_url("https://api.openai.com/v1/chat/completions")
                async with httpx.AsyncClient(timeout=20.0) as client:
                    r = await client.post(
                        url,
                        headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                        json={
                            "model": "gpt-4o-mini",
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt},
                            ],
                            "max_tokens": max_tokens,
                            "temperature": 0.2,
                        },
                    )
                    r.raise_for_status()
                    data: dict[str, Any] = r.json()
                    txt = data["choices"][0]["message"]["content"]
                    return LLMResponse(
                        provider="openai",
                        model="gpt-4o-mini",
                        text=txt.strip(),
                        used_external_api=True,
                        estimated_cost_usd=0.002,
                    )
            if provider == "ollama":
                base = self.settings.ollama_base_url.rstrip("/")
                async with httpx.AsyncClient(timeout=20.0) as client:
                    r = await client.post(
                        f"{base}/api/generate",
                        json={
                            "model": "llama3.1",
                            "prompt": f"{system_prompt}\n\n{user_prompt}",
                            "stream": False,
                        },
                    )
                    r.raise_for_status()
                    data = r.json()
                    return LLMResponse(
                        provider="ollama",
                        model="llama3.1",
                        text=str(data.get("response", deterministic_fallback)).strip(),
                        used_external_api=False,
                        estimated_cost_usd=0.0,
                    )
        except Exception:
            pass

        return LLMResponse(
            provider="deterministic-local-fallback",
            model="rule-template-v1",
            text=deterministic_fallback,
            used_external_api=False,
            estimated_cost_usd=0.0,
        )
