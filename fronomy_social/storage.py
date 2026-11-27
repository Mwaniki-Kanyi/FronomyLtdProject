"""SQLite persistence for post deduplication, pillar cooldowns, and engagement weights."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


def compute_content_hash(platform: str, text: str) -> str:
    normalized = " ".join(text.strip().lower().split())
    return hashlib.sha256(f"{platform}:{normalized}".encode("utf-8")).hexdigest()


class PostStore:
    """Manages autonomous posting history and topic rotation analytics in SQLite."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    post_date TEXT NOT NULL,
                    pillar TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    content TEXT NOT NULL,
                    status TEXT NOT NULL,
                    external_id TEXT DEFAULT '',
                    error_message TEXT DEFAULT '',
                    telemetry_period TEXT DEFAULT '',
                    impressions INTEGER DEFAULT 0,
                    engagements INTEGER DEFAULT 0
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_hash ON posts(content_hash)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_date_platform ON posts(post_date, platform)"
            )

    def is_duplicate(self, content_hash: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM posts
                WHERE content_hash = ? AND status IN ('published', 'dry_run')
                LIMIT 1
                """,
                (content_hash,),
            ).fetchone()
            return row is not None

    def was_posted_today(self, post_date: str, platform: str, include_dry_run: bool = False) -> bool:
        statuses = ("published", "dry_run") if include_dry_run else ("published",)
        placeholders = ",".join("?" for _ in statuses)
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT 1 FROM posts
                WHERE post_date = ? AND platform = ? AND status IN ({placeholders})
                LIMIT 1
                """,
                (post_date, platform, *statuses),
            ).fetchone()
            return row is not None

    def was_pillar_used_recently(
        self,
        pillar: str,
        cooldown_days: int,
        reference_date: date,
    ) -> bool:
        cutoff = (reference_date - timedelta(days=cooldown_days)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM posts
                WHERE pillar = ? AND post_date > ? AND status = 'published'
                LIMIT 1
                """,
                (pillar, cutoff),
            ).fetchone()
            return row is not None

    def record_post(
        self,
        *,
        post_date: str,
        pillar: str,
        platform: str,
        content: str,
        status: str,
        external_id: str = "",
        error_message: str = "",
        telemetry_period: str = "",
    ) -> int:
        content_hash = compute_content_hash(platform, content)
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO posts (
                    created_at, post_date, pillar, platform, content_hash,
                    content, status, external_id, error_message, telemetry_period
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    post_date,
                    pillar,
                    platform,
                    content_hash,
                    content,
                    status,
                    external_id,
                    error_message,
                    telemetry_period,
                ),
            )
            return int(cur.lastrowid)

    def get_recent_summaries(self, limit: int = 8) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT post_date, pillar, platform, substr(content, 1, 120) AS snippet
                FROM posts
                WHERE status IN ('published', 'dry_run')
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [
                f"{r['post_date']} [{r['platform']}/{r['pillar']}]: {r['snippet']}"
                for r in rows
            ]

    def get_pillar_scores(self, pillars: list[str]) -> dict[str, float]:
        """Return engagement-rate score per pillar for adaptive topic selection."""
        scores = {p: 1.0 for p in pillars}
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT pillar,
                       SUM(impressions) AS imp,
                       SUM(engagements) AS eng
                FROM posts
                WHERE status = 'published'
                GROUP BY pillar
                """
            ).fetchall()
            for r in rows:
                pillar = r["pillar"]
                if pillar in scores and r["imp"] and r["imp"] > 0:
                    rate = (r["eng"] or 0) / r["imp"]
                    scores[pillar] = 1.0 + round(rate * 10.0, 3)
        return scores
