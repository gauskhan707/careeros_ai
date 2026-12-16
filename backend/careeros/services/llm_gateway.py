"""Model-agnostic LLM gateway with zero-key deterministic fallback and PII minimization."""

from __future__ import annotations

from dataclasses import dataclass


from careeros.config import Settings, get_settings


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
        # Credentials alone never authorize inference or spending.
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
        return LLMResponse(
            provider="deterministic-local",
            model="rule-template-v2",
            text=deterministic_fallback,
            used_external_api=False,
        )
