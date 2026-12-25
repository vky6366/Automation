"""Fetch recent job postings (last N hours) from public APIs and ATS boards."""

from __future__ import annotations

import concurrent.futures
import html
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from job_hunter.config import ASHBY_BOARDS, GREENHOUSE_BOARDS, LEVER_BOARDS

USER_AGENT = "Mozilla/5.0 (compatible; JobHunterBot/1.0)"
REQUEST_TIMEOUT = 12


@dataclass
class RawJob:
    """Normalized job listing returned by any source fetcher."""

    company: str
    title: str
    location: str
    description: str
    apply_url: str
    source: str
    posted_at: datetime | None


def clean_html(raw: str) -> str:
    """Strip HTML tags and collapse whitespace."""
    text = html.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_iso_datetime(value: str | int | float | None) -> datetime | None:
    """Parse ISO-8601 strings or Unix timestamps into UTC-aware datetimes."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = value / 1000.0 if value > 1e12 else float(value)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_within_hours(posted_at: datetime | None, cutoff: datetime) -> bool:
    """Keep postings published at or after cutoff; drop undated stale listings."""
    if posted_at is None:
        return False
    return posted_at >= cutoff


def _get_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    try:
        resp = requests.get(url, params=params, headers=hdrs, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


def fetch_remotive(cutoff: datetime) -> list[RawJob]:
    data = _get_json("https://remotive.com/api/remote-jobs", params={"limit": 150})
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("jobs", []):
        posted = parse_iso_datetime(item.get("publication_date"))
        if not is_within_hours(posted, cutoff):
            continue
        loc = (item.get("candidate_required_location") or "Remote").strip()
        if "remote" not in loc.lower():
            loc = f"Remote ({loc})"
        jobs.append(
            RawJob(
                company=(item.get("company_name") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=loc,
                description=clean_html(item.get("description", "")),
                apply_url=(item.get("url") or "").strip(),
                source="Remotive",
                posted_at=posted,
            )
        )
    return jobs


def fetch_arbeitnow(cutoff: datetime) -> list[RawJob]:
    data = _get_json("https://www.arbeitnow.com/api/job-board-api")
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("data", []):
        posted = parse_iso_datetime(item.get("created_at"))
        if not is_within_hours(posted, cutoff):
            continue
        loc = (item.get("location") or "").strip()
        if item.get("remote") and "remote" not in loc.lower():
            loc = f"Remote ({loc})" if loc else "Remote"
        jobs.append(
            RawJob(
                company=(item.get("company_name") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=loc,
                description=clean_html(item.get("description", "")),
                apply_url=(item.get("url") or "").strip(),
                source="Arbeitnow",
                posted_at=posted,
            )
        )
    return jobs


def fetch_greenhouse_board(company: str, token: str, cutoff: datetime) -> list[RawJob]:
    data = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", params={"content": "true"})
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("jobs", []):
        posted = parse_iso_datetime(item.get("first_published") or item.get("updated_at"))
        if not is_within_hours(posted, cutoff):
            continue
        loc = ((item.get("location") or {}).get("name") or "").strip()
        jobs.append(
            RawJob(
                company=company,
                title=(item.get("title") or "").strip(),
                location=loc,
                description=clean_html(item.get("content", "")),
                apply_url=(item.get("absolute_url") or "").strip(),
                source="Greenhouse",
                posted_at=posted,
            )
        )
    return jobs


def fetch_lever_board(company: str, token: str, cutoff: datetime) -> list[RawJob]:
    data = _get_json(f"https://api.lever.co/v0/postings/{token}", params={"mode": "json"})
    if not isinstance(data, list):
        return []
    jobs: list[RawJob] = []
    for item in data:
        posted = parse_iso_datetime(item.get("createdAt"))
        if not is_within_hours(posted, cutoff):
            continue
        cats = item.get("categories") or {}
        loc = (cats.get("location") or item.get("workplaceType") or "").strip()
        jobs.append(
            RawJob(
                company=company,
                title=(item.get("text") or "").strip(),
                location=loc,
                description=clean_html(item.get("descriptionPlain") or item.get("description", "")),
                apply_url=(item.get("hostedUrl") or "").strip(),
                source="Lever",
                posted_at=posted,
            )
        )
    return jobs


def fetch_ashby_board(company: str, token: str, cutoff: datetime) -> list[RawJob]:
    data = _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("jobs", []):
        posted = parse_iso_datetime(item.get("publishedAt"))
        if not is_within_hours(posted, cutoff):
            continue
        loc = (item.get("location") or "").strip()
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"Remote ({loc})" if loc else "Remote"
        jobs.append(
            RawJob(
                company=company,
                title=(item.get("title") or "").strip(),
                location=loc,
                description=clean_html(item.get("descriptionPlain") or item.get("descriptionHtml", "")),
                apply_url=(item.get("jobUrl") or item.get("applyUrl") or "").strip(),
                source="Ashby",
                posted_at=posted,
            )
        )
    return jobs


def fetch_himalayas(cutoff: datetime) -> list[RawJob]:
    data = _get_json("https://himalayas.app/jobs/api", params={"limit": 100})
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("jobs", []):
        posted = parse_iso_datetime(item.get("pubDate"))
        if not is_within_hours(posted, cutoff):
            continue
        locs = item.get("locationRestrictions") or []
        loc = f"Remote ({', '.join(locs)})" if locs else "Remote (Worldwide)"
        jobs.append(
            RawJob(
                company=(item.get("companyName") or "").strip(),
                title=(item.get("title") or "").strip(),
                location=loc,
                description=clean_html(item.get("description") or item.get("excerpt", "")),
                apply_url=(item.get("applicationLink") or item.get("guid") or "").strip(),
                source="Himalayas",
                posted_at=posted,
            )
        )
    return jobs


def fetch_jobicy(cutoff: datetime) -> list[RawJob]:
    data = _get_json("https://jobicy.com/api/v2/remote-jobs", params={"count": 50})
    if not isinstance(data, dict):
        return []
    jobs: list[RawJob] = []
    for item in data.get("jobs", []):
        posted = parse_iso_datetime(item.get("pubDate"))
        if not is_within_hours(posted, cutoff):
            continue
        geo = (item.get("jobGeo") or "Anywhere").strip()
        jobs.append(
            RawJob(
                company=(item.get("companyName") or "").strip(),
                title=html.unescape((item.get("jobTitle") or "").strip()),
                location=f"Remote ({geo})",
                description=clean_html(item.get("jobDescription") or item.get("jobExcerpt", "")),
                apply_url=(item.get("url") or "").strip(),
                source="Jobicy",
                posted_at=posted,
            )
        )
    return jobs


def fetch_adzuna(cutoff: datetime) -> list[RawJob]:
    """Optional Adzuna India search (skipped gracefully if keys are unset)."""
    app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
    if not app_id or not app_key:
        return []

    queries = (
        "AI Engineer FastAPI LangChain",
        "SOC Analyst Cybersecurity Junior",
        "AI Security Engineer Automation",
    )
    jobs: list[RawJob] = []
    for what in queries:
        data = _get_json(
            "https://api.adzuna.com/v1/api/jobs/in/search/1",
            params={
                "app_id": app_id,
                "app_key": app_key,
                "results_per_page": 25,
                "what": what,
                "max_days_old": 2,
                "sort_by": "date",
            },
        )
        if not isinstance(data, dict):
            continue
        for item in data.get("results", []):
            posted = parse_iso_datetime(item.get("created"))
            if not is_within_hours(posted, cutoff):
                continue
            loc = ((item.get("location") or {}).get("display_name") or "India").strip()
            comp = ((item.get("company") or {}).get("display_name") or "Unknown").strip()
            jobs.append(
                RawJob(
                    company=comp,
                    title=(item.get("title") or "").strip(),
                    location=loc,
                    description=clean_html(item.get("description", "")),
                    apply_url=(item.get("redirect_url") or "").strip(),
                    source="Adzuna",
                    posted_at=posted,
                )
            )
    return jobs


def fetch_jsearch(cutoff: datetime) -> list[RawJob]:
    """Optional RapidAPI JSearch query (skipped gracefully if key is unset)."""
    api_key = os.getenv("JSEARCH_API_KEY", "").strip()
    if not api_key:
        return []

    queries = (
        "Junior AI GenAI Engineer Bengaluru Pune Remote India",
        "SOC Analyst Cybersecurity Fresher Bengaluru Pune Remote India",
        "AI Security Engineer Security Automation India",
    )
    jobs: list[RawJob] = []
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
    }
    for query in queries:
        data = _get_json(
            "https://jsearch.p.rapidapi.com/search",
            params={"query": query, "page": "1", "num_pages": "1", "date_posted": "today"},
            headers=headers,
        )
        if not isinstance(data, dict):
            continue
        for item in data.get("data", []):
            posted = parse_iso_datetime(item.get("job_posted_at_datetime_utc"))
            if posted and not is_within_hours(posted, cutoff):
                continue
            city = item.get("job_city") or ""
            country = item.get("job_country") or ""
            loc = "Remote (India)" if item.get("job_is_remote") else ", ".join(p for p in (city, country) if p)
            jobs.append(
                RawJob(
                    company=(item.get("employer_name") or "Unknown").strip(),
                    title=(item.get("job_title") or "").strip(),
                    location=loc or "India",
                    description=clean_html(item.get("job_description", "")),
                    apply_url=(item.get("job_apply_link") or "").strip(),
                    source="JSearch",
                    posted_at=posted or datetime.now(timezone.utc),
                )
            )
    return jobs


def fetch_all_jobs(hours: int = 24) -> list[RawJob]:
    """Fetch jobs from all configured public and optional API sources concurrently."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    tasks: list[tuple[Any, tuple[Any, ...]]] = [
        (fetch_remotive, (cutoff,)),
        (fetch_arbeitnow, (cutoff,)),
        (fetch_himalayas, (cutoff,)),
        (fetch_jobicy, (cutoff,)),
        (fetch_adzuna, (cutoff,)),
        (fetch_jsearch, (cutoff,)),
    ]
    for company, token in GREENHOUSE_BOARDS.items():
        tasks.append((fetch_greenhouse_board, (company, token, cutoff)))
    for company, token in LEVER_BOARDS.items():
        tasks.append((fetch_lever_board, (company, token, cutoff)))
    for company, token in ASHBY_BOARDS.items():
        tasks.append((fetch_ashby_board, (company, token, cutoff)))

    collected: list[RawJob] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fn, *args) for fn, args in tasks]
        for fut in concurrent.futures.as_completed(futures):
            try:
                collected.extend(fut.result())
            except Exception:
                continue
    return collected
