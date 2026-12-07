"""Automated tests for Tech Trends & Remote Jobs API."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app, cache


def _mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "topstories.json" in url:
            return httpx.Response(200, json=[101, 102])
        if "/item/101.json" in url:
            return httpx.Response(200, json={"id": 101, "type": "story", "title": "FastAPI AI Agent Launch", "url": "https://example.com/1", "by": "alice", "score": 120, "descendants": 45, "time": 1796601600})
        if "/item/102.json" in url:
            return httpx.Response(200, json={"id": 102, "type": "story", "title": "Gardening Tips", "url": "https://example.com/2", "by": "bob", "score": 30, "descendants": 5, "time": 1796601600})
        if "dev.to/api/articles" in url:
            return httpx.Response(200, json=[{"id": 9, "title": "Python AI Pipelines", "url": "https://dev.to/a", "tag_list": ["python", "ai"], "public_reactions_count": 80, "comments_count": 10, "reading_time_minutes": 5, "user": {"username": "dev1"}, "published_at": "2026-12-07T00:00:00Z"}])
        if "remotive.com/api/remote-jobs" in url:
            return httpx.Response(200, json={"jobs": [{"title": "Senior Python Engineer", "company_name": "Acme", "candidate_required_location": "Worldwide", "category": "Software", "job_type": "full_time", "tags": ["python", "fastapi"], "url": "https://remotive.com/1", "publication_date": "2026-12-07"}]})
        if "arbeitnow.com/api/job-board-api" in url:
            return httpx.Response(200, json={"data": [{"title": "Senior Python Engineer", "company_name": "Acme", "remote": True, "location": "Remote", "tags": ["python"], "job_types": ["full-time"], "url": "https://arbeitnow.com/1", "created_at": 1796601600}, {"title": "Data Engineer", "company_name": "Beta", "remote": True, "location": "Worldwide", "tags": ["sql", "python"], "job_types": ["full-time"], "url": "https://arbeitnow.com/2", "created_at": 1796601600}]})
        if "api.github.com/search/repositories" in url:
            return httpx.Response(200, json={"items": [{"full_name": "org/ai-kit", "description": "AI agent kit", "html_url": "https://github.com/org/ai-kit", "language": "Python", "stargazers_count": 500, "forks_count": 40, "open_issues_count": 3, "topics": ["ai"], "created_at": "2026-12-05T00:00:00Z"}]})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def _run_suite() -> None:
    await cache.clear()
    mock = httpx.AsyncClient(transport=_mock_transport())
    app.state.http_client = mock
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            assert (await c.get("/health")).json()["status"] == "ok"
            r = await c.get("/v1/trends/hackernews?keyword=ai")
            assert r.status_code == 200 and r.json()["count"] == 1
            r = await c.get("/v1/trends/devto?tag=ai")
            assert r.status_code == 200 and r.json()["count"] == 1
            r = await c.get("/v1/trends/combined?keyword=ai&limit=4")
            assert r.status_code == 200 and r.json()["count"] == 2
            r = await c.get("/v1/jobs/remote?keyword=python")
            assert r.status_code == 200 and r.json()["count"] == 2  # Acme deduplicated across sources!
            r = await c.get("/v1/github/trending?language=python")
            assert r.status_code == 200 and r.json()["items"][0]["stars"] == 500
    finally:
        await mock.aclose()
        app.state.http_client = None


def test_tech_trends_and_jobs() -> None:
    asyncio.run(_run_suite())
