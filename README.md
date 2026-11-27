# Fronomy Limited — Autonomous Social Media Posting Workflow

An autonomous Python social media publishing pipeline built for **Fronomy Limited**, a climate startup using drones to help reduce illegal deforestation by loggers in small- and medium-scale mixed agricultural and forest farms.

## Key Capabilities

- **Autonomous Scheduling & Cloud Cron:** Run continuously via the built-in Python scheduler (`python -m fronomy_social --daemon`) or serverless via `.github/workflows/autonomous_social.yml`.
- **Telemetry-Grounded Content Generation:** Pulls aggregated, non-sensitive drone patrol metrics (`data/sample_telemetry.json` or your live export) and rotates across 4 domain pillars (Field Impact, Agroforestry Co-existence, Drone & AI Tech, Climate Policy). Works with **Gemini**, **OpenAI**, or **offline deterministic templates**.
- **Geospatial OPSEC Guardrails (`fronomy_social/opsec.py`):**
  - Blocks posts containing GPS coordinates (decimal or DMS), UTM/MGRS grids, parcel IDs, patrol schedules, or sensitive operational terms so illegal loggers cannot target partner farms.
  - Automatically strips JPEG EXIF/GPS metadata (`APP1`–`APP15` / `COM`) in pure Python before media publishing.
- **SQLite State & Deduplication (`fronomy_social/storage.py`):** Prevents duplicate posts, enforces topic cooldowns, and logs every post attempt.
- **Multi-Platform Publishing (`fronomy_social/publishers.py`):** Supports **LinkedIn**, **X (Twitter)**, and **Instagram (Meta Graph API)**, plus **Slack** exception alerts and safe **Dry-Run** previews to `outbox/`.

## Project Structure

```text
FronomyLtdProject/
├── config/
│   └── brand_config.json          # Brand voice, schedule, hashtags, OPSEC rules
├── data/
│   ├── sample_telemetry.json      # Aggregated farm-forest patrol telemetry
│   └── media_manifest.json        # Approved media metadata pool
├── fronomy_social/
│   ├── __init__.py
│   ├── __main__.py                # `python -m fronomy_social` entry point
│   ├── config.py                  # Config & environment loader
│   ├── opsec.py                   # Geospatial OPSEC filter + pure-Python EXIF stripper
│   ├── storage.py                 # SQLite history, deduplication, and analytics state
│   ├── generator.py               # Gemini / OpenAI / template content generator
│   ├── publishers.py              # LinkedIn, X, Instagram, Slack, and DryRun adapters
│   └── pipeline.py                # Autonomous orchestrator + daemon scheduler
├── tests/
│   └── test_workflow.py           # Standard-library unittest suite
├── .github/workflows/
│   └── autonomous_social.yml      # GitHub Actions scheduled autonomous runner
├── .env.example
├── requirements.txt
└── README.md
```

## Quick Start (Python 3.10+ Standard Library)

Core execution, dry-run mode, EXIF stripping, and tests require **zero external packages**.

1. **Run unit tests:**
   ```powershell
   python -m unittest discover -s tests -v
   ```

2. **Run one autonomous cycle in safe Dry-Run mode:**
   ```powershell
   python -m fronomy_social --once --dry-run
   ```
   Generated posts will be validated by the OPSEC gate, logged to `data/state.db`, and saved as JSON + Markdown previews under `outbox/`.

3. **Run continuously as an autonomous background scheduler:**
   ```powershell
   python -m fronomy_social --daemon --dry-run
   ```
   Remove `--dry-run` (or set `DRY_RUN=false` in `.env`) when ready to publish live.

## Going Live

1. Copy `.env.example` to `.env` and fill in your credentials (`GEMINI_API_KEY` or `OPENAI_API_KEY`, plus platform tokens for LinkedIn / X / Meta and optional `SLACK_WEBHOOK_URL`).
2. Keep `DRY_RUN=true` for 1–2 weeks to review generated previews in `outbox/`.
3. Flip `DRY_RUN=false` and run via Windows Task Scheduler, a Linux systemd service, or GitHub Actions (`.github/workflows/autonomous_social.yml`).
