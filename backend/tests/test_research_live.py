"""The sentiment study on live data: news collection, coverage, freshness
labels, daily forecasts and the automatic refresh. No network access."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.services import aggregation, forecasting, http, market_store, news_ingestion as news, pipeline, research, scheduler, seed, sentiment
from app.services.market_data import price_series
from tests.conftest import patch_settings

NOW = datetime.now(timezone.utc)
YESTERDAY = NOW.date() - timedelta(days=1)
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Bitcoin rallies to a new record high</title><link>https://site.com/a?utm_source=rss</link><guid>a</guid><pubDate>{d}</pubDate></item>
<item><title>Solana network activity plunges after exploit</title><link>https://site.com/b</link><guid>b</guid><pubDate>{d}</pubDate></item>
<item><title>Gold steady as the dollar weakens again</title><link>https://site.com/c</link><guid>c</guid><pubDate>{d}</pubDate>
<description>Nothing here about bitcoin prices really</description></item>
<item><title>Ethereum developers set a date for upgrade</title><link>https://site.com/d</link><guid>d</guid></item></channel></rss>"""


def _store_candles(symbol, n=900, seed_=1, end=YESTERDAY, provider="binance"):
    rng = np.random.default_rng(seed_)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    days = [end - timedelta(days=n - 1 - i) for i in range(n)]
    market_store.store_candles(symbol, provider, [
        {"date": d.isoformat(), "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "base_volume": 10.0,
         "quote_volume": 1e6 * (1 + i % 7), "trade_count": 5, "taker_buy_quote_volume": 1.0} for i, (d, c) in enumerate(zip(days, close))])


def _article(when, title, url):
    return {"seendate": when.strftime("%Y%m%dT%H%M%SZ"), "title": title, "url": url, "domain": "coindesk.com"}


@pytest.fixture()
def live(temp_db, monkeypatch):
    patch_settings(monkeypatch, data_mode="live", sentiment_engine="vader_crypto", assets=("BTC", "SOL"), coins=("BTC", "SOL"),
                   ohlcv_providers=("binance",), news_sources=("rss", "gdelt"), rss_feeds=("https://site.com/rss",),
                   study_start="2020-01-01", min_train_days=400, refit_every=90,
                   validation_end=(YESTERDAY - timedelta(days=200)).isoformat())
    monkeypatch.setattr(news, "GDELT_MIN_INTERVAL", 0)
    monkeypatch.setattr(news, "GDELT_RETRY_WAIT", 0)

    def offline(*_a, **_k):
        raise http.ProviderError("offline in tests")
    monkeypatch.setattr(http, "get", offline)
    for name in market_store.FETCH:
        monkeypatch.setitem(market_store.FETCH, name, offline)
    return monkeypatch


def _serve(monkeypatch, rss=True, gdelt=None):
    stamp = (NOW - timedelta(minutes=30)).strftime("%a, %d %b %Y %H:%M:%S GMT")

    def get(url, **kw):
        if "gdelt" in url:
            if gdelt is None:
                raise http.ProviderError("rate limited by api.gdeltproject.org (HTTP 429)")
            return {"articles": gdelt(kw["params"])}
        if not rss:
            raise http.ProviderError("down")
        return RSS.format(d=stamp)
    monkeypatch.setattr(http, "get", get)


# ── News ingestion ─────────────────────────────────────────────────────────

def test_rss_keeps_source_link_and_time_and_is_idempotent(live):
    _serve(live)
    first = news.refresh_live_text()["rss:site.com"]
    assert first["inserted"] == 2 and first["irrelevant"] == 1     # gold headline: the body alone does not make it relevant
    assert first["seen"] == 3                                      # the undated item is never given a made-up date
    assert news.refresh_live_text()["rss:site.com"]["inserted"] == 0
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM text_records WHERE title LIKE 'Bitcoin%'").fetchone()
    assert row["url"] == "https://site.com/a" and row["source_domain"] == "site.com"
    assert abs((NOW - datetime.fromisoformat(row["published_at"].replace("Z", "+00:00"))).total_seconds() - 1800) < 5


def test_same_article_from_two_sources_is_stored_once(live):
    when = NOW - timedelta(hours=3)
    rec = {"published_at": when, "source": "rss:x", "title": "Bitcoin slips below support", "url": "https://x.com/1?utm_medium=feed"}
    assert news.ingest_records([rec])["inserted"] == 1
    assert news.ingest_records([rec | {"source": "gdelt", "title": "Bitcoin falls below key support", "url": "https://x.com/1"}])["duplicate"] == 1
    assert news.canonical_url("javascript:alert(1)") is None


