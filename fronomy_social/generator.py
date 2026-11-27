"""Autonomous content generation for Fronomy Limited (LLM + offline template fallback)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date
from typing import Any

from .config import BrandConfig, RuntimeSettings
from .storage import PostStore


def select_pillar(
    target_date: date,
    brand_config: BrandConfig,
    store: PostStore,
    *,
    force_any_day: bool = False,
) -> str | None:
    """
    Pick today's content pillar from the weekly schedule or adaptive fallback.

    Returns None when target_date is not a scheduled publishing day and force_any_day is False.
    """
    weekday = target_date.weekday()
    scheduled = brand_config.weekday_pillars.get(weekday)

    if scheduled is None and not force_any_day:
        return None

    all_pillars = list(brand_config.pillars.keys())
    if scheduled and not store.was_pillar_used_recently(
        scheduled, brand_config.cooldown_days_per_pillar, target_date
    ):
        return scheduled

    scores = store.get_pillar_scores(all_pillars)
    candidates = [
        p
        for p in all_pillars
        if not store.was_pillar_used_recently(
            p, brand_config.cooldown_days_per_pillar, target_date
        )
    ]
    pool = candidates if candidates else all_pillars
    return max(pool, key=lambda p: scores.get(p, 1.0))


def _truncate_x_post(text: str, limit: int = 280) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _generate_from_templates(
    pillar: str,
    telemetry: dict[str, Any],
    brand_config: BrandConfig,
) -> dict[str, str]:
    """Deterministic, telemetry-grounded posts that work without any external LLM key."""
    farms = telemetry.get("farms_monitored", 0)
    hectares = telemetry.get("mixed_hectares_surveyed", 0)
    forest_ha = telemetry.get("forest_corridors_protected_ha", 0)
    alerts = telemetry.get("early_logging_alerts_resolved", 0)
    canopy_rate = telemetry.get("intact_canopy_rate_pct", 0)
    turnaround = telemetry.get("avg_detection_turnaround_min", 0)
    region = telemetry.get("region_label", "partner agroforestry regions")
    period = telemetry.get("reporting_period", "this week")
    note = telemetry.get("highlight_note", "")

    li_tags = " ".join(brand_config.hashtags.get("linkedin", [])[:4])
    x_tags = " ".join(brand_config.hashtags.get("x", [])[:2])
    ig_tags = " ".join(brand_config.hashtags.get("instagram", [])[:5])

    templates: dict[str, dict[str, str]] = {
        "field_impact": {
            "linkedin": (
                f"Field Impact Update ({period} — {region})\n\n"
                f"Small- and medium-scale farms that combine crops with native trees face persistent "
                f"pressure from illegal timber harvesting. Across {farms} monitored farms this cycle, "
                f"Fronomy drones surveyed {hectares:,} hectares of mixed agricultural-forest land, "
                f"helping protect {forest_ha:,} hectares of standing forest corridors.\n\n"
                f"• Early logging alerts resolved: {alerts}\n"
                f"• Intact canopy retention: {canopy_rate}%\n"
                f"• Median detection turnaround: {turnaround} minutes\n\n"
                f"{note}\n\n"
                f"Protecting farm-level forests strengthens both biodiversity and rural livelihoods.\n\n{li_tags}"
            ),
            "x": _truncate_x_post(
                f"{period}: Fronomy drones surveyed {hectares:,} ha across {farms} mixed crop-forest farms "
                f"({forest_ha:,} ha forest corridors protected, {canopy_rate}% intact canopy, "
                f"{alerts} early logging alerts resolved). {x_tags}"
            ),
            "instagram": (
                f"Protecting farms and forests together.\n\n"
                f"In {period}, Fronomy's autonomous drone surveys covered {hectares:,} hectares across "
                f"{farms} small and medium farms in {region}, keeping {canopy_rate}% of monitored canopy intact "
                f"and resolving {alerts} early illegal-logging alerts.\n\n"
                f"When farmers can safeguard their tree cover, agriculture and biodiversity thrive side by side.\n\n"
                f"{ig_tags}"
            ),
        },
        "agroforestry_coexistence": {
            "linkedin": (
                f"Why Mixed Farm-Forest Landscapes Matter\n\n"
                f"Smallholder and medium farms aren't just food producers—many steward vital forest pockets "
                f"that regulate microclimates, anchor soil, and shelter pollinators. Yet isolated timber stands "
                f"on working farms are vulnerable to illegal loggers.\n\n"
                f"At Fronomy Limited, our drone patrols help landowners monitor {forest_ha:,} ha of farm-integrated "
                f"forest corridors across {farms} farms—without disrupting daily farming operations.\n\n"
                f"Healthy shade canopy = resilient harvests.\n\n{li_tags}"
            ),
            "x": _truncate_x_post(
                f"Small & medium farms hold vital forest buffers—but isolated woodlots attract illegal loggers. "
                f"Fronomy drones help {farms} farms protect {forest_ha:,} ha of trees alongside active crops. {x_tags}"
            ),
            "instagram": (
                f"Crops and native forest belong in the same frame.\n\n"
                f"Across {farms} partner farms, shaded tree corridors protect soil moisture and boost crop resilience. "
                f"Fronomy's aerial monitoring keeps {forest_ha:,} hectares of these farm forests safe from illegal logging.\n\n"
                f"{ig_tags}"
            ),
        },
        "drone_tech_breakdown": {
            "linkedin": (
                f"Inside Fronomy's Aerial Canopy Deterrence Workflow\n\n"
                f"Illegal logging on scattered smallholder parcels often goes unnoticed until canopy loss is severe. "
                f"By pairing automated drone corridor flights with rapid canopy change detection, Fronomy cuts "
                f"detection turnaround to ~{turnaround} minutes across {hectares:,} hectares surveyed.\n\n"
                f"Fast, privacy-respecting insights empower local farm custodians to respond early and deter "
                f"repeat encroachment.\n\n{li_tags}"
            ),
            "x": _truncate_x_post(
                f"Manual patrols miss scattered farm woodlots. Fronomy's automated drone canopy checks cut "
                f"detection turnaround to {turnaround} min across {hectares:,} ha surveyed—stopping illegal logging early. {x_tags}"
            ),
            "instagram": (
                f"From aerial survey to early action in {turnaround} minutes.\n\n"
                f"Fronomy Limited uses autonomous drone mapping and canopy change detection to spot unauthorized "
                f"tree clearing on mixed agricultural-forest farms before corridors are lost.\n\n"
                f"{ig_tags}"
            ),
        },
        "climate_policy_insight": {
            "linkedin": (
                f"Deforestation-Free Supply Chains Start at the Farm Boundary\n\n"
                f"Global deforestation regulations increasingly require proof that agricultural commodities aren't "
                f"linked to forest clearing. For small and medium farms that contain both crops and forest patches, "
                f"affordable monitoring is essential.\n\n"
                f"With {canopy_rate}% intact canopy verified across {farms} monitored farms ({period}), aerial "
                f"monitoring helps farmers prove stewardship and stay connected to climate-conscious markets.\n\n{li_tags}"
            ),
            "x": _truncate_x_post(
                f"Deforestation-free supply chains shouldn't exclude smallholders. Fronomy's drone monitoring "
                f"verifies {canopy_rate}% intact canopy across {farms} mixed crop-forest farms. {x_tags}"
            ),
            "instagram": (
                f"Helping small and medium farms prove forest stewardship.\n\n"
                f"Transparent aerial monitoring ({canopy_rate}% intact canopy across {farms} farms in {period}) "
                f"protects native trees from illegal logging while keeping responsible growers market-ready.\n\n"
                f"{ig_tags}"
            ),
        },
    }
    return templates.get(pillar, templates["field_impact"])


def _build_llm_prompt(
    pillar: str,
    telemetry: dict[str, Any],
    brand_config: BrandConfig,
    recent_summaries: list[str],
) -> str:
    pillar_info = brand_config.pillars[pillar]
    return (
        f"You are the autonomous social media strategist for {brand_config.company_name}.\n"
        f"Mission: {brand_config.mission}\n"
        f"Brand voice rules: {json.dumps(brand_config.brand_voice)}\n"
        f"Today's pillar: {pillar} ({pillar_info['label']})\n"
        f"Target audience: {pillar_info['audience']}\n"
        f"Call to action: {pillar_info['cta']}\n"
        f"Verified aggregated telemetry (ONLY cite numbers from here): {json.dumps(telemetry)}\n"
        f"Recent posts to avoid repeating: {json.dumps(recent_summaries)}\n"
        f"Hashtags bank: {json.dumps(brand_config.hashtags)}\n\n"
        "OPSEC RULES (CRITICAL):\n"
        "- NEVER include exact GPS coordinates, farm owner names, parcel IDs, or patrol schedules.\n"
        "- X post MUST be <= 280 characters.\n\n"
        "Return ONLY valid JSON with exact keys: "
        '{"linkedin": "...", "x": "...", "instagram": "..."}'
    )


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_json_object(raw_text: str) -> dict[str, str]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()
    parsed = json.loads(cleaned)
    return {
        "linkedin": str(parsed["linkedin"]),
        "x": _truncate_x_post(str(parsed["x"]), 280),
        "instagram": str(parsed["instagram"]),
    }


def _generate_with_gemini(prompt: str, settings: RuntimeSettings) -> dict[str, str]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.5},
    }
    resp = _post_json(url, payload, {"Content-Type": "application/json"})
    text = resp["candidates"][0]["content"]["parts"][0]["text"]
    return _extract_json_object(text)


def _generate_with_openai(prompt: str, settings: RuntimeSettings) -> dict[str, str]:
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": settings.openai_model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.5,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.openai_api_key}",
    }
    resp = _post_json(url, payload, headers)
    text = resp["choices"][0]["message"]["content"]
    return _extract_json_object(text)


def generate_platform_posts(
    *,
    pillar: str,
    telemetry: dict[str, Any],
    brand_config: BrandConfig,
    settings: RuntimeSettings,
    recent_summaries: list[str],
) -> dict[str, str]:
    """Generate platform-specific posts via configured LLM or deterministic templates."""
    provider = settings.llm_provider
    prompt = _build_llm_prompt(pillar, telemetry, brand_config, recent_summaries)

    if provider == "gemini" and settings.gemini_api_key:
        try:
            return _generate_with_gemini(prompt, settings)
        except (urllib.error.URLError, KeyError, json.JSONDecodeError):
            pass
    elif provider == "openai" and settings.openai_api_key:
        try:
            return _generate_with_openai(prompt, settings)
        except (urllib.error.URLError, KeyError, json.JSONDecodeError):
            pass

    return _generate_from_templates(pillar, telemetry, brand_config)
