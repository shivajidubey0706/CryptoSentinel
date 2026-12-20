# Data sources

All market data shown by CryptoSentinel comes from the providers below. Nothing is synthesised: if every provider fails, the last stored value is shown with its timestamp and a **stale** label. Mocked responses exist only inside `backend/tests/`.

Provider facts below were checked on 24 Oct 2026 by calling the APIs from the development machine (responses quoted where relevant). Re-check provider terms before a commercial deployment.

## 1. Providers in use

| Data | Provider & endpoint | Key needed | What it measures | Limits (as checked) |
| --- | --- | --- | --- | --- |
| Daily OHLCV candles, base & quote volume, **trade count**, taker-buy volume | Binance public market data `https://data-api.binance.vision/api/v3/klines` (1d) | No | One exchange pair (e.g. `BTCUSDT`), quoted in **USDT** | Request weight 6,000/min per IP (from `exchangeInfo.rateLimits`); a 1,000-candle klines call costs weight 2 (`x-mbx-used-weight` header). Some cloud regions get HTTP 451. 429 → back off; repeated 429s → 418 IP ban. |
| 24 h rolling ticker (last price, 24 h change, high/low, volumes, trade count) | Binance `/api/v3/ticker/24hr?symbols=[...]` | No | Same exchange pair | One call for all coins |
| Fallback daily candles | Coinbase Exchange `https://api.exchange.coinbase.com/products/{id}/candles` (granularity 86400) | No | One USD pair (e.g. `BTC-USD`), **no trade count, no quote volume** | Max 300 candles per request; we pause 150 ms between pages. TRX has no Coinbase USD product. |
| Fallback ticker | Coinbase `/products/{id}/stats` | No | 24 h open/high/low/last/volume | One call per coin, used only for coins Binance did not return |
| Market cap, rank, FDV, circulating/total/max supply, market-wide 24 h volume, ATH | CoinGecko `https://api.coingecko.com/api/v3/coins/markets` | Optional Demo key (`COINGECKO_API_KEY`) | Aggregated across many exchanges (as reported to CoinGecko) | Public/Demo use is rate-limited; Demo plan lists 10K monthly credits and **requires attribution**. History limited to 365 days (confirmed: error 10012 for `days=400`), so CoinGecko is not used for long history. |

Attribution is displayed in the site footer, on the markets page and on each coin page.

### Sentiment research study (separate, unchanged)

| Data | Source | Licence |
| --- | --- | --- |
| BTC/ETH daily close, volume, market cap 2020 – 2 Dec 2025 | Coin Metrics Community Data (`backend/data/sample/prices_daily_coinmetrics.csv`) | CC BY-NC 4.0 (non-commercial) |
| 42,474 BTC/ETH-tagged headlines to 2 Dec 2025 | CryptoPanic news dataset by Soheil Rahsaz | CC0 |

These static files feed only the `/research` study. They are real historical data but end on 2 Dec 2025.

## 2. What the numbers mean

- **Exchange volume ≠ market volume ≠ coins sold.** Binance `quote_volume` is the USDT value traded on that single pair; `base_volume` is the number of coins traded on it; `trade_count` is the number of executed trades on it. CoinGecko `volume_24h_usd` is the volume reported across many exchanges (unaudited). Every volume is labelled with its scope in the UI and API.
- **USDT vs USD.** Binance prices are in USDT, Coinbase in USD. The quote currency is returned with every price and candle.
- **Latest price** = last trade on the exchange pair (Binance, fallback Coinbase, last resort CoinGecko's market price), labelled with provider, pair and age.

## 3. Time conventions

- Every timestamp is UTC. A daily candle covers 00:00–24:00 UTC of its date.
- Only **completed** days are stored: Binance candles whose close time is in the future and Coinbase buckets dated today are dropped.
- The series for a coin sits on a complete calendar index. Days no provider covers stay empty; they are never interpolated or forward-filled.

## 4. Ingestion pipeline (`backend/app/services/market_store.py`)

1. **Fetch** with timeouts, bounded retries and back-off (`app/services/http.py`). On request paths the back-off is capped at 2 s, and a failing provider is retried at most every 30 s. After HTTP 429 from CoinGecko the pause is 5 minutes and doubles up to 30, or as long as `Retry-After` asks.
2. **Validate**: shape checks; prices must be positive and finite; high ≥ max(open, close, low) and low ≤ min(open, close, high); candle open time must be a UTC midnight. Rejected rows are counted in the job report.
3. **Normalise** to one record shape and **upsert** keyed on `(symbol, date, provider)`: re-running inserts nothing new (verified: second backfill reported 0 inserted / 0 updated).
4. **Resume**: each provider restarts from its own last stored day minus a 2-day overlap (to pick up late corrections), or from `BACKFILL_START`. Binance is paginated 1,000 days per call, Coinbase 300.
5. **Fallback**: a secondary provider only fills days newer than the newest candle from any provider, so it never overwrites the primary series. When both cover a day, `OHLCV_PROVIDERS` order decides which is read.
6. **Record** every provider call in `provider_status` (last success, last error, consecutive failures, latency) and every run in `job_runs` (trigger, rows inserted/updated, per-coin report, error).
7. **Retention**: market snapshots older than `SNAPSHOT_RETENTION_DAYS` (30) are pruned; candles and tickers are bounded by design (one row per coin-day / per coin).

## 5. Data available after the initial backfill (24 Oct 2026)

48,761 Binance daily candles, no missing days, latest completed day 2026-10-23:

| Coin | First day | Days | | Coin | First day | Days |
| --- | --- | --- | --- | --- | --- | --- |
| BTC | 2017-08-17 | 3,355 | | ADA | 2018-04-17 | 3,112 |
| ETH | 2017-08-17 | 3,355 | | LINK | 2019-01-16 | 2,838 |
| BNB | 2017-11-06 | 3,274 | | XLM | 2018-05-31 | 3,068 |
| XRP | 2018-05-04 | 3,095 | | BCH | 2019-11-28 | 2,522 |
| SOL | 2020-08-11 | 2,265 | | LTC | 2017-12-13 | 3,237 |
| TRX | 2018-06-11 | 3,057 | | AVAX | 2020-09-22 | 2,223 |
| DOGE | 2019-07-05 | 2,668 | | DOT | 2020-08-18 | 2,258 |
| NEAR | 2020-10-14 | 2,201 | | UNI | 2020-09-17 | 2,228 |
| SUI | 2023-05-03 | 1,270 | | ATOM | 2019-04-29 | 2,735 |

All series end on 2026-10-23 (values from a database query of `ohlcv_daily`). Live tickers and CoinGecko snapshots for all 18 coins were fetched successfully on the same day.

## 6. Adding a coin

Add a `Coin(...)` entry in `backend/app/coins.py` with identifiers verified against each provider's listing, then run `python scripts/pipeline.py backfill --coins NEW` and `python scripts/pipeline.py train-price-models --coins NEW`.
