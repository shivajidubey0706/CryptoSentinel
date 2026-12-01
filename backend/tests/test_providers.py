"""Provider normalisers, tested against the documented response shapes.
Mocked payloads live only in these tests."""

from datetime import datetime, timedelta, timezone

import pytest

from app.services import http
from app.services.providers import (
    normalise_binance_klines,
    normalise_binance_tickers,
    normalise_coinbase_candles,
    normalise_coingecko_markets,
    valid_candle,
)

DAY = 86_400_000


def _kline(open_ms, o, h, l, c, closed=True):
    close_ms = open_ms + DAY - 1
    return [open_ms, str(o), str(h), str(l), str(c), "10", close_ms, "1000", 55, "4", "400", "0"]


def test_binance_drops_running_day_and_invalid_candles():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    t0 = int((today - timedelta(days=3)).timestamp() * 1000)
    rows = [
        _kline(t0, 10, 12, 9, 11),
        _kline(t0 + DAY, 11, 10, 9, 12),          # high below close → rejected
        _kline(t0 + 2 * DAY, 12, 13, 11, -1),     # negative close → rejected
        _kline(int(today.timestamp() * 1000), 12, 13, 11, 12.5),  # still open → dropped silently
    ]
    candles, rejected = normalise_binance_klines(rows)
    assert [c["date"] for c in candles] == [(today - timedelta(days=3)).strftime("%Y-%m-%d")]
    assert rejected == 2
    c = candles[0]
    assert (c["open"], c["high"], c["low"], c["close"]) == (10, 12, 9, 11)
    assert c["quote_volume"] == 1000 and c["trade_count"] == 55 and c["taker_buy_quote_volume"] == 400


def test_binance_rejects_wrong_shape():
    with pytest.raises(http.ProviderError):
        normalise_binance_klines({"code": -1121, "msg": "Invalid symbol."})


def test_coinbase_sorted_oldest_first_and_today_dropped():
    now = datetime(2026, 10, 24, 15, tzinfo=timezone.utc)
    day = lambda d: int(datetime(2026, 10, d, tzinfo=timezone.utc).timestamp())  # noqa: E731
    rows = [[day(24), 1, 3, 2, 2, 5], [day(23), 1, 3, 2, 2.5, 6], [day(22), 1, 3, 2, 1.5, 7]]
    candles, rejected = normalise_coinbase_candles(rows, now=now)
    assert [c["date"] for c in candles] == ["2026-10-22", "2026-10-23"]
    assert candles[1]["close"] == 2.5 and candles[1]["base_volume"] == 6
    assert candles[1]["trade_count"] is None and candles[1]["quote_volume"] is None  # not provided, never invented
    assert rejected == 0


def test_coingecko_markets_percentages_become_fractions_and_unknown_ids_skipped():
    rows = [
        {"id": "bitcoin", "current_price": 80000, "market_cap": 1.6e12, "market_cap_rank": 1, "total_volume": 2e10,
         "price_change_percentage_24h": -1.5, "price_change_percentage_7d_in_currency": 3.0, "circulating_supply": 2e7,
         "max_supply": 2.1e7, "image": "https://example.com/btc.png", "last_updated": "2026-10-24T14:00:00Z"},
        {"id": "not-a-tracked-coin", "current_price": 1},
        {"id": "ethereum", "current_price": None},
    ]
    out = normalise_coingecko_markets(rows)
    assert [r["symbol"] for r in out] == ["BTC"]
    assert out[0]["change_pct_24h"] == pytest.approx(-0.015) and out[0]["change_pct_7d"] == pytest.approx(0.03)
    assert out[0]["total_supply"] is None


def test_coingecko_image_must_be_https():
    out = normalise_coingecko_markets([{"id": "bitcoin", "current_price": 1, "image": "javascript:alert(1)"}])
    assert out[0]["image_url"] is None


def test_binance_tickers():
    out = normalise_binance_tickers([{"symbol": "ETHUSDT", "lastPrice": "2400", "priceChange": "-24", "priceChangePercent": "-1.0",
                                      "highPrice": "2450", "lowPrice": "2380", "volume": "1000", "quoteVolume": "2400000",
                                      "count": 1234, "closeTime": 1792851011011},
                                     {"symbol": "UNKNOWNUSDT", "lastPrice": "1"}])
    assert len(out) == 1 and out[0]["symbol"] == "ETH"
    assert out[0]["change_pct_24h"] == pytest.approx(-0.01) and out[0]["trade_count_24h"] == 1234


@pytest.mark.parametrize("ohlc,ok", [((1, 2, 0.5, 1.5), True), ((1, 1.2, 1.1, 1.0), False), ((0, 1, 0, 1), False),
                                     ((1, float("nan"), 1, 1), False)])
def test_valid_candle(ohlc, ok):
    assert valid_candle(*ohlc) is ok
