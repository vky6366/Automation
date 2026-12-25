"""Format daily job digests and send via Discord, Telegram, SMTP, and Markdown."""

from __future__ import annotations

import os
import smtplib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import requests

from job_hunter.config import TRACKS
from job_hunter.matcher import MatchedJob

IST = timezone(timedelta(hours=5, minutes=30))


def _chunk_text(text: str, max_len: int) -> list[str]:
    """Split text along newline boundaries so each chunk fits max_len."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current:
                chunks.append("".join(current))
                current, current_len = [], 0
            for i in range(0, len(line), max_len):
                chunks.append(line[i : i + max_len])
            continue
        if current_len + len(line) > max_len and current:
            chunks.append("".join(current))
            current, current_len = [], 0
        current.append(line)
        current_len += len(line)
    if current:
        chunks.append("".join(current))
    return chunks or [""]


def format_markdown_digest(
    jobs: list[MatchedJob],
    report_date: str,
    hours: int,
    dry_run: bool = False,
) -> str:
    """Render matched jobs grouped by track into a clean Markdown digest."""
    header_tag = " [DRY RUN]" if dry_run else ""
    lines = [
        f"# Daily Job Digest — {report_date}{header_tag}",
        "",
        f"**Window:** Last {hours} hours | **Total Matches:** {len(jobs)} | "
        "**Targets:** Bengaluru, Pune, Remote (India)",
        "",
    ]
    if not jobs:
        lines.extend([
            "No new matching entry-level roles were found in this window.",
            "",
        ])
        return "\n".join(lines)

    grouped: dict[str, list[MatchedJob]] = defaultdict(list)
    for job in jobs:
        grouped[job.track].append(job)

    for track in TRACKS:
        track_jobs = grouped.get(track.name, [])
        if not track_jobs:
            continue
        priority_note = " *(High Priority)*" if track.priority_bonus >= 15 else ""
        lines.append(f"## {track.name}{priority_note} ({len(track_jobs)})")
        lines.append("")
        for idx, job in enumerate(track_jobs, start=1):
            kws = ", ".join(job.matched_keywords) if job.matched_keywords else "Title match"
            lines.extend([
                f"### {idx}. {job.company} — {job.title}",
                f"- **Location:** {job.location}",
                f"- **Match Score:** {job.score}/100",
                f"- **Recommended Resume:** `{job.recommended_resume}`",
                f"- **Matched Keywords:** {kws}",
                f"- **Source / Posted:** {job.source} ({job.posted_at})",
                f"- **Direct Apply Link:** {job.apply_url}",
                "",
            ])

    return "\n".join(lines)


def write_markdown_report(content: str, reports_dir: Path, report_date: str) -> Path:
    """Always persist the daily Markdown digest under reports/YYYY-MM-DD.md."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_path = reports_dir / f"{report_date}.md"
    out_path.write_text(content, encoding="utf-8")
    return out_path


def send_discord(content: str, webhook_url: str) -> None:
    for chunk in _chunk_text(content, 1900):
        resp = requests.post(webhook_url, json={"content": chunk}, timeout=15)
        resp.raise_for_status()


def send_telegram(content: str, bot_token: str, chat_id: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    for chunk in _chunk_text(content, 3900):
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
            timeout=15,
        )
        resp.raise_for_status()


def send_email(content: str, subject: str, user: str, password: str, to_addr: str) -> None:
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_addr
    msg.set_content(content)

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=20) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)


def notify_all(
    jobs: list[MatchedJob],
    reports_dir: Path,
    hours: int = 24,
    dry_run: bool = False,
) -> Path:
    """Write the Markdown digest and dispatch configured notification channels."""
    report_date = datetime.now(IST).strftime("%Y-%m-%d")
    markdown = format_markdown_digest(jobs, report_date=report_date, hours=hours, dry_run=dry_run)
    report_path = write_markdown_report(markdown, reports_dir=reports_dir, report_date=report_date)

    if dry_run:
        print(f"[DRY RUN] Wrote digest to {report_path}; skipped external notifications.")
        return report_path

    if not jobs:
        print(f"No new jobs found; wrote empty digest to {report_path}.")
        return report_path

    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if discord_url:
        try:
            send_discord(markdown, discord_url)
            print("Sent digest to Discord.")
        except Exception as exc:
            print(f"Discord notification failed: {exc}")

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat:
        try:
            send_telegram(markdown, tg_token, tg_chat)
            print("Sent digest to Telegram.")
        except Exception as exc:
            print(f"Telegram notification failed: {exc}")

    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    notify_email = os.getenv("NOTIFY_EMAIL", "").strip()
    if smtp_user and smtp_pass and notify_email:
        try:
            send_email(
                markdown,
                subject=f"Daily Job Digest ({report_date}) — {len(jobs)} Matches",
                user=smtp_user,
                password=smtp_pass,
                to_addr=notify_email,
            )
            print(f"Sent digest email to {notify_email}.")
        except Exception as exc:
            print(f"Email notification failed: {exc}")

    return report_path
