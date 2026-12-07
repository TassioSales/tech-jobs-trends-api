"""Live tech & AI trend aggregation from Hacker News, Dev.to, and GitHub."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

HN_TOP_URL = "https://hacker-news.firebaseio.com/v0/topstories.json"
HN_ITEM_URL = "https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
DEVTO_ARTICLES_URL = "https://dev.to/api/articles"
GITHUB_SEARCH_REPOS_URL = "https://api.github.com/search/repositories"


async def fetch_hn_stories(
    limit: int = 25,
    keywords: list[str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch top Hacker News stories via the official Firebase API."""
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]
    owns = client is None
    http = client or httpx.AsyncClient(timeout=15.0)
    fetched_at = datetime.now(UTC).isoformat()

    try:
        resp = await http.get(HN_TOP_URL)
        if resp.status_code != 200 or not isinstance(resp.json(), list):
            return []
        ids = resp.json()[: max(1, min(60, limit * 2 if kw_list else limit))]

        async def _get_item(item_id: int) -> dict[str, Any] | None:
            try:
                r = await http.get(HN_ITEM_URL.format(item_id=item_id))
                return r.json() if r.status_code == 200 else None
            except Exception:
                return None

        raw_items = await asyncio.gather(*(_get_item(i) for i in ids))
        stories: list[dict[str, Any]] = []
        for it in raw_items:
            if not isinstance(it, dict) or it.get("type") != "story":
                continue
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            if kw_list and not any(k in title.lower() for k in kw_list):
                continue
            score = int(it.get("score") or 0)
            comments = int(it.get("descendants") or 0)
            ts = it.get("time")
            published = (
                datetime.fromtimestamp(int(ts), tz=UTC).isoformat()
                if isinstance(ts, (int, float))
                else ""
            )
            stories.append(
                {
                    "source": "hacker_news",
                    "id": str(it.get("id") or ""),
                    "title": title,
                    "url": str(it.get("url") or f"https://news.ycombinator.com/item?id={it.get('id')}"),
                    "discussion_url": f"https://news.ycombinator.com/item?id={it.get('id')}",
                    "author": str(it.get("by") or ""),
                    "score": score,
                    "comments": comments,
                    "engagement_score": score + 2 * comments,
                    "published_at": published,
                    "fetched_at_utc": fetched_at,
                }
            )
            if len(stories) >= limit:
                break

        stories.sort(key=lambda x: x["engagement_score"], reverse=True)
        return stories
    finally:
        if owns:
            await http.aclose()


async def fetch_devto_articles(
    tag: str | None = None,
    top_days: int = 7,
    limit: int = 25,
    keywords: list[str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch top developer articles from Dev.to."""
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]
    owns = client is None
    http = client or httpx.AsyncClient(timeout=15.0)
    fetched_at = datetime.now(UTC).isoformat()
    params: dict[str, Any] = {
        "per_page": max(1, min(50, limit * 2 if kw_list else limit)),
        "top": max(1, min(30, int(top_days))),
    }
    if tag and tag.strip():
        params["tag"] = tag.strip().lower()

    try:
        resp = await http.get(DEVTO_ARTICLES_URL, params=params)
        if resp.status_code != 200 or not isinstance(resp.json(), list):
            return []
        articles: list[dict[str, Any]] = []
        for art in resp.json():
            if not isinstance(art, dict):
                continue
            title = str(art.get("title") or "").strip()
            tags_list = art.get("tag_list") if isinstance(art.get("tag_list"), list) else []
            haystack = f"{title} {' '.join(str(t) for t in tags_list)}".lower()
            if kw_list and not any(k in haystack for k in kw_list):
                continue
            reactions = int(art.get("public_reactions_count") or 0)
            comments = int(art.get("comments_count") or 0)
            user = art.get("user") if isinstance(art.get("user"), dict) else {}
            articles.append(
                {
                    "source": "devto",
                    "id": str(art.get("id") or ""),
                    "title": title,
                    "url": str(art.get("url") or ""),
                    "author": str(user.get("username") or user.get("name") or ""),
                    "tags": [str(t) for t in tags_list],
                    "score": reactions,
                    "comments": comments,
                    "engagement_score": reactions + 2 * comments,
                    "reading_time_minutes": int(art.get("reading_time_minutes") or 0),
                    "published_at": str(art.get("published_at") or ""),
                    "fetched_at_utc": fetched_at,
                }
            )
            if len(articles) >= limit:
                break

        articles.sort(key=lambda x: x["engagement_score"], reverse=True)
        return articles
    finally:
        if owns:
            await http.aclose()


async def fetch_github_trending(
    language: str | None = None,
    days: int = 7,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch fast-growing GitHub repositories created in the last N days."""
    owns = client is None
    http = client or httpx.AsyncClient(
        timeout=15.0,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "TechJobsTrendsAPI/1.0"},
    )
    fetched_at = datetime.now(UTC).isoformat()
    since = (datetime.now(UTC) - timedelta(days=max(1, min(30, int(days))))).strftime("%Y-%m-%d")
    q = f"created:>={since} stars:>=5"
    if language and language.strip():
        q += f" language:{language.strip()}"

    try:
        resp = await http.get(
            GITHUB_SEARCH_REPOS_URL,
            params={"q": q, "sort": "stars", "order": "desc", "per_page": max(1, min(50, limit))},
        )
        if resp.status_code != 200:
            logging.getLogger("TechJobsTrends.GitHub").warning("GitHub HTTP %s", resp.status_code)
            return []
        items = resp.json().get("items") or []
        repos: list[dict[str, Any]] = []
        for repo in items[:limit]:
            if not isinstance(repo, dict):
                continue
            repos.append(
                {
                    "full_name": str(repo.get("full_name") or ""),
                    "description": str(repo.get("description") or "").strip(),
                    "url": str(repo.get("html_url") or ""),
                    "language": str(repo.get("language") or ""),
                    "stars": int(repo.get("stargazers_count") or 0),
                    "forks": int(repo.get("forks_count") or 0),
                    "open_issues": int(repo.get("open_issues_count") or 0),
                    "topics": list(repo.get("topics") or []),
                    "created_at": str(repo.get("created_at") or ""),
                    "fetched_at_utc": fetched_at,
                }
            )
        return repos
    finally:
        if owns:
            await http.aclose()
