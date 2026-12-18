"""How current the sentiment study is, per asset. The page's status labels come
from here, so they always follow the stored data, never a setting.

live         prices and forecasts: built on the newest completed UTC day.
             news: a source answered within NEWS_LIVE_HOURS and the newest
             headline is at most two days old.
cached       recent, but not confirmed by a source within that time.
stale        older than that, up to HISTORICAL_DAYS.
historical   older than HISTORICAL_DAYS: a past dataset, not a late update.
unavailable  nothing stored.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.config import ASSET_REGISTRY, settings
from app.db import get_conn
from app.services import forecasting, market_store, sentiment

NEWS_LIVE_HOURS = 6
HISTORICAL_DAYS = 30
ORDER = ["live", "cached", "stale", "historical", "unavailable"]


def day_status(day: str | None, expected: date) -> str:
    """For data that gets one value per completed UTC day."""
    if not day:
        return "unavailable"
    behind = (expected - date.fromisoformat(day)).days
    return "live" if behind <= 0 else "cached" if behind == 1 else "stale" if behind <= HISTORICAL_DAYS else "historical"


def news_status(newest: str | None, last_success: str | None, now: datetime) -> str:
    if not newest:
        return "unavailable"
    age = now - datetime.fromisoformat(newest.replace("Z", "+00:00"))
    if age > timedelta(days=HISTORICAL_DAYS):
        return "historical"
    if age > timedelta(days=2):
        return "stale"
    confirmed = last_success and now - datetime.fromisoformat(last_success.replace("Z", "+00:00")) <= timedelta(hours=NEWS_LIVE_HOURS)
    return "live" if confirmed and settings.data_mode == "live" else "cached"


def worst(*labels: str) -> str:
    return max(labels, key=ORDER.index)


def status(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    expected = market_store.expected_candle_day(now)
    engine = sentiment.active_engine()
    run = forecasting.latest_run()
    candles = market_store.last_candles()
    since = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_conn() as conn:
        ok = conn.execute("""SELECT MAX(finished_at) AS t FROM ingestion_log
                             WHERE kind='text' AND status='ok' AND source <> 'cryptopanic_sample'""").fetchone()["t"]
        sources = [dict(r) for r in conn.execute(
            """SELECT l.source, l.status, l.finished_at, l.n_fetched, l.n_inserted, CASE WHEN l.status='error' THEN l.message END AS error
               FROM ingestion_log l JOIN (SELECT MAX(id) AS id FROM ingestion_log
                    WHERE kind='text' AND source <> 'cryptopanic_sample' GROUP BY source) m ON m.id=l.id ORDER BY l.source""").fetchall()]
        old = {r["symbol"]: r["d"] for r in conn.execute("SELECT symbol, MAX(date) AS d FROM market_prices GROUP BY symbol").fetchall()}
        assets = {}
        for symbol in settings.assets:
            candle = candles.get(symbol)
            day = max(filter(None, [candle and candle["date"], old.get(symbol)]), default=None)
            t = conn.execute(
                """SELECT COUNT(*) AS total, MAX(t.published_at) AS newest,
                          SUM(t.source <> 'cryptopanic_sample') AS collected
                   FROM text_records t JOIN text_assets a ON a.text_id=t.id JOIN sentiment_scores s ON s.text_id=t.id AND s.engine=?
                   WHERE a.symbol=? AND t.excluded_reason IS NULL""", (engine, symbol)).fetchone()
            week = {r["label"]: r["n"] for r in conn.execute(
                """SELECT s.label, COUNT(*) AS n FROM text_records t JOIN text_assets a ON a.text_id=t.id
                   JOIN sentiment_scores s ON s.text_id=t.id AND s.engine=?
                   WHERE a.symbol=? AND t.excluded_reason IS NULL AND t.published_at >= ? GROUP BY s.label""", (engine, symbol, since)).fetchall()}
            fc = conn.execute("SELECT MAX(feature_date) AS d, MAX(created_at) AS t FROM forecasts WHERE run_id=? AND symbol=?",
                              (run["run_id"] if run else "", symbol)).fetchone()
            prices = {"status": day_status(day, expected), "last_day": day, "source": candle["provider"] if candle and candle["date"] == day else "stored history",
                      "updated_at": candle["fetched_at"] if candle and candle["date"] == day else None}
            news = {"status": news_status(t["newest"], ok, now), "newest_at": t["newest"], "total": t["total"], "collected": t["collected"] or 0,
                    "last_7_days": {"total": sum(week.values()), **{k: week.get(k, 0) for k in ("positive", "neutral", "negative")}}}
            forecast = {"status": day_status(fc["d"], expected), "data_day": fc["d"], "made_at": fc["t"]}
            assets[symbol] = {"name": ASSET_REGISTRY[symbol].name, "prices": prices, "news": news, "forecast": forecast,
                              "status": worst(prices["status"], news["status"], forecast["status"])}
    return {"now": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "expected_day": expected.isoformat(), "assets": assets,
            "news_last_success_at": ok, "news_sources": sources, "collecting": settings.data_mode == "live", "engine": engine,
            "model": {"run_id": run["run_id"], "trained_at": run["created_at"], "retrain_due": forecasting.training_due(now)} if run else None}


def latest_news(symbol: str, limit: int) -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT t.published_at, t.title, t.url, COALESCE(t.source_domain, t.source) AS domain, t.source, t.source_type, s.score, s.label
               FROM text_records t JOIN text_assets a ON a.text_id=t.id JOIN sentiment_scores s ON s.text_id=t.id AND s.engine=?
               WHERE a.symbol=? AND t.excluded_reason IS NULL ORDER BY t.published_at DESC, t.id DESC LIMIT ?""",
            (sentiment.active_engine(), symbol, limit)).fetchall()]
