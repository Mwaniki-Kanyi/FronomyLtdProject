"""Geospatial OPSEC, brand safety, and pure-Python JPEG metadata stripping."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import BrandConfig

# Matches decimal GPS pairs with >=3 decimal places, e.g. "-1.2921, 36.8219"
DECIMAL_GPS_RE = re.compile(
    r"(?<!\d)[-+]?(?:[1-8]?\d\.\d{3,}|90\.0{3,})\s*[,;\s]\s*"
    r"[-+]?(?:1[0-7]\d\.\d{3,}|[1-9]?\d\.\d{3,}|180\.0{3,})(?!\d)"
)
# Matches DMS coordinates such as 1°17'31"S 36°49'19"E
DMS_GPS_RE = re.compile(
    r"\d{1,3}°\s*\d{1,2}['′]\s*(?:\d{1,2}(?:\.\d+)?[\"″])?\s*[NSns]?"
    r".{0,12}?\d{1,3}°\s*\d{1,2}['′]"
)
# Matches MGRS / military grid references like "37M BU 8021 6314"
MGRS_RE = re.compile(r"\b\d{1,2}[C-HJ-NP-X]\s+[A-Z]{2}\s+\d{4,}(?:\s+\d{4,})?\b")


@dataclass(frozen=True)
class OpsecResult:
    """Outcome of validating generated post text."""

    passed: bool
    reasons: list[str]


def validate_post_content(
    text: str,
    platform: str,
    brand_config: BrandConfig,
) -> OpsecResult:
    """Verify post copy obeys geospatial OPSEC, forbidden terms, and platform length limits."""
    reasons: list[str] = []
    cleaned = text.strip()

    if len(cleaned) < 30:
        reasons.append("Post body is shorter than 30 characters.")

    max_len = brand_config.platform_limits.get(platform, 2800)
    if len(cleaned) > max_len:
        reasons.append(f"Post exceeds {platform} limit ({len(cleaned)} > {max_len}).")

    if DECIMAL_GPS_RE.search(cleaned):
        reasons.append("Geospatial OPSEC block: decimal GPS coordinates detected.")
    if DMS_GPS_RE.search(cleaned):
        reasons.append("Geospatial OPSEC block: DMS coordinates detected.")
    if MGRS_RE.search(cleaned):
        reasons.append("Geospatial OPSEC block: MGRS grid reference detected.")

    lowered = cleaned.lower()
    for term in brand_config.forbidden_terms:
        if term in lowered:
            reasons.append(f"Operational OPSEC block: forbidden phrase '{term}' found.")

    return OpsecResult(passed=len(reasons) == 0, reasons=reasons)


def strip_jpeg_exif(source_path: Path, dest_path: Path) -> Path:
    """
    Remove APP1-APP15 (EXIF/GPS/XMP/IPTC) and COM metadata segments from a JPEG.

    Runs in pure Python without external dependencies; falls back to Pillow for
    non-JPEG formats if Pillow is installed.
    """
    raw = source_path.read_bytes()
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    if not raw.startswith(b"\xff\xd8"):
        try:
            from PIL import Image  # type: ignore
        except ImportError as exc:
            raise ValueError(
                f"{source_path.name} is not a JPEG and Pillow is not installed to strip metadata safely."
            ) from exc

        with Image.open(source_path) as img:
            clean = Image.new(img.mode, img.size)
            clean.putdata(list(img.getdata()))
            clean.save(dest_path)
        return dest_path

    out = bytearray(b"\xff\xd8")
    pos = 2
    total = len(raw)

    while pos < total:
        if raw[pos] != 0xFF:
            raise ValueError(f"Malformed JPEG marker at byte offset {pos}.")

        # Skip fill bytes (0xFF padding before marker)
        while pos < total and raw[pos] == 0xFF:
            pos += 1
        if pos >= total:
            break

        marker = raw[pos]
        pos += 1

        # Standalone markers without length field (RST0-RST7, EOI, TEM)
        if marker in {0x00, 0x01} or (0xD0 <= marker <= 0xD9):
            out.extend((0xFF, marker))
            if marker == 0xD9:  # EOI
                break
            continue

        # Start of Scan (0xDA): copy scan header + entropy-coded image data verbatim
        if marker == 0xDA:
            out.extend((0xFF, marker))
            out.extend(raw[pos:])
            break

        if pos + 2 > total:
            raise ValueError("Truncated JPEG segment length.")

        seg_len = int.from_bytes(raw[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > total:
            raise ValueError(f"Invalid JPEG segment length {seg_len} at offset {pos}.")

        # Strip APP1..APP15 (0xE1..0xEF) and COM (0xFE); preserve JFIF APP0 and frame tables
        if (0xE1 <= marker <= 0xEF) or marker == 0xFE:
            pos += seg_len
            continue

        out.extend((0xFF, marker))
        out.extend(raw[pos : pos + seg_len])
        pos += seg_len

    dest_path.write_bytes(bytes(out))
    return dest_path