def test_gdelt_titles_are_readable():
    assert news.tidy_gdelt_title("BTC tops $70 , 000 as U . S . yields fall 3 . 5 % ; what ' s next ?") == \
        "BTC tops $70,000 as U.S. yields fall 3.5%; what's next?"


def test_gap_filling_covers_days_once_and_respects_the_budget(live):
    asked = []

    def archive(params):
        asked.append((params["startdatetime"], params["enddatetime"]))
        d = datetime.strptime(params["startdatetime"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return [_article(d + timedelta(hours=2), f"Bitcoin story number {params['startdatetime']} today", f"https://c.com/{params['startdatetime']}")]
    _serve(live, gdelt=archive)
    stats = news.fill_news_gaps(max_requests=2, window_days=8)
    assert stats["days_covered"] == 16 and stats["days_left"] == 14
    assert asked[0][1][:8] == YESTERDAY.strftime("%Y%m%d")         # newest days first; today is not finished yet
    news.fill_news_gaps(max_requests=99)
    n = len(asked)
    assert news.uncovered_days() == [] and news.fill_news_gaps(max_requests=99)["requests"] == 0 and len(asked) == n


def test_thin_archive_answers_for_recent_days_are_asked_again_later(live):
    _serve(live, gdelt=lambda p: [])
    news.fill_news_gaps(max_requests=99)
    assert news.uncovered_days() == []
    with get_conn() as conn:
        conn.execute("UPDATE text_coverage SET collected_at='2020-01-01T00:00:00Z'")
        conn.execute("UPDATE text_coverage SET n_fetched=40 WHERE date=?", (YESTERDAY.isoformat(),))
    assert len(news.uncovered_days()) == 29


def test_answer_cut_off_by_the_limit_continues_from_the_last_complete_day(live):
    live.setattr(news, "GDELT_MAX", 5)
    starts = []

    def archive(params):
        a, b = (datetime.strptime(params[k], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc) for k in ("startdatetime", "enddatetime"))
        starts.append(a.date())
        every = [_article(a + timedelta(days=d, hours=h), f"Bitcoin item on {a + timedelta(days=d):%Y %B %d} at {h} sharp", f"https://c.com/{a.date() + timedelta(days=d)}/{h}")
                 for d in range((b - a).days + 1) for h in (6, 18)]
        return every[:5]                                           # two a day, at most five per answer, oldest first
    _serve(live, gdelt=archive)
    stats = news.fill_news_gaps(max_requests=99)
    assert starts[1] == starts[0] + timedelta(days=2) and stats["days_left"] == 0 and stats["truncated_days"] == []
    with get_conn() as conn:
        per_day = {r["n_fetched"] for r in conn.execute("SELECT n_fetched FROM text_coverage")}
        stored = conn.execute("SELECT COUNT(*) AS n FROM text_records").fetchone()["n"]
    assert per_day == {2} and stored == 60                         # every article once, none lost at a cut


def test_rate_limited_archive_marks_nothing_as_covered(live):
    _serve(live)
    with pytest.raises(http.ProviderError):
        news.fill_news_gaps()
    assert len(news.uncovered_days()) == 30


def test_refused_requests_are_repeated_within_the_budget(live):
    calls = []

    def archive(params):
        calls.append(1)
        if len(calls) < 3:
            raise http.ProviderError("rate limited (HTTP 429)")
        return []
    _serve(live, gdelt=archive)
    stats = news.fill_news_gaps(max_requests=3, window_days=8)
    assert stats["refused"] == 2 and stats["days_covered"] == 8 and stats["days_left"] == 22


def test_two_feeds_of_one_site_are_reported_separately(live):
    patch_settings(live, rss_feeds=("https://site.com/rss", "https://site.com/rss/tag/solana"), news_sources=("rss",))
    _serve(live)
    assert set(news.refresh_live_text()) == {"rss:site.com", "rss:site.com/rss/tag/solana"}


# ── Sentiment ──────────────────────────────────────────────────────────────

def _texts(*items):
    news.ingest_records([{"source": "rss:x", "published_at": d + "T10:00:00Z", "title": t} for d, t in items])
    sentiment.score_pending("vader_crypto")
    aggregation.aggregate("vader_crypto")


def test_scores_follow_the_text_and_all_three_labels_occur(live):
    _texts(("2026-01-05", "Bitcoin rallies as adoption surges"), ("2026-01-05", "Bitcoin plunges after exchange hack"),
           ("2026-01-05", "Bitcoin conference opens in Prague today"))
    d = aggregation.daily_sentiment("BTC", "vader_crypto").iloc[0]
    assert d["n_records"] == 3 and d["pos_prop"] == d["neg_prop"] == d["neu_prop"] == pytest.approx(1 / 3)
    with get_conn() as conn:
        s = {r["label"]: r["score"] for r in conn.execute("SELECT * FROM sentiment_scores")}
    assert s["positive"] > 0.05 and s["negative"] < -0.05 and abs(s["neutral"]) < 0.05
    assert d["sent_mean"] == pytest.approx(sum(s.values()) / 3)


def test_uncollected_days_have_no_row_and_searched_days_count_zero(live):
    with get_conn() as conn:
        conn.execute("INSERT INTO text_coverage VALUES ('2026-01-07','gdelt',40,'x'), ('2026-01-08','gdelt',1,'x')")
    _texts(("2026-01-05", "Bitcoin rallies as adoption surges"), ("2026-01-09", "Bitcoin plunges after exchange hack"))
    d = aggregation.daily_sentiment("BTC", "vader_crypto").set_index("date")
    assert list(d.index) == ["2026-01-05", "2026-01-07", "2026-01-09"]
    assert d.loc["2026-01-07", "n_records"] == 0 and pd.isna(d.loc["2026-01-07", "sent_mean"])


# ── Prices, forecasts ──────────────────────────────────────────────────────

def test_study_prices_use_exchange_candles_and_old_data_only_for_other_days(live):
    from app.services.market_data import _finalise, store_prices
    old, shared = (YESTERDAY - timedelta(days=4)).isoformat(), YESTERDAY.isoformat()
    store_prices("BTC", _finalise(pd.DataFrame({"date": [old, shared], "close": [50.0, 51.0]})), "csv")
    _store_candles("BTC", 3)
    s = price_series("BTC")
    assert s["source"].tolist() == ["csv", None, "binance", "binance", "binance"] or pd.isna(s["source"].iloc[1])
    assert s["close"].iloc[0] == 50.0 and pd.isna(s["close"].iloc[1]) and s["close"].iloc[-1] != 51.0


@pytest.fixture()
def trained(live):
    _store_candles("BTC", end=YESTERDAY - timedelta(days=1))
    assert forecasting.train_and_forecast("vader_crypto", ["BTC"])["assets"]["BTC"]["status"] == "ok"
    return live


def test_validation_targets_stay_before_the_test_period(trained):
    end = YESTERDAY - timedelta(days=200)
    with get_conn() as conn:
        for h in (1, 3):
            last = conn.execute("SELECT MAX(date) AS d FROM backtest_predictions WHERE segment='validation' AND horizon=?", (h,)).fetchone()["d"]
            assert date.fromisoformat(last) + timedelta(days=h) <= end


def test_new_day_gets_a_forecast_without_retraining(trained):
    run = forecasting.latest_run()["run_id"]
    with get_conn() as conn:
        before = [tuple(r) for r in conn.execute("SELECT * FROM forecasts ORDER BY id")]
    assert set(forecasting.forecast_latest("vader_crypto").values()) == {"already stored"}
    _store_candles("BTC", 901)                                     # same random path, one more day
    assert forecasting.forecast_latest("vader_crypto") == {"BTC:1": "ok", "BTC:3": "ok"}
    with get_conn() as conn:
        rows = [tuple(r) for r in conn.execute("SELECT * FROM forecasts ORDER BY id")]
        new = conn.execute("SELECT DISTINCT run_id, feature_date FROM forecasts WHERE feature_date=?", (YESTERDAY.isoformat(),)).fetchall()
    assert rows[:len(before)] == before and [(r[0], r[1]) for r in new] == [(run, YESTERDAY.isoformat())]
    assert not forecasting.training_due() and forecasting.training_due(NOW + timedelta(days=8))


def test_forecast_refit_reproduces_the_evaluated_model(trained):
    from app.services.features import build_dataset
    with get_conn() as conn:
        stored = {r["model_name"]: r["predicted_return"] for r in conn.execute("SELECT * FROM forecasts WHERE horizon=3")}
        ev = conn.execute("SELECT * FROM model_evaluations WHERE horizon=3").fetchone()
        bt = pd.read_sql_query("SELECT * FROM backtest_predictions WHERE horizon=3", conn)
    again = forecasting.final_forecasts(build_dataset("BTC", "vader_crypto"), 3, ev["selected_model"], bt, forecasting.settings.random_seed, ev["data_end"])
    assert {f["model_name"]: f["predicted_return"] for f in again} == pytest.approx(stored)


# ── Labels and API ─────────────────────────────────────────────────────────

def test_status_labels():
    exp = date(2026, 12, 17)
    assert [research.day_status(d, exp) for d in ("2026-12-17", "2026-12-16", "2026-12-10", "2025-12-02", None)] == \
        ["live", "cached", "stale", "historical", "unavailable"]


def test_news_is_live_only_when_recent_and_confirmed(live):
    t = lambda **k: (NOW - timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    assert research.news_status(t(hours=1), t(hours=1), NOW) == "live"
    assert research.news_status(t(hours=1), t(hours=9), NOW) == "cached" == research.news_status(t(hours=1), None, NOW)
    assert research.news_status(t(days=4), t(hours=1), NOW) == "stale"
    assert research.news_status(t(days=300), t(hours=1), NOW) == "historical"
    assert research.news_status(None, t(hours=1), NOW) == "unavailable"
    patch_settings(live, data_mode="sample")
    assert research.news_status(t(hours=1), t(hours=1), NOW) == "cached"


def test_api_reports_current_data_end_to_end(trained, no_rate_limit):
    import main
    _store_candles("BTC", 901)
    _serve(trained)
    with TestClient(main.app) as c:
        rep = pipeline.refresh("test")
        assert rep["status"] == "partial" and rep["new_texts"] == 2 and "429" in rep["error"]   # GDELT refused, RSS worked
        s = c.get("/api/v1/research/status").json()
        btc, sol = s["assets"]["BTC"], s["assets"]["SOL"]
        assert (btc["prices"]["status"], btc["news"]["status"], btc["forecast"]["status"], btc["status"]) == ("live",) * 4
        assert sol["prices"]["status"] == "unavailable" == sol["status"] and sol["news"]["last_7_days"]["negative"] == 1
        art = c.get("/api/v1/research/BTC/news").json()["articles"]
        assert [(a["title"], a["url"], a["label"]) for a in art] == [("Bitcoin rallies to a new record high", "https://site.com/a", "positive")]
        f = c.get("/api/v1/forecasts/BTC/latest").json()
        assert f["status"] == "live" and f["data_day"] == YESTERDAY.isoformat()
        assert all(len(h["models"]) == 6 and h["primary"]["feature_date"] == YESTERDAY.isoformat() for h in f["horizons"].values())
        assert c.get("/api/v1/research/DOGE/news").status_code == 404
        assert pipeline.refresh("test")["new_texts"] == 0                                        # safe to repeat


# ── Automation ─────────────────────────────────────────────────────────────

def test_all_sources_down_is_an_error_and_changes_nothing(live):
    assert pipeline.refresh("test")["status"] == "error"
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM text_records").fetchone()["n"] == 0
        assert conn.execute("SELECT status FROM job_runs WHERE job='research_refresh'").fetchone()["status"] == "error"
    assert pipeline.news_due()


def test_news_is_due_again_after_the_interval(live):
    _serve(live)
    assert pipeline.news_due()
    news.refresh_live_text()
    assert not pipeline.news_due()
    patch_settings(live, news_ttl_seconds=0)
    assert pipeline.news_due()
    patch_settings(live, data_mode="sample")
    assert not pipeline.news_due()


def test_news_failure_never_fails_the_price_refresh(live):
    from app.services import price_models
    live.setattr(market_store, "update_candles", lambda *a, **k: {"status": "ok"})
    live.setattr(market_store, "refresh_snapshots", lambda **k: {})
    live.setattr(price_models, "predict_all", lambda **k: {"BTC:1": "ok"})
    rep = scheduler.daily_refresh("test")
    assert rep["candles"]["status"] == "ok" and rep["research"]["status"] == "error"
    assert '"status": "ok"' in scheduler.get_state("last_daily_refresh")


def test_bundle_merges_news_by_content_into_a_database_with_its_own_ids(live, tmp_path):
    from app.db import init_db, set_database_path
    _texts(("2026-01-05", "Bitcoin rallies as adoption surges"), ("2026-01-06", "Bitcoin plunges after exchange hack"))
    live_file = tmp_path / "live.gz"
    seed._dump(live_file, seed.RESEARCH_LIVE_TABLES)
    set_database_path(tmp_path / "other" / "app.db")
    init_db()
    news.ingest_records([{"source": "rss:x", "published_at": "2026-01-07T10:00:00Z", "title": "Solana validators vote on new proposal"}])
    for expected in (2, 0):  # a second restore adds nothing
        assert seed._copy_tables(live_file, seed.RESEARCH_LIVE_TABLES)["sentiment_scores"] == expected
    with get_conn() as conn:
        rows = {r["title"]: (r["symbol"], r["score"]) for r in conn.execute(
            "SELECT t.title, a.symbol, s.score FROM text_records t JOIN text_assets a ON a.text_id=t.id LEFT JOIN sentiment_scores s ON s.text_id=t.id")}
    assert rows["Bitcoin rallies as adoption surges"][1] > 0 > rows["Bitcoin plunges after exchange hack"][1]
    assert rows["Solana validators vote on new proposal"] == ("SOL", None)
