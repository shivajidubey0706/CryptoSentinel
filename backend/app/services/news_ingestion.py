"""News and social text ingestion.

Every source produces the same record shape and goes through one path
(`ingest_records`): clean → quality filter → exact de-duplication → asset
association → store. Sources are independent and switched on with the
NEWS_SOURCES setting, so one failing feed never blocks the others.

Sources
- cryptopanic_sample : bundled CC0 CryptoPanic dataset (BTC/ETH-tagged
                       headlines and posts, 2020 – 2 Dec 2025). Offline.
- csv                : your own CSV (published_at,title[,body,source,url,symbols]).
- rss                : public RSS feeds of crypto news sites. Only the latest
                       items, so history accumulates from the day you start.
- gdelt              : GDELT DOC 2.0 archive, no key. Returns dated headlines of
                       the sites in GDELT_DOMAINS for past days, so days missed
                       while the server was off can be filled with real articles.
- cryptopanic_api    : CryptoPanic developer API (needs CRYPTOPANIC_API_KEY).
- reddit             : Reddit app-only OAuth (needs REDDIT_CLIENT_ID/SECRET).
"""

from __future__ import annotations

import calendar
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx
import pandas as pd

from app.config import ASSET_REGISTRY, SAMPLE_NEWS, settings
from app.db import IngestionLog, get_conn, utc_now
from app.services import http
from app.services import jobs
from app.services.jobs import provider_call
from app.services.text_processing import (
    clean_text,
    content_hash,
    parse_utc,
    quality_issue,
    source_type_for,
    tag_assets,
    template_hash,
)

log = logging.getLogger("cryptosentinel.news")

TEMPLATE_KEEP_FIRST = 3  # a digit-stripped text repeated more often than this is a bot template


