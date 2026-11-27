"""Unit tests for Fronomy Limited autonomous social media workflow."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from fronomy_social.config import BrandConfig
from fronomy_social.generator import select_pillar
from fronomy_social.opsec import strip_jpeg_exif, validate_post_content
from fronomy_social.pipeline import run_once
from fronomy_social.storage import PostStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class OpsecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.brand = BrandConfig.from_file(PROJECT_ROOT / "config" / "brand_config.json")

    def test_blocks_decimal_and_dms_coordinates(self) -> None:
        decimal_post = (
            "Fronomy drones detected illegal clearing near -1.2921, 36.8219 on a coffee farm."
        )
        res = validate_post_content(decimal_post, "linkedin", self.brand)
        self.assertFalse(res.passed)
        self.assertTrue(any("GPS" in r for r in res.reasons))

        dms_post = "Patrol alert logged at 1°17'31\"S 36°49'19\"E in mixed farm forest."
        res_dms = validate_post_content(dms_post, "linkedin", self.brand)
        self.assertFalse(res_dms.passed)

    def test_blocks_forbidden_terms_and_length(self) -> None:
        bad = "Sharing our weekly patrol schedule and blind spot map for small farms."
        res = validate_post_content(bad, "linkedin", self.brand)
        self.assertFalse(res.passed)
        self.assertTrue(any("forbidden" in r.lower() for r in res.reasons))

        too_long_x = "A" * 285
        res_x = validate_post_content(too_long_x, "x", self.brand)
        self.assertFalse(res_x.passed)

    def test_allows_clean_aggregated_post(self) -> None:
        clean = (
            "This week Fronomy drones surveyed 1,840 hectares across 42 small and medium farms, "
            "keeping 98.4% of farm-forest canopy intact. #ClimateTech #Agroforestry"
        )
        res = validate_post_content(clean, "x", self.brand)
        self.assertTrue(res.passed, msg=res.reasons)

    def test_strip_jpeg_exif_removes_app1_and_com(self) -> None:
        soi = b"\xff\xd8"
        app0_body = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        app0 = b"\xff\xe0" + (len(app0_body) + 2).to_bytes(2, "big") + app0_body
        app1_body = b"Exif\x00\x00GPS_LAT_SECRET"
        app1 = b"\xff\xe1" + (len(app1_body) + 2).to_bytes(2, "big") + app1_body
        com_body = b"SECRET_FARM_COMMENT"
        com = b"\xff\xfe" + (len(com_body) + 2).to_bytes(2, "big") + com_body
        sos = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\xab\xcd\xff\xd9"

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "dirty.jpg"
            dst = Path(tmp) / "clean.jpg"
            src.write_bytes(soi + app0 + app1 + com + sos)

            strip_jpeg_exif(src, dst)
            cleaned = dst.read_bytes()

            self.assertTrue(cleaned.startswith(b"\xff\xd8"))
            self.assertIn(b"JFIF", cleaned)
            self.assertNotIn(b"GPS_LAT_SECRET", cleaned)
            self.assertNotIn(b"SECRET_FARM_COMMENT", cleaned)
            self.assertTrue(cleaned.endswith(b"\xff\xd9"))


class PipelineTests(unittest.TestCase):
    def _make_workspace(self, tmp_dir: Path) -> Path:
        shutil.copytree(PROJECT_ROOT / "config", tmp_dir / "config")
        shutil.copytree(PROJECT_ROOT / "data", tmp_dir / "data")
        return tmp_dir

    def test_select_pillar_schedule_and_force(self) -> None:
        brand = BrandConfig.from_file(PROJECT_ROOT / "config" / "brand_config.json")
        with tempfile.TemporaryDirectory() as tmp:
            store = PostStore(Path(tmp) / "state.db")
            # 2026-11-25 is Wednesday (weekday=2 -> agroforestry_coexistence)
            self.assertEqual(
                select_pillar(date(2026, 11, 25), brand, store),
                "agroforestry_coexistence",
            )
            # 2026-11-26 is Thursday (unscheduled)
            self.assertIsNone(select_pillar(date(2026, 11, 26), brand, store))
            self.assertIsNotNone(
                select_pillar(date(2026, 11, 26), brand, store, force_any_day=True)
            )

    def test_end_to_end_dry_run_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_workspace(Path(tmp))
            target = date(2026, 11, 25)  # Wednesday

            first = run_once(root_dir=root, target_date=target, dry_run_override=True)
            self.assertFalse(first["skipped"])
            self.assertEqual(first["pillar"], "agroforestry_coexistence")
            self.assertEqual(len(first["results"]), 3)
            self.assertTrue(all(r["success"] for r in first["results"]))

            outbox_files = list((root / "outbox").glob("*.json"))
            self.assertEqual(len(outbox_files), 3)

            # Second run on the same date should skip already-processed platforms
            second = run_once(root_dir=root, target_date=target, dry_run_override=True)
            self.assertEqual(len(second["results"]), 0)

            # Verify JSON preview payload is readable and valid
            sample_preview = json.loads(outbox_files[0].read_text(encoding="utf-8"))
            self.assertIn("content", sample_preview)
            self.assertEqual(sample_preview["pillar"], "agroforestry_coexistence")


if __name__ == "__main__":
    unittest.main()
