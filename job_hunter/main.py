"""CLI entrypoint orchestrating fetch -> filter/score -> dedupe -> notify -> store."""

from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from job_hunter.fetcher import fetch_all_jobs
from job_hunter.matcher import filter_and_score_jobs
from job_hunter.notifier import notify_all
from job_hunter.storage import SeenJobsStore


def run_pipeline(
    base_dir: Path,
    hours: int = 24,
    min_score: int = 25,
    limit: int = 30,
    dry_run: bool = False,
) -> Path:
    """Execute one full pass of the job-search pipeline."""
    load_dotenv(base_dir / ".env")

    raw_jobs = fetch_all_jobs(hours=hours)
    scored_jobs = filter_and_score_jobs(raw_jobs, min_score=min_score)

    store = SeenJobsStore(base_dir / "seen_jobs.json")
    unseen_jobs = store.filter_unseen(scored_jobs)[:limit]

    print(
        f"Fetched {len(raw_jobs)} jobs (last {hours}h) -> "
        f"{len(scored_jobs)} matched -> {len(unseen_jobs)} new after dedupe."
    )

    report_path = notify_all(
        unseen_jobs,
        reports_dir=base_dir / "reports",
        hours=hours,
        dry_run=dry_run,
    )

    if not dry_run and unseen_jobs:
        store.mark_seen(unseen_jobs)
        store.save()
        print(f"Updated {store.path} ({len(store.urls)} tracked URLs).")

    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated daily job-search pipeline.")
    parser.add_argument("--dry-run", action="store_true", help="Write report without sending alerts or updating seen_jobs.json.")
    parser.add_argument("--hours", type=int, default=24, help="Lookback window in hours (default: 24).")
    parser.add_argument("--min-score", type=int, default=25, help="Minimum match score 0-100 (default: 25).")
    parser.add_argument("--limit", type=int, default=30, help="Maximum jobs per digest (default: 30).")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    run_pipeline(
        base_dir=repo_root,
        hours=args.hours,
        min_score=args.min_score,
        limit=args.limit,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
