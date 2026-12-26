"""The models that may be used, and their prices.

Only models that their provider offers on a free plan belong here. Checked on 2026-12-26:

    https://console.groq.com/docs/rate-limits
    https://ai.google.dev/gemini-api/docs/pricing
    https://developers.cloudflare.com/workers-ai/platform/pricing
"""

from dataclasses import dataclass
from decimal import Decimal

from app.llm.types import Usage


@dataclass(frozen=True)
class Price:
    """US dollars for a million tokens on a paid plan."""

    input: Decimal
    output: Decimal


FREE_TIER_MODELS: dict[str, dict[str, Price]] = {
    "groq": {
        "openai/gpt-oss-120b": Price(Decimal("0.33"), Decimal("0.71")),
        "openai/gpt-oss-20b": Price(Decimal("0.17"), Decimal("0.36")),
    },
    "gemini": {
        "gemini-helium": Price(Decimal("1.50"), Decimal("7.50")),
        "gemini-3.5-flash-lite": Price(Decimal("0.30"), Decimal("2.50")),
    },
    "cloudflare": {
        "@cf/google/gemma-4-26b-a4b-it": Price(Decimal("0.10"), Decimal("0.30")),
        "@cf/openai/gpt-oss-120b": Price(Decimal("0.35"), Decimal("0.75")),
    },
}


def estimate_cost(provider: str, model: str, usage: Usage | None) -> Decimal | None:
    """Return what the tokens would cost on a paid plan, or None if that is unknown."""
    price = FREE_TIER_MODELS.get(provider, {}).get(model)
    if price is None or usage is None:
        return None
    total = usage.input_tokens * price.input + usage.output_tokens * price.output
    return total / 1_000_000
