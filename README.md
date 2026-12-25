# Job Hunter — Automated Daily Job Search Pipeline

Automated job-search pipeline built for a 2026 B.E. CSE graduate targeting **entry-level, fresher, junior (0–1 YOE), intern, and apprentice** roles across **Bengaluru, Pune, and Remote (India)**.

Runs daily at **9:00 AM IST (`03:30 UTC`)** via GitHub Actions, deduplicates against `seen_jobs.json`, saves a Markdown digest under `reports/YYYY-MM-DD.md`, and optionally sends alerts to Discord, Telegram, or Email.

## Target Tracks
1. **AI Security / Security Automation** *(High Priority)* — AI Security, Security Automation, Detection Engineering, Trust & Safety
2. **AI / GenAI / LLM Engineering** — AI/GenAI/LLM/ML Engineer, FastAPI/Python Backend, RAG, LangChain/LangGraph, MCP
3. **Cybersecurity (AppSec / SOC / Cloud Security)** — SOC Analyst L1, Junior Security Analyst, AppSec, Cloud Security, VAPT Intern

Each matched job is scored (`0–100`) and tagged with the best resume to submit:
- `AI Resume (Vishwakalyan-Patil.pdf)`
- `Cybersecurity Resume (Vishwakalyan_Patil (4).pdf)`

## Project Structure
```text
.
├── .github/workflows/daily_jobs.yml
├── job_hunter/
│   ├── __init__.py
│   ├── config.py      # Tracks, keyword weights, locations, exclusion filters, ATS boards
│   ├── fetcher.py     # Last-24h fetcher (Remotive, Arbeitnow, Himalayas, Jobicy, Greenhouse, Lever, Ashby, optional Adzuna/JSearch)
│   ├── matcher.py     # Deduplication, <2 YOE filter, weighted 0-100 scoring, resume tagging
│   ├── storage.py     # Persistent seen_jobs.json store
│   ├── notifier.py    # Markdown report + Discord / Telegram / SMTP dispatch
│   └── main.py        # Pipeline orchestrator
├── reports/           # Generated daily Markdown digests (YYYY-MM-DD.md)
├── main.py            # Root CLI launcher
├── seen_jobs.json     # Deduplication state committed by GitHub Actions
├── requirements.txt
└── .env.example
```

## Local Setup & Dry Run
```bash
pip install -r requirements.txt
cp .env.example .env   # optional: add API keys / webhook secrets
python main.py --dry-run
```

Useful CLI flags:
- `--dry-run`: Fetches, scores, and writes `reports/YYYY-MM-DD.md` without sending external notifications or modifying `seen_jobs.json`.
- `--hours 24`: Lookback window in hours (default `24`).
- `--min-score 25`: Minimum score threshold out of 100 (default `25`).
- `--limit 30`: Maximum jobs included per digest (default `30`).

## GitHub Actions Setup
1. Push this repository to a **private GitHub repository**.
2. Go to **Settings → Secrets and variables → Actions → New repository secret** and add any notification or API secrets you want to use:
   - **Discord:** `DISCORD_WEBHOOK_URL`
   - **Telegram:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - **Email (SMTP):** `SMTP_USER`, `SMTP_PASS` (use an App Password for Gmail), `NOTIFY_EMAIL` (optional `SMTP_HOST`, `SMTP_PORT`)
   - **Optional Job APIs:** `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `JSEARCH_API_KEY` (public ATS + Remotive + Arbeitnow work with zero secrets)
3. Ensure **Settings → Actions → General → Workflow permissions** allows **Read and write permissions** so the workflow can commit updated `seen_jobs.json` and `reports/`.
4. Test manually anytime from the **Actions** tab → **Daily Job Search Digest** → **Run workflow**.

## Customizing Keywords & Boards
Edit `job_hunter/config.py`:
- Add/adjust weighted keywords or target titles inside `TRACKS`.
- Add company slugs to `GREENHOUSE_BOARDS`, `LEVER_BOARDS`, or `ASHBY_BOARDS`.
- Update `TARGET_CITIES` or `EXCLUDE_TITLE_PATTERNS` as your criteria evolve.
