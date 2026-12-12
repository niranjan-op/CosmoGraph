"""Step -> model-tier policy, per-user tier remap and run model resolution (spec 7.10)."""
from __future__ import annotations

from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.models import (
    ModelSpec,
    SetName,
    Tier,
    build_chat_model,
    chat_model_for_request,
    resolve_model,
)

Step = Literal[
    "analyse", "clarify", "requirements", "plan", "plan_qa", "assess",
    "subagent", "subagent_escalated", "summarize", "report", "verify", "polish",
]

STEP_TIERS: dict[Step, Tier] = {
    "analyse": "reasoning",
    "clarify": "reasoning",
    "requirements": "reasoning",
    "plan": "reasoning",
    "assess": "reasoning",
    "report": "reasoning",
    "subagent": "medium",
    "subagent_escalated": "reasoning",
    "polish": "medium",
    "plan_qa": "light",
    "verify": "light",
    "summarize": "light",
}

_TIER_ORDER: tuple[Tier, ...] = ("light", "medium", "reasoning")


async def load_user_tier_map(session: AsyncSession, *, user_uuid: str, set_name: SetName) -> dict[Tier, str]:
    """Tier -> model id for `set_name`: configured defaults overridden by the user's `user_model_prefs`."""
    family = settings.model_sets[set_name]
    tier_map: dict[Tier, str] = {t: family[t] for t in _TIER_ORDER}
    rows = (
        await session.execute(
            text("SELECT tier, model FROM user_model_prefs WHERE user_uuid = :u AND set_name = :s"),
            {"u": user_uuid, "s": set_name},
        )
    ).mappings().all()
    for row in rows:
        if row["tier"] in tier_map:
            tier_map[row["tier"]] = row["model"]
    return tier_map


def _fallback_ids(tier: Tier, tier_map: dict[Tier, str], primary: str) -> list[str]:
    """Same-set ids of `tier` or higher (tier order), excluding the primary; the vision entry is never used."""
    out: list[str] = []
    for t in _TIER_ORDER[_TIER_ORDER.index(tier):]:
        model = tier_map.get(t)
        if model and model != primary and model not in out:
            out.append(model)
    return out


def model_for_step(
    step: Step,
    *,
    tier_map: dict[Tier, str],
    set_name: SetName,
    mode: Literal["managed", "byok"],
    byok_model: str | None,
    byok_api_key: str | None,
    base_url: str | None,
    reasoning: bool = True,
    max_output_tokens: int | None = None,
) -> BaseChatModel:
    tier = STEP_TIERS[step]
    if mode == "byok":
        return chat_model_for_request(
            mode="byok",
            model=byok_model,
            byok_api_key=byok_api_key,
            base_url=base_url,
            tier=tier,
            max_output_tokens=max_output_tokens,
            reasoning=reasoning,
        )[0]
    provider = resolve_model(tier=tier, set_name=set_name).provider
    spec = ModelSpec(provider=provider, model=tier_map[tier])
    fallback = _fallback_ids(tier, tier_map, spec.model) if provider == "openrouter" else None
    return build_chat_model(
        spec,
        fallback_models=fallback,
        max_output_tokens=max_output_tokens,
        reasoning=reasoning,
    )
