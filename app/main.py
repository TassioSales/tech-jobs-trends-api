"""FastAPI app for Tech Trends, GitHub Radar & Global Remote Tech Jobs."""

from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from app.cache import TTLCache
from app.services.jobs import fetch_remote_jobs
from app.services.trends import fetch_devto_articles, fetch_github_trending, fetch_hn_stories

APP_VERSION = "1.0.0"
cache = TTLCache(max_size=256)


@asynccontextmanager
async def lifespan(application: FastAPI):
    existing = getattr(application.state, "http_client", None)
    if existing is not None:
        yield
        return
    client = httpx.AsyncClient(
        headers={"User-Agent": "Mozilla/5.0 (compatible; TechJobsTrendsAPI/1.0)", "Accept": "application/json"},
        timeout=20.0,
    )
    application.state.http_client = client
    try:
        yield
    finally:
        await client.aclose()
        application.state.http_client = None


app = FastAPI(
    title="Tech Trends & Remote Jobs API",
    description=(
        "Real-time developer intelligence API aggregating Hacker News top stories, Dev.to top "
        "articles, fast-growing GitHub repositories, and deduplicated global remote tech jobs "
        "from Remotive and Arbeitnow."
    ),
    version=APP_VERSION,
    lifespan=lifespan,
)


def _http(request: Request) -> httpx.AsyncClient | None:
    return getattr(request.app.state, "http_client", None)


@app.middleware("http")
async def rapidapi_secret_guard(request: Request, call_next):
    expected = os.getenv("RAPIDAPI_PROXY_SECRET", "").strip()
    if expected and request.url.path.startswith("/v1/"):
        provided = request.headers.get("X-RapidAPI-Proxy-Secret", "")
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse(status_code=403, content={"detail": "Forbidden: invalid X-RapidAPI-Proxy-Secret"})
    return await call_next(request)


@app.get("/", summary="API Overview", tags=["Meta"])
async def root() -> dict[str, Any]:
    return {
        "name": "Tech Trends & Remote Jobs API",
        "version": APP_VERSION,
        "docs": "/docs",
        "health": "/health",
        "endpoints": [
            "/v1/trends/hackernews",
            "/v1/trends/devto",
            "/v1/trends/combined",
            "/v1/jobs/remote",
            "/v1/github/trending",
        ],
    }


@app.get("/health", summary="Health Check", tags=["Meta"])
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "rapidapi_auth_enabled": bool(os.getenv("RAPIDAPI_PROXY_SECRET", "").strip()),
    }


@app.get("/v1/trends/hackernews", summary="Top Hacker News Stories", tags=["Tech Trends"])
async def hn_trends(
    request: Request,
    limit: int = Query(20, ge=1, le=50),
    keyword: str | None = Query(None, description="Comma-separated keyword filters."),
) -> dict[str, Any]:
    kws = [k.strip() for k in keyword.split(",") if k.strip()] if keyword else []
    key = f"hn:{limit}:{','.join(sorted(k.lower() for k in kws))}"
    cached = await cache.get(key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}
    items = await fetch_hn_stories(limit=limit, keywords=kws, client=_http(request))
    if items:
        await cache.set(key, items, ttl_seconds=300)
    return {"count": len(items), "cached": False, "items": items}


@app.get("/v1/trends/devto", summary="Top Dev.to Articles", tags=["Tech Trends"])
async def devto_trends(
    request: Request,
    tag: str | None = Query(None, description="Optional Dev.to tag (e.g., ai, python, webdev)."),
    top_days: int = Query(7, ge=1, le=30),
    limit: int = Query(20, ge=1, le=50),
    keyword: str | None = Query(None, description="Comma-separated keyword filters."),
) -> dict[str, Any]:
    kws = [k.strip() for k in keyword.split(",") if k.strip()] if keyword else []
    key = f"devto:{tag or ''}:{top_days}:{limit}:{','.join(sorted(k.lower() for k in kws))}"
    cached = await cache.get(key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}
    items = await fetch_devto_articles(tag=tag, top_days=top_days, limit=limit, keywords=kws, client=_http(request))
    if items:
        await cache.set(key, items, ttl_seconds=600)
    return {"count": len(items), "cached": False, "items": items}


@app.get("/v1/trends/combined", summary="Combined Ranked HN + Dev.to Digest", tags=["Tech Trends"])
async def combined_trends(
    request: Request,
    keyword: str | None = Query(None, description="Comma-separated keyword filters."),
    tag: str | None = Query(None, description="Optional Dev.to tag."),
    limit: int = Query(25, ge=2, le=60),
) -> dict[str, Any]:
    kws = [k.strip() for k in keyword.split(",") if k.strip()] if keyword else []
    half = max(1, limit // 2)
    hn = await fetch_hn_stories(limit=half, keywords=kws, client=_http(request))
    devto = await fetch_devto_articles(tag=tag, limit=half, keywords=kws, client=_http(request))
    merged = sorted(hn + devto, key=lambda x: x["engagement_score"], reverse=True)[:limit]
    return {"count": len(merged), "items": merged}


@app.get("/v1/jobs/remote", summary="Global Remote Tech Jobs (Remotive + Arbeitnow)", tags=["Remote Jobs"])
async def remote_jobs(
    request: Request,
    keyword: str | None = Query(None, description="Comma-separated stack/role keywords (e.g., python,sql,ai)."),
    region: str | None = Query(None, description="Optional region filter (e.g., worldwide, europe, latam)."),
    limit: int = Query(50, ge=1, le=150),
) -> dict[str, Any]:
    kws = [k.strip() for k in keyword.split(",") if k.strip()] if keyword else []
    key = f"jobs:{','.join(sorted(k.lower() for k in kws))}:{(region or '').lower()}:{limit}"
    cached = await cache.get(key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}
    items = await fetch_remote_jobs(keywords=kws, region=region, limit=limit, client=_http(request))
    if items:
        await cache.set(key, items, ttl_seconds=600)
    return {"count": len(items), "cached": False, "items": items}


@app.get("/v1/github/trending", summary="Fast-Growing GitHub Repositories", tags=["GitHub Radar"])
async def github_trending(
    request: Request,
    language: str | None = Query(None, description="Optional programming language (e.g., python, rust, go)."),
    days: int = Query(7, ge=1, le=30),
    limit: int = Query(20, ge=1, le=50),
) -> dict[str, Any]:
    key = f"gh:{(language or '').lower()}:{days}:{limit}"
    cached = await cache.get(key)
    if cached is not None:
        return {"count": len(cached), "cached": True, "items": cached}
    items = await fetch_github_trending(language=language, days=days, limit=limit, client=_http(request))
    if items:
        await cache.set(key, items, ttl_seconds=900)
    return {"count": len(items), "cached": False, "items": items}
