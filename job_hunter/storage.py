"""Persistent deduplication store backed by seen_jobs.json."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from job_hunter.matcher import MatchedJob, normalize_pair, normalize_url

DEFAULT_RETENTION_DAYS = 90


class SeenJobsStore:
    """Tracks previously reported URLs and (company, title) pairs."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.urls: dict[str, str] = {}
        self.pairs: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.urls = dict(data.get("urls", {}))
            self.pairs = dict(data.get("pairs", {}))
        except Exception:
            self.urls = {}
            self.pairs = {}

    def filter_unseen(self, jobs: list[MatchedJob]) -> list[MatchedJob]:
        """Return only jobs not previously recorded in seen_jobs.json."""
        unseen: list[MatchedJob] = []
        for job in jobs:
            u = normalize_url(job.apply_url)
            p = normalize_pair(job.company, job.title)
            if u in self.urls or p in self.pairs:
                continue
            unseen.append(job)
        return unseen

    def mark_seen(self, jobs: list[MatchedJob], retention_days: int = DEFAULT_RETENTION_DAYS) -> None:
        """Record newly notified jobs and prune entries older than retention_days."""
        now = datetime.now(timezone.utc)
        now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        for job in jobs:
            self.urls[normalize_url(job.apply_url)] = now_iso
            self.pairs[normalize_pair(job.company, job.title)] = now_iso

        cutoff = (now - timedelta(days=retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.urls = {k: v for k, v in self.urls.items() if v >= cutoff}
        self.pairs = {k: v for k, v in self.pairs.items() if v >= cutoff}

    def save(self) -> None:
        payload = {"urls": self.urls, "pairs": self.pairs}
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