def canonical_url(url: str | None) -> str | None:
    """The article address without tracking parameters or fragment. Anything
    that is not a web link is dropped, because the site renders it as a link."""
    if not url:
        return None
    parts = urlparse(str(url).strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")])
    return urlunparse((parts.scheme, parts.netloc, parts.path, "", query, ""))


def ingest_records(records: Iterable[dict]) -> dict:
    """Stores normalised text records. Relevance and sentiment use the headline
    only, like the historical dataset, so old and new scores are comparable. Each dict needs: source, published_at,
    title. Optional: source_domain, source_type, external_id, body, url,
    tags (iterable of symbols supplied by the source), votes_positive/negative."""
    now = datetime.now(timezone.utc)
    stats = {"seen": 0, "inserted": 0, "duplicate": 0, "irrelevant": 0, "future_or_undated": 0, "excluded": 0}
    rows, links = [], []
    with get_conn() as conn:
        for rec in records:
            stats["seen"] += 1
            published = parse_utc(rec.get("published_at"))
            if published is None or published > now + timedelta(minutes=5):
                stats["future_or_undated"] += 1
                continue
            title = clean_text(rec.get("title"))
            body = clean_text(rec.get("body"))[:2000] or None
            if not title:
                stats["future_or_undated"] += 1
                continue

            supplied = {t.strip().upper() for t in (rec.get("tags") or []) if t and t.strip()}
            tagged = supplied & set(ASSET_REGISTRY)
            if tagged:
                assets = {(s, "tag") for s in tagged}
            else:
                assets = {(s, "keyword") for s in tag_assets(title)}
            if not assets:
                stats["irrelevant"] += 1
                continue

            chash, url = content_hash(title), canonical_url(rec.get("url"))
            # the same story can arrive twice with an edited headline or from a second source
            if conn.execute("SELECT 1 FROM text_records WHERE content_hash = ?", (chash,)).fetchone() or (
                    url and rec["source"] != "cryptopanic_sample"
                    and conn.execute("SELECT 1 FROM text_records WHERE url = ?", (url,)).fetchone()):
                stats["duplicate"] += 1
                continue
            issue = quality_issue(title)
            if issue:
                stats["excluded"] += 1
            domain = rec.get("source_domain")
            cur = conn.execute(
                """INSERT OR IGNORE INTO text_records(source, source_domain, source_type, external_id, published_at,
                       published_date, title, body, clean_text, url, votes_positive, votes_negative,
                       content_hash, template_hash, excluded_reason, collected_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rec["source"], domain, rec.get("source_type") or source_type_for(domain),
                    str(rec["external_id"]) if rec.get("external_id") is not None else None,
                    published.strftime("%Y-%m-%dT%H:%M:%SZ"), published.strftime("%Y-%m-%d"),
                    title, body, title, url,
                    rec.get("votes_positive"), rec.get("votes_negative"),
                    chash, template_hash(title), issue, utc_now(),
                ),
            )
            if cur.rowcount == 0:
                stats["duplicate"] += 1
                continue
            stats["inserted"] += 1
            links.extend((cur.lastrowid, symbol, method) for symbol, method in assets)
        conn.executemany("INSERT OR IGNORE INTO text_assets(text_id, symbol, method) VALUES (?,?,?)", links)
    flag_bot_templates()
    return stats


def flag_bot_templates() -> int:
    """Causal bot filter: within each template key, posts after the first
    TEMPLATE_KEEP_FIRST (by publication time) are excluded. Only earlier posts
    are counted, so the filter never uses information from the future."""
    with get_conn() as conn:
        cur = conn.execute(
            f"""UPDATE text_records SET excluded_reason = 'bot_template'
                WHERE excluded_reason IS NULL AND id IN (
                  SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (PARTITION BY template_hash ORDER BY published_at, id) AS rn
                    FROM text_records
                  ) WHERE rn > {TEMPLATE_KEEP_FIRST}
                )"""
        )
        return cur.rowcount


# ── Sources ────────────────────────────────────────────────────────────────

def load_sample_news(path: Path | str = SAMPLE_NEWS) -> dict:
    with IngestionLog("text", "cryptopanic_sample") as entry:
        df = pd.read_csv(path)
        df = df.sort_values("published_at")
        entry.n_fetched = len(df)
        records = (
            {
                "source": "cryptopanic_sample",
                "source_domain": r.source_domain if isinstance(r.source_domain, str) else None,
                "external_id": r.source_id,
                "published_at": r.published_at,
                "title": r.title,
                "url": r.url if isinstance(r.url, str) else None,
                "tags": str(r.tags).split(",") if isinstance(r.tags, str) else [],
                "votes_positive": int(r.votes_positive),
                "votes_negative": int(r.votes_negative),
            }
            for r in df.itertuples(index=False)
        )
        stats = ingest_records(records)
        entry.n_inserted = stats["inserted"]
        entry.message = _summary(stats)
    return stats


def import_text_csv(path: Path | str, source_name: str = "csv") -> dict:
    """Imports a user CSV. Required: published_at (UTC), title. Optional: body,
    source (domain), url, symbols (comma list, e.g. "BTC,ETH"), source_type."""
    with IngestionLog("text", f"csv:{Path(path).name}") as entry:
        df = pd.read_csv(path)
        missing = {"published_at", "title"} - set(df.columns)
        if missing:
            raise ValueError(f"text CSV is missing columns: {sorted(missing)}")
        entry.n_fetched = len(df)
        df = df.astype(object).where(df.notna(), None)
        records = (
            {
                "source": source_name,
                "source_domain": row.get("source"),
                "source_type": row.get("source_type") if row.get("source_type") in ("news", "social") else None,
                "external_id": row.get("id"),
                "published_at": row["published_at"],
                "title": row["title"],
                "body": row.get("body"),
                "url": row.get("url"),
                "tags": str(row["symbols"]).split(",") if row.get("symbols") else [],
            }
            for row in df.to_dict("records")
        )
        stats = ingest_records(records)
        entry.n_inserted = stats["inserted"]
        entry.message = _summary(stats)
    return stats


def fetch_rss(feed_url: str) -> list[dict]:
    import feedparser

    xml = http.get(feed_url, expect="text", ttl=600)
    parsed = feedparser.parse(xml)
    if parsed.bozo and not parsed.entries:
        raise http.ProviderError(f"could not parse feed {feed_url}")
    domain = urlparse(feed_url).netloc.removeprefix("www.")
    out = []
    for e in parsed.entries:
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        if not stamp:
            continue
        out.append(
            {
                "source": f"rss:{domain}",
                "source_domain": domain,
                "source_type": "news",
                "external_id": e.get("id") or e.get("link"),
                "published_at": datetime.fromtimestamp(calendar.timegm(stamp), tz=timezone.utc),
                "title": e.get("title"),
                "body": e.get("summary"),
                "url": e.get("link"),
            }
        )
    return out


GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MAX = 250          # records per request, the API's own limit
GDELT_MIN_INTERVAL = 8   # the API allows one request every 5 seconds
GDELT_RETRY_WAIT = 30    # it also refuses requests under load (HTTP 429); ask again after this long
GDELT_MAX_WAIT = 120     # longest Retry-After honoured inside one run; a longer one ends the run
GDELT_MAX_REFUSALS = 3   # rate-limit refusals in one run before the rest is left to the next run
# These sites publish dozens of headlines a day. An archive answer with fewer
# means a hole in the archive, not a day without news, and is never counted as one.
ARCHIVE_MIN_PER_DAY = 5
_gdelt_last = 0.0

# GDELT stores headlines as separate tokens ("$70 , 000", "U . S ."); join them again.
_GDELT_SPACING = [
    (re.compile(r"(?<=\d) ([.,]) (?=\d)"), r"\1"),
    (re.compile(r"\b([A-Z]) \. (?=[A-Z] \.)"), r"\1."),
    (re.compile(r" ([.,:;!?%)\]])"), r"\1"),
    (re.compile(r"([$(\[#]) (?=\w)"), r"\1"),
    (re.compile(r" (['\u2019]) (?=(?:s|t|re|ve|ll|d|m)\b)", re.IGNORECASE), r"\1"),
    (re.compile(r"(?<=\w) - (?=[a-z0-9])"), "-"),
]


def tidy_gdelt_title(title: str | None) -> str:
    text = title or ""
    for pattern, repl in _GDELT_SPACING:
        text = pattern.sub(repl, text)
    return " ".join(text.split())


def fetch_gdelt(start: datetime, end: datetime) -> list[dict]:
    """Headlines GDELT first saw in [start, end]. `published_at` is that first-seen
    time, which is never earlier than publication, so it cannot leak the future."""
    global _gdelt_last
    time.sleep(max(0.0, GDELT_MIN_INTERVAL - (time.monotonic() - _gdelt_last)))
    names = " OR ".join(ASSET_REGISTRY[s].name.lower() for s in settings.assets)
    sites = " OR ".join(f"domainis:{d}" for d in settings.gdelt_domains)
    try:
        with provider_call("gdelt"):
            data = http.get(
                GDELT_URL,
                params={"query": f"({names}) sourcelang:english ({sites})", "mode": "artlist", "format": "json",
                        "maxrecords": str(GDELT_MAX), "sort": "dateasc",
                        "startdatetime": start.strftime("%Y%m%d%H%M%S"), "enddatetime": end.strftime("%Y%m%d%H%M%S")},
                retries=0, timeout=60, connect_attempts=3,  # its servers often miss a first connection
            )
    finally:
        _gdelt_last = time.monotonic()
    if not isinstance(data, dict):
        raise http.ProviderError("GDELT returned an unexpected response")
    return [
        {
            "source": "gdelt",
            "source_domain": a.get("domain"),
            "source_type": "news",
            "external_id": a.get("url"),
            "published_at": datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc),
            "title": tidy_gdelt_title(a.get("title")),
            "url": a.get("url"),
        }
        for a in data.get("articles", []) if a.get("seendate") and a.get("title")
    ]


def utc_now_minus(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def uncovered_days(today: date | None = None) -> list[date]:
    """Completed UTC days after the historical dataset that still have to be
    asked for. Recent days with a thin answer are asked again after a day."""
    today = today or datetime.now(timezone.utc).date()
    with get_conn() as conn:
        last = conn.execute("SELECT MAX(published_date) AS d FROM text_records WHERE source='cryptopanic_sample'").fetchone()["d"]
        again = (utc_now_minus(days=30)[:10], ARCHIVE_MIN_PER_DAY, utc_now_minus(days=1))
        done = {r["date"] for r in conn.execute(
            "SELECT date FROM text_coverage WHERE source='gdelt' AND NOT (date >= ? AND n_fetched < ? AND collected_at < ?)", again).fetchall()}
    first = date.fromisoformat(last) + timedelta(days=1) if last else today - timedelta(days=30)
    days = (first + timedelta(days=i) for i in range((today - first).days))
    return [d for d in days if d.isoformat() not in done]


def fill_news_gaps(max_requests: int = 6, window_days: int = 45) -> dict:
    """Searches the archive for days that were never collected, newest first.
    Stops at the request budget, refused requests included; the rest is picked
    up by the next run. Raises only when no request at all succeeded."""
    stats = {"seen": 0, "inserted": 0, "requests": 0, "refused": 0, "days_covered": 0, "truncated_days": []}
    until = jobs.cooldown_until("gdelt")
    if until:  # it refused with HTTP 429 recently: asking again now only extends the limit
        raise http.ProviderError(f"GDELT not asked: paused after HTTP 429 until {jobs.cooldown_text(until)}; "
                                 f"{len(uncovered_days())} day(s) left for a later run")
    days = uncovered_days()
    windows: list[tuple[datetime, datetime]] = []
    while days:
        chunk = [days.pop()]
        while days and len(chunk) < window_days and (chunk[-1] - days[-1]).days == 1:
            chunk.append(days.pop())
        windows.append((_midnight(chunk[-1]), _midnight(chunk[0] + timedelta(days=1)) - timedelta(seconds=1)))
    windows.reverse()  # newest is taken first by pop()
    error = None
    while windows and stats["requests"] < max_requests:
        start, end = windows.pop()
        stats["requests"] += 1
        try:
            records = fetch_gdelt(start, end)
        except http.ProviderError as exc:
            error = exc
            stats["refused"] += 1
            windows.append((start, end))
            limited = "HTTP 429" in str(exc)
            asked = exc.retry_after
            if limited and (stats["refused"] >= GDELT_MAX_REFUSALS or (asked or 0) > GDELT_MAX_WAIT):
                stats["stopped"] = "rate limited (HTTP 429); the rest waits for the next run"
                break
            if stats["requests"] < max_requests:
                # Under load it refuses for a while: wait longer after each refusal.
                time.sleep(min(GDELT_MAX_WAIT, max(asked or 0, GDELT_RETRY_WAIT * 2 ** (stats["refused"] - 1))))
            continue
        if len(records) >= GDELT_MAX:  # cut off by the API limit: keep the complete days, continue from there
            last = _midnight(records[-1]["published_at"].date())
            if last > start:
                windows.append((last, end))
                end = last - timedelta(seconds=1)
                records = [r for r in records if r["published_at"] <= end]
            else:  # a single day over the limit
                stats["truncated_days"].append(start.strftime("%Y-%m-%d"))
                if end - start >= timedelta(days=1):
                    windows.append((start + timedelta(days=1), end))
                    end = start + timedelta(days=1) - timedelta(seconds=1)
        n_days = (end - start).days + 1
        got = ingest_records(records)
        stats["seen"] += got["seen"]
        stats["inserted"] += got["inserted"]
        stats["days_covered"] += n_days
        per_day = {(start + timedelta(days=i)).strftime("%Y-%m-%d"): 0 for i in range(n_days)}
        for r in records:
            key = r["published_at"].strftime("%Y-%m-%d")
            per_day[key] = per_day.get(key, 0) + 1
        with get_conn() as conn:
            conn.executemany("INSERT OR REPLACE INTO text_coverage(date, source, n_fetched, collected_at) VALUES (?,'gdelt',?,?)",
                             [(d, n, utc_now()) for d, n in per_day.items()])
        log.info("gdelt %s..%s: %d headlines, %d new", start.date(), end.date(), len(records), got["inserted"])
    if error and stats["refused"] == stats["requests"]:
        raise error
    stats["days_left"] = len(uncovered_days())
    return stats


def _midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def fetch_cryptopanic_api() -> list[dict]:
    if not settings.cryptopanic_api_key:
        raise http.ProviderError("CRYPTOPANIC_API_KEY is not set")
    data = http.get(
        "https://cryptopanic.com/api/developer/v2/posts/",
        params={
            "auth_token": settings.cryptopanic_api_key,
            "currencies": ",".join(settings.assets),
            "public": "true",
        },
        ttl=600,
    )
    out = []
    for item in (data or {}).get("results", []):
        codes = [c.get("code") for c in (item.get("instruments") or item.get("currencies") or []) if c.get("code")]
        source = item.get("source") or {}
        out.append(
            {
                "source": "cryptopanic_api",
                "source_domain": source.get("domain"),
                "external_id": item.get("id"),
                "published_at": item.get("published_at") or item.get("created_at"),
                "title": item.get("title"),
                "body": item.get("description"),
                "url": item.get("original_url") or item.get("url"),
                "tags": codes,
            }
        )
    return out


def fetch_reddit() -> list[dict]:
    """Reddit's API requires OAuth. This uses app-only (client credentials)
    access, which Reddit permits for read-only use of public listings."""
    if not (settings.reddit_client_id and settings.reddit_client_secret):
        raise http.ProviderError("REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET are not set")
    with httpx.Client(timeout=settings.http_timeout) as client:
        token_resp = client.post(
            "https://www.reddit.com/api/v1/access_token",
            data={"grant_type": "client_credentials"},
            auth=(settings.reddit_client_id, settings.reddit_client_secret),
            headers={"User-Agent": http.USER_AGENT},
        )
        if token_resp.status_code != 200:
            raise http.ProviderError(f"Reddit auth failed (HTTP {token_resp.status_code})")
        token = token_resp.json().get("access_token")
    out = []
    for sub in settings.reddit_subreddits:
        data = http.get(
            f"https://oauth.reddit.com/r/{sub}/new",
            params={"limit": "100"},
            headers={"Authorization": f"bearer {token}"},
            ttl=600,
        )
        for child in (data or {}).get("data", {}).get("children", []):
            post = child.get("data", {})
            if post.get("stickied") or post.get("over_18"):
                continue
            out.append(
                {
                    "source": f"reddit:r/{sub}",
                    "source_domain": "reddit.com",
                    "source_type": "social",
                    "external_id": post.get("name"),
                    "published_at": datetime.fromtimestamp(float(post.get("created_utc", 0)), tz=timezone.utc),
                    "title": post.get("title"),
                    "body": (post.get("selftext") or "")[:1000],
                    "url": f"https://www.reddit.com{post.get('permalink', '')}",
                }
            )
    return out


def refresh_live_text() -> dict[str, dict]:
    """Runs every enabled live source independently and reports per source."""
    report: dict[str, dict] = {}
    jobs: list[tuple[str, callable]] = []
    for name in settings.news_sources:
        if name == "rss":
            for u in settings.rss_feeds:
                label = f"rss:{urlparse(u).netloc.removeprefix('www.')}"
                if any(label == used for used, _ in jobs):  # a site's second feed gets its own entry
                    label += urlparse(u).path
                jobs.append((label, lambda u=u: fetch_rss(u)))
        elif name == "cryptopanic_api":
            jobs.append(("cryptopanic_api", fetch_cryptopanic_api))
        elif name == "reddit":
            jobs.append(("reddit", fetch_reddit))
    for label, job in jobs:
        try:
            with IngestionLog("text", label) as entry:
                records = job()
                entry.n_fetched = len(records)
                stats = ingest_records(records)
                entry.n_inserted = stats["inserted"]
                entry.message = _summary(stats)
            report[label] = {"ok": True, **stats}
        except Exception as exc:  # noqa: BLE001
            report[label] = {"ok": False, "error": str(exc)}
            log.warning("text source %s failed: %s", label, exc)
    if "gdelt" in settings.news_sources:
        try:
            with IngestionLog("text", "gdelt") as entry:
                stats = fill_news_gaps()
                entry.n_fetched, entry.n_inserted, entry.message = stats["seen"], stats["inserted"], _summary(stats)
            report["gdelt"] = {"ok": True, **stats}
        except Exception as exc:  # noqa: BLE001
            report["gdelt"] = {"ok": False, "error": str(exc)}
            log.warning("text source gdelt failed: %s", exc)
    return report


def _summary(stats: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in stats.items())
