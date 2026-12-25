"""Filter, deduplicate, and score fetched jobs against the 3 target tracks."""

from __future__ import annotations

import re
from dataclasses import dataclass

from job_hunter.config import (
    AI_RESUME,
    CYBER_RESUME,
    ENTRY_TITLE_SIGNALS,
    EXCLUDE_TITLE_PATTERNS,
    INDIA_OR_GLOBAL_REMOTE_HINTS,
    NON_ELIGIBLE_REGION_HINTS,
    TARGET_CITIES,
    TRACKS,
    TrackConfig,
)
from job_hunter.fetcher import RawJob

EXPERIENCE_RANGE_RE = re.compile(r"\b(\d+)\s*(?:-|to)\s*(\d+)\s*(?:years?|yrs?)\b", re.I)
EXPERIENCE_MIN_RE = re.compile(r"\b(\d+)\s*\+\s*(?:years?|yrs?)\b", re.I)
EXPERIENCE_EXACT_RE = re.compile(r"\b(\d+)\s*(?:years?|yrs?)\s+(?:of\s+)?experience\b", re.I)


@dataclass
class MatchedJob:
    """Scored and classified job ready for reporting."""

    track: str
    company: str
    title: str
    location: str
    score: int
    recommended_resume: str
    matched_keywords: list[str]
    apply_url: str
    source: str
    posted_at: str


def normalize_url(url: str) -> str:
    return url.split("?")[0].rstrip("/").lower()


def normalize_pair(company: str, title: str) -> str:
    clean = lambda s: re.sub(r"\s+", " ", s.strip().lower())
    return f"{clean(company)}::{clean(title)}"


def has_term(text: str, term: str) -> bool:
    """Match a keyword or phrase on word boundaries."""
    return bool(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text))


def is_location_eligible(location: str, description: str) -> bool:
    """Allow Bengaluru, Pune, or India/APAC/Global Remote roles; exclude US/EU-only."""
    loc_low = (location or "").lower()
    desc_head = (description or "")[:1500].lower()
    combined = f"{loc_low} {desc_head}"

    if any(city in loc_low for city in TARGET_CITIES):
        return True

    if "remote" in loc_low or "anywhere" in loc_low or "worldwide" in loc_low:
        if any(hint in combined for hint in NON_ELIGIBLE_REGION_HINTS):
            return False
        if any(hint in loc_low for hint in INDIA_OR_GLOBAL_REMOTE_HINTS):
            return True
        if loc_low.strip() in ("remote", "fully remote"):
            return True
        if "india" in combined:
            return True
        return False

    if "india" in loc_low and any(city in combined for city in (*TARGET_CITIES, "remote")):
        return True
    return False


def requires_two_plus_yoe(title: str, description: str) -> bool:
    """Return True if posting requires >= 2 years experience without entry signals in title."""
    title_low = title.lower()
    if any(has_term(title_low, sig) for sig in ENTRY_TITLE_SIGNALS):
        return False

    text = f"{title_low} {description[:3500].lower()}"
    for lo, _hi in EXPERIENCE_RANGE_RE.findall(text):
        if int(lo) >= 2:
            return True
    for num in EXPERIENCE_MIN_RE.findall(text):
        if int(num) >= 2:
            return True
    for num in EXPERIENCE_EXACT_RE.findall(text):
        if int(num) >= 2:
            return True
    return False


def is_excluded_title(title: str) -> bool:
    low = title.lower()
    return any(re.search(pat, low) for pat in EXCLUDE_TITLE_PATTERNS)


def _score_track(job: RawJob, track: TrackConfig) -> tuple[int, list[str]]:
    title_low = job.title.lower()
    text_low = f"{title_low} {job.description[:4000].lower()}"

    title_hits = [t for t in track.titles if has_term(title_low, t)]
    kw_hits = [(kw, w) for kw, w in track.keywords.items() if has_term(text_low, kw)]

    if not title_hits and len(kw_hits) < 2:
        return 0, []

    if track.name == "AI Security / Security Automation" and not title_hits:
        sec_specific = {
            "ai security", "llm security", "security automation", "threat detection",
            "detection engineer", "detection engineering", "soar", "siem",
            "mitre", "mitre att&ck", "trust & safety", "trust and safety",
            "ioc", "abuseipdb", "cve", "nvd",
        }
        if not any(kw in sec_specific for kw, _ in kw_hits):
            return 0, []

    # Generic "software engineer" / "backend engineer" titles need real track keyword overlap
    if title_hits and set(title_hits).issubset({"software engineer", "backend engineer"}) and len(kw_hits) < 2:
        return 0, []

    score = 20 if title_hits else 0
    score += min(55, sum(w for _, w in kw_hits))
    if any(has_term(title_low, sig) for sig in ENTRY_TITLE_SIGNALS):
        score += 15
    if any(city in job.location.lower() for city in TARGET_CITIES):
        score += 5
    score += track.priority_bonus

    matched = sorted({*title_hits, *(kw for kw, _ in kw_hits)})
    return min(100, score), matched


def _choose_resume(track: TrackConfig, matched_keywords: list[str]) -> str:
    if track.name != "AI Security / Security Automation":
        return track.default_resume
    ai_signals = {"python", "fastapi", "langchain", "langgraph", "mcp", "ai security", "llm security"}
    sec_signals = {"mitre", "mitre att&ck", "siem", "soar", "cve", "nvd", "abuseipdb", "ioc", "detection"}
    ai_count = sum(1 for k in matched_keywords if k in ai_signals)
    sec_count = sum(1 for k in matched_keywords if k in sec_signals)
    return AI_RESUME if ai_count > sec_count else CYBER_RESUME


def filter_and_score_jobs(raw_jobs: list[RawJob], min_score: int = 25) -> list[MatchedJob]:
    """Filter, deduplicate within batch, score 0-100, and return sorted MatchedJobs."""
    seen_urls: set[str] = set()
    seen_pairs: set[str] = set()
    results: list[MatchedJob] = []

    for job in raw_jobs:
        if not job.title or not job.apply_url:
            continue
        if is_excluded_title(job.title):
            continue
        if not is_location_eligible(job.location, job.description):
            continue
        if requires_two_plus_yoe(job.title, job.description):
            continue

        norm_u = normalize_url(job.apply_url)
        norm_p = normalize_pair(job.company, job.title)
        if norm_u in seen_urls or norm_p in seen_pairs:
            continue

        best_score = 0
        best_track: TrackConfig | None = None
        best_kws: list[str] = []

        for track in TRACKS:
            sc, kws = _score_track(job, track)
            if sc > best_score:
                best_score = sc
                best_track = track
                best_kws = kws

        if not best_track or best_score < min_score:
            continue

        seen_urls.add(norm_u)
        seen_pairs.add(norm_p)

        results.append(
            MatchedJob(
                track=best_track.name,
                company=job.company,
                title=job.title,
                location=job.location or "Remote",
                score=best_score,
                recommended_resume=_choose_resume(best_track, best_kws),
                matched_keywords=best_kws[:8],
                apply_url=job.apply_url,
                source=job.source,
                posted_at=job.posted_at.strftime("%Y-%m-%d %H:%M UTC") if job.posted_at else "Recent",
            )
        )

    results.sort(key=lambda m: (m.score, m.posted_at), reverse=True)
    return results
