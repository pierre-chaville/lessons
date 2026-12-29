"""Estimated cost of the LLM calls of a task."""

from sqlmodel import Session, select

from app.models import ModelPreset


def _build_pricing_map(session: Session) -> dict[tuple[str, str], ModelPreset]:
    presets = list(session.exec(select(ModelPreset)).all())
    pricing_map: dict[tuple[str, str], ModelPreset] = {}
    for preset in presets:
        provider_key = (preset.provider or "").strip().lower()
        model_key = (preset.model_id or "").strip()
        if provider_key and model_key:
            pricing_map[(provider_key, model_key)] = preset
    return pricing_map


def calculate_estimated_cost(
    session: Session,
    token_usage: dict | None,
) -> dict:
    token_usage = token_usage or {}
    model_usage = token_usage.get("model_usage")
    if not isinstance(model_usage, dict) or not model_usage:
        return {
            "estimated_cost_usd": 0.0,
            "estimated_cost_breakdown": [],
            "unpriced_models": [],
        }

    pricing_map = _build_pricing_map(session)
    total_cost = 0.0
    breakdown = []
    unpriced_models = []

    for usage in model_usage.values():
        if not isinstance(usage, dict):
            continue

        provider = (usage.get("provider") or "").strip()
        model = (usage.get("model") or "").strip()
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or output_tokens)
        total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
        service_tier = (usage.get("service_tier") or "").strip().lower() or None
        service_tier_source = (usage.get("service_tier_source") or "").strip().lower() or None
        flex_used = service_tier == "flex" or bool(usage.get("flex_used", False))

        if not provider or not model:
            continue

        preset = pricing_map.get((provider.lower(), model))
        if not preset:
            unpriced_models.append({"provider": provider, "model": model})
            continue

        input_cost = (input_tokens / 1_000_000) * float(preset.cost_input_per_m_tokens or 0.0)
        output_cost = (output_tokens / 1_000_000) * float(preset.cost_output_per_m_tokens or 0.0)
        base_model_cost = input_cost + output_cost
        flex_cost_ratio = (
            float(preset.flex_cost_ratio)
            if getattr(preset, "flex_cost_ratio", None) is not None
            else 0.5
        )
        applied_cost_ratio = flex_cost_ratio if flex_used else 1.0
        model_cost = base_model_cost * applied_cost_ratio
        total_cost += model_cost

        breakdown.append(
            {
                "provider": provider,
                "model": model,
                "service_tier": service_tier,
                "service_tier_source": service_tier_source,
                "flex_used": flex_used,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "cost_input_per_m_tokens": float(preset.cost_input_per_m_tokens or 0.0),
                "cost_output_per_m_tokens": float(preset.cost_output_per_m_tokens or 0.0),
                "flex_cost_ratio": flex_cost_ratio,
                "applied_cost_ratio": applied_cost_ratio,
                "base_estimated_cost_usd": round(base_model_cost, 8),
                "estimated_cost_usd": round(model_cost, 8),
            }
        )

    return {
        "estimated_cost_usd": round(total_cost, 8),
        "estimated_cost_breakdown": breakdown,
        "unpriced_models": unpriced_models,
    }


def build_llm_result(session: Session, payload: dict, token_usage: dict | None) -> dict:
    usage = token_usage or {}
    pricing = calculate_estimated_cost(session, usage)
    payload["token_usage"] = usage
    payload["estimated_cost_usd"] = pricing["estimated_cost_usd"]
    payload["estimated_cost_breakdown"] = pricing["estimated_cost_breakdown"]
    if pricing["unpriced_models"]:
        payload["unpriced_models"] = pricing["unpriced_models"]
    return payload
