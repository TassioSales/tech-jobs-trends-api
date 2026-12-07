"""Global remote tech jobs aggregator from Remotive and Arbeitnow."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"


async def fetch_remote_jobs(
    keywords: list[str] | None = None,
    region: str | None = None,
    limit: int = 50,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch, normalize, filter, and deduplicate global remote tech jobs."""
    log = logging.getLogger("TechJobsTrends.Jobs")
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]
    reg = (region or "").strip().lower()
    owns = client is None
    http = client or httpx.AsyncClient(timeout=20.0)
    fetched_at = datetime.now(UTC).isoformat()

    jobs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _matches(title: str, company: str, tags: list[str], loc: str) -> bool:
        hay = f"{title} {company} {' '.join(tags)}".lower()
        if kw_list and not any(k in hay for k in kw_list):
            return False
        if reg and reg not in loc.lower() and "worldwide" not in loc.lower() and "anywhere" not in loc.lower():
            return False
        return True

    try:
        try:
            r = await http.get(REMOTIVE_URL, params={"limit": 100})
            if r.status_code == 200:
                for it in r.json().get("jobs") or []:
                    if not isinstance(it, dict):
                        continue
                    title = str(it.get("title") or "").strip()
                    company = str(it.get("company_name") or "").strip()
                    tags = [str(t) for t in (it.get("tags") or [])]
                    loc = str(it.get("candidate_required_location") or "Worldwide").strip()
                    key = (company.lower(), title.lower())
                    if not title or key in seen or not _matches(title, company, tags, loc):
                        continue
                    seen.add(key)
                    jobs.append(
                        {
                            "source": "remotive",
                            "title": title,
                            "company": company,
                            "location": loc,
                            "category": str(it.get("category") or ""),
                            "job_type": str(it.get("job_type") or ""),
                            "salary": str(it.get("salary") or ""),
                            "tags": tags[:10],
                            "apply_url": str(it.get("url") or ""),
                            "published_at": str(it.get("publication_date") or ""),
                            "fetched_at_utc": fetched_at,
                        }
                    )
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Remotive fetch failed: %s", exc)

        try:
            r = await http.get(ARBEITNOW_URL)
            if r.status_code == 200:
                for it in r.json().get("data") or []:
                    if not isinstance(it, dict) or not it.get("remote"):
                        continue
                    title = str(it.get("title") or "").strip()
                    company = str(it.get("company_name") or "").strip()
                    tags = [str(t) for t in (it.get("tags") or [])]
                    loc = str(it.get("location") or "Remote").strip()
                    key = (company.lower(), title.lower())
                    if not title or key in seen or not _matches(title, company, tags, loc):
                        continue
                    seen.add(key)
                    ts = it.get("created_at")
                    pub = (
                        datetime.fromtimestamp(int(ts), tz=UTC).isoformat()
                        if isinstance(ts, (int, float))
                        else str(ts or "")
                    )
                    jobs.append(
                        {
                            "source": "arbeitnow",
                            "title": title,
                            "company": company,
                            "location": loc,
                            "category": "Tech / Remote",
                            "job_type": ", ".join(str(x) for x in (it.get("job_types") or [])),
                            "salary": "",
                            "tags": tags[:10],
                            "apply_url": str(it.get("url") or ""),
                            "published_at": pub,
                            "fetched_at_utc": fetched_at,
                        }
                    )
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Arbeitnow fetch failed: %s", exc)

        return jobs[: max(1, min(150, int(limit)))]
    finally:
        if owns:
            await http.aclose()
