"""Configuration and environment loading for Fronomy autonomous social workflow."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file without overriding existing env vars."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class BrandConfig:
    """Loaded brand voice, schedule, pillar definitions, and OPSEC policies."""

    company_name: str
    mission: str
    brand_voice: list[str]
    publish_hour_utc: int
    cooldown_days_per_pillar: int
    weekday_pillars: dict[int, str]
    pillars: dict[str, dict[str, str]]
    platform_limits: dict[str, int]
    hashtags: dict[str, list[str]]
    forbidden_terms: list[str]
    require_approved_media: bool

    @classmethod
    def from_file(cls, path: Path) -> "BrandConfig":
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        sched = raw["publish_schedule"]
        weekday_pillars = {int(k): str(v) for k, v in sched["weekday_pillars"].items()}
        opsec = raw.get("opsec", {})
        return cls(
            company_name=raw["company_name"],
            mission=raw["mission"],
            brand_voice=list(raw.get("brand_voice", [])),
            publish_hour_utc=int(sched.get("publish_hour_utc", 6)),
            cooldown_days_per_pillar=int(sched.get("cooldown_days_per_pillar", 3)),
            weekday_pillars=weekday_pillars,
            pillars=dict(raw["pillars"]),
            platform_limits={k: int(v) for k, v in raw["platform_limits"].items()},
            hashtags={k: list(v) for k, v in raw.get("hashtags", {}).items()},
            forbidden_terms=[t.lower() for t in opsec.get("forbidden_terms", [])],
            require_approved_media=bool(opsec.get("require_approved_media", True)),
        )


@dataclass(frozen=True)
class RuntimeSettings:
    """Runtime credentials and paths resolved from environment and workspace root."""

    root_dir: Path
    dry_run: bool
    llm_provider: str
    gemini_api_key: str
    gemini_model: str
    openai_api_key: str
    openai_model: str
    linkedin_access_token: str
    linkedin_org_urn: str
    x_access_token: str
    meta_access_token: str
    ig_account_id: str
    media_public_base_url: str
    slack_webhook_url: str

    @classmethod
    def from_env(cls, root_dir: Path, dry_run_override: bool | None = None) -> "RuntimeSettings":
        load_dotenv(root_dir / ".env")
        env_dry = os.environ.get("DRY_RUN", "true").strip().lower() in {"1", "true", "yes"}
        dry_run = env_dry if dry_run_override is None else dry_run_override
        return cls(
            root_dir=root_dir,
            dry_run=dry_run,
            llm_provider=os.environ.get("LLM_PROVIDER", "template").strip().lower(),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip(),
            openai_api_key=os.environ.get("OPENAI_API_KEY", "").strip(),
            openai_model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
            linkedin_access_token=os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip(),
            linkedin_org_urn=os.environ.get("LINKEDIN_ORG_URN", "").strip(),
            x_access_token=os.environ.get("X_ACCESS_TOKEN", "").strip(),
            meta_access_token=os.environ.get("META_ACCESS_TOKEN", "").strip(),
            ig_account_id=os.environ.get("IG_ACCOUNT_ID", "").strip(),
            media_public_base_url=os.environ.get("MEDIA_PUBLIC_BASE_URL", "").strip(),
            slack_webhook_url=os.environ.get("SLACK_WEBHOOK_URL", "").strip(),
        )
