"""Autonomous orchestrator and continuous scheduler for Fronomy Limited."""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .config import BrandConfig, RuntimeSettings
from .generator import generate_platform_posts, select_pillar
from .opsec import strip_jpeg_exif, validate_post_content
from .publishers import (
    PublishResult,
    notify_slack,
    publish_dry_run,
    publish_instagram,
    publish_linkedin,
    publish_x,
)
from .storage import PostStore, compute_content_hash

logger = logging.getLogger("fronomy_social")


def _select_clean_media(
    *,
    root_dir: Path,
    pillar: str,
    require_approved: bool,
) -> Path | None:
    manifest_path = root_dir / "data" / "media_manifest.json"
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for asset in manifest.get("assets", []):
        if asset.get("pillar") != pillar:
            continue
        if require_approved and not asset.get("approved_for_public", False):
            continue
        src = root_dir / asset["file"]
        if not src.exists():
            continue
        dest = root_dir / "data" / "processed_media" / src.name
        return strip_jpeg_exif(src, dest)
    return None


def run_once(
    *,
    root_dir: Path,
    target_date: date | None = None,
    platforms: list[str] | None = None,
    telemetry_path: Path | None = None,
    dry_run_override: bool | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Execute one autonomous content-generation, OPSEC, and publishing cycle."""
    today = target_date or datetime.now(timezone.utc).date()
    date_str = today.isoformat()

    brand_config = BrandConfig.from_file(root_dir / "config" / "brand_config.json")
    settings = RuntimeSettings.from_env(root_dir, dry_run_override=dry_run_override)
    store = PostStore(root_dir / "data" / "state.db")

    telemetry_file = telemetry_path or (root_dir / "data" / "sample_telemetry.json")
    telemetry = json.loads(telemetry_file.read_text(encoding="utf-8"))
    telemetry_period = str(telemetry.get("reporting_period", date_str))

    pillar = select_pillar(today, brand_config, store, force_any_day=force)
    if pillar is None:
        logger.info("No scheduled pillar for %s (weekday=%s). Skipping.", date_str, today.weekday())
        return {"date": date_str, "skipped": True, "reason": "non_scheduled_day", "results": []}

    target_platforms = platforms or ["linkedin", "x", "instagram"]
    recent = store.get_recent_summaries(limit=8)
    drafts = generate_platform_posts(
        pillar=pillar,
        telemetry=telemetry,
        brand_config=brand_config,
        settings=settings,
        recent_summaries=recent,
    )

    clean_media = _select_clean_media(
        root_dir=root_dir,
        pillar=pillar,
        require_approved=brand_config.require_approved_media,
    )

    results: list[PublishResult] = []
    for platform in target_platforms:
        copy = drafts.get(platform, "")
        if not copy:
            continue

        if store.was_posted_today(date_str, platform, include_dry_run=settings.dry_run) and not force:
            logger.info("Already processed %s for %s. Skipping duplicate run.", platform, date_str)
            continue

        opsec_check = validate_post_content(copy, platform, brand_config)
        if not opsec_check.passed:
            reason = "; ".join(opsec_check.reasons)
            logger.warning("OPSEC gate blocked %s/%s: %s", platform, pillar, reason)
            store.record_post(
                post_date=date_str,
                pillar=pillar,
                platform=platform,
                content=copy,
                status="blocked",
                error_message=reason,
                telemetry_period=telemetry_period,
            )
            notify_slack(
                settings.slack_webhook_url,
                f"Fronomy Social OPSEC Block ({platform})",
                f"Date: {date_str}\nPillar: {pillar}\nReason: {reason}",
            )
            results.append(PublishResult(platform=platform, success=False, dry_run=settings.dry_run, error=reason))
            continue

        content_hash = compute_content_hash(platform, copy)
        if store.is_duplicate(content_hash) and not force:
            logger.info("Skipping identical historical content for %s.", platform)
            continue

        if settings.dry_run:
            res = publish_dry_run(
                outbox_dir=root_dir / "outbox",
                post_date=date_str,
                pillar=pillar,
                platform=platform,
                content=copy,
                media_path=clean_media,
            )
        elif platform == "linkedin":
            res = publish_linkedin(copy, settings)
        elif platform == "x":
            res = publish_x(copy, settings)
        elif platform == "instagram":
            res = publish_instagram(copy, clean_media.name if clean_media else None, settings)
        else:
            res = PublishResult(platform=platform, success=False, dry_run=False, error=f"Unknown platform {platform}")

        status = "dry_run" if res.dry_run and res.success else ("published" if res.success else "failed")
        store.record_post(
            post_date=date_str,
            pillar=pillar,
            platform=platform,
            content=copy,
            status=status,
            external_id=res.external_id,
            error_message=res.error,
            telemetry_period=telemetry_period,
        )
        if not res.success:
            notify_slack(
                settings.slack_webhook_url,
                f"Fronomy Social Publish Failure ({platform})",
                f"Date: {date_str}\nPillar: {pillar}\nError: {res.error}",
            )
        results.append(res)

    return {
        "date": date_str,
        "pillar": pillar,
        "dry_run": settings.dry_run,
        "skipped": False,
        "results": [res.__dict__ for res in results],
    }


def run_daemon(
    *,
    root_dir: Path,
    check_interval_sec: int = 300,
    dry_run_override: bool | None = None,
) -> None:
    """Continuously wake up and publish autonomously at the configured UTC hour."""
    brand_config = BrandConfig.from_file(root_dir / "config" / "brand_config.json")
    logger.info(
        "Starting Fronomy autonomous social daemon (publish_hour_utc=%02d, interval=%ss).",
        brand_config.publish_hour_utc,
        check_interval_sec,
    )
    while True:
        now = datetime.now(timezone.utc)
        if now.hour >= brand_config.publish_hour_utc:
            try:
                summary = run_once(
                    root_dir=root_dir,
                    target_date=now.date(),
                    dry_run_override=dry_run_override,
                )
                if not summary["skipped"]:
                    logger.info("Cycle complete: %s", json.dumps(summary))
            except Exception as exc:
                logger.exception("Unhandled error in autonomous daemon cycle: %s", exc)
        time.sleep(check_interval_sec)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fronomy_social",
        description="Fronomy Limited autonomous social media workflow",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Run one cycle and exit (default).")
    mode.add_argument("--daemon", action="store_true", help="Run continuously on schedule.")

    dry = parser.add_mutually_exclusive_group()
    dry.add_argument("--dry-run", action="store_true", help="Write previews to outbox/ instead of posting live.")
    dry.add_argument("--live", action="store_true", help="Override DRY_RUN env and publish live.")

    parser.add_argument("--force", action="store_true", help="Run even on unscheduled weekdays or repeated dates.")
    parser.add_argument("--date", help="Target date YYYY-MM-DD (UTC) for --once.")
    parser.add_argument("--platforms", nargs="+", choices=["linkedin", "x", "instagram"], help="Subset of platforms.")
    parser.add_argument("--telemetry", type=Path, help="Path to telemetry JSON file.")
    parser.add_argument("--check-interval", type=int, default=300, help="Daemon poll interval in seconds.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Workspace root directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = build_parser().parse_args(argv)

    dry_override: bool | None = None
    if args.dry_run:
        dry_override = True
    elif args.live:
        dry_override = False

    if args.daemon:
        run_daemon(
            root_dir=args.root,
            check_interval_sec=args.check_interval,
            dry_run_override=dry_override,
        )
        return 0

    target_date = date.fromisoformat(args.date) if args.date else None
    summary = run_once(
        root_dir=args.root,
        target_date=target_date,
        platforms=args.platforms,
        telemetry_path=args.telemetry,
        dry_run_override=dry_override,
        force=args.force,
    )
    print(json.dumps(summary, indent=2))
    return 0
