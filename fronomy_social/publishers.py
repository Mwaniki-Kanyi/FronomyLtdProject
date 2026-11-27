"""Platform publishing adapters, Slack exception notifier, and safe Dry-Run outbox."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import RuntimeSettings


@dataclass(frozen=True)
class PublishResult:
    """Result of publishing (or simulating) a single platform post."""

    platform: str
    success: bool
    dry_run: bool
    external_id: str = ""
    preview_path: str = ""
    error: str = ""


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            ext_id = resp.headers.get("x-restli-id", "")
            data = json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}
            if ext_id and "id" not in data:
                data["id"] = ext_id
            return resp.status, data
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {err_body}") from exc


def notify_slack(webhook_url: str, title: str, message: str) -> bool:
    """Send an operational alert to Slack when OPSEC blocks or publish errors occur."""
    if not webhook_url:
        return False
    try:
        _http_post_json(
            webhook_url,
            {"text": f"*{title}*\n{message}"},
            {"Content-Type": "application/json"},
        )
        return True
    except Exception:
        return False


def publish_dry_run(
    *,
    outbox_dir: Path,
    post_date: str,
    pillar: str,
    platform: str,
    content: str,
    media_path: Path | None,
) -> PublishResult:
    outbox_dir.mkdir(parents=True, exist_ok=True)
    preview_file = outbox_dir / f"{post_date}_{pillar}_{platform}.json"
    payload = {
        "date": post_date,
        "pillar": pillar,
        "platform": platform,
        "character_count": len(content),
        "media_file": str(media_path) if media_path else None,
        "content": content,
    }
    preview_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return PublishResult(
        platform=platform,
        success=True,
        dry_run=True,
        external_id=f"dryrun:{preview_file.name}",
        preview_path=str(preview_file),
    )


def publish_linkedin(content: str, settings: RuntimeSettings) -> PublishResult:
    if not settings.linkedin_access_token or not settings.linkedin_org_urn:
        return PublishResult(
            platform="linkedin",
            success=False,
            dry_run=False,
            error="Missing LINKEDIN_ACCESS_TOKEN or LINKEDIN_ORG_URN.",
        )

    payload = {
        "author": settings.linkedin_org_urn,
        "commentary": content,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.linkedin_access_token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": "202411",
    }
    try:
        _, resp = _http_post_json("https://api.linkedin.com/rest/posts", payload, headers)
        return PublishResult(
            platform="linkedin",
            success=True,
            dry_run=False,
            external_id=str(resp.get("id", "")),
        )
    except Exception as exc:
        return PublishResult(platform="linkedin", success=False, dry_run=False, error=str(exc))


def publish_x(content: str, settings: RuntimeSettings) -> PublishResult:
    if not settings.x_access_token:
        return PublishResult(
            platform="x",
            success=False,
            dry_run=False,
            error="Missing X_ACCESS_TOKEN (OAuth 2.0 user context token).",
        )
    headers = {
        "Authorization": f"Bearer {settings.x_access_token}",
        "Content-Type": "application/json",
    }
    try:
        _, resp = _http_post_json("https://api.x.com/2/tweets", {"text": content}, headers)
        tweet_id = resp.get("data", {}).get("id", "")
        return PublishResult(
            platform="x",
            success=True,
            dry_run=False,
            external_id=str(tweet_id),
        )
    except Exception as exc:
        return PublishResult(platform="x", success=False, dry_run=False, error=str(exc))


def publish_instagram(
    content: str,
    media_filename: str | None,
    settings: RuntimeSettings,
) -> PublishResult:
    if not settings.meta_access_token or not settings.ig_account_id:
        return PublishResult(
            platform="instagram",
            success=False,
            dry_run=False,
            error="Missing META_ACCESS_TOKEN or IG_ACCOUNT_ID.",
        )
    if not settings.media_public_base_url or not media_filename:
        return PublishResult(
            platform="instagram",
            success=False,
            dry_run=False,
            error="Instagram publishing requires MEDIA_PUBLIC_BASE_URL and an approved image.",
        )

    image_url = f"{settings.media_public_base_url.rstrip('/')}/{urllib.parse.quote(media_filename)}"
    base = f"https://graph.facebook.com/v21.0/{settings.ig_account_id}"
    headers = {"Content-Type": "application/json"}

    try:
        _, creation = _http_post_json(
            f"{base}/media",
            {
                "image_url": image_url,
                "caption": content,
                "access_token": settings.meta_access_token,
            },
            headers,
        )
        creation_id = creation["id"]
        _, published = _http_post_json(
            f"{base}/media_publish",
            {
                "creation_id": creation_id,
                "access_token": settings.meta_access_token,
            },
            headers,
        )
        return PublishResult(
            platform="instagram",
            success=True,
            dry_run=False,
            external_id=str(published.get("id", creation_id)),
        )
    except Exception as exc:
        return PublishResult(platform="instagram", success=False, dry_run=False, error=str(exc))
