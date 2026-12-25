"""Root convenience runner so `python main.py --dry-run` works from repo root."""

from job_hunter.main import main

if __name__ == "__main__":
    main()
