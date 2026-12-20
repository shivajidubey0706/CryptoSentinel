# API reference

Base URL locally: `http://127.0.0.1:8000`. Interactive OpenAPI docs: `/docs` (generated from the code, so always current). The browser reaches the API through the Next.js proxy at `/api/backend/*`, which forwards to `/api/v1/*`.

Errors are JSON `{"detail": "..."}` (422 validation errors may carry a list). Status codes: 401 not signed in / bad job token, 403 missing CSRF token or app header, 404 unknown coin or no data, 409 conflict (duplicate e-mail, job already running), 422 invalid input, 429 rate limited, 503 not ready. Stack traces are never returned.

## Health

| Method & path | Notes |
| --- | --- |
| `GET /health`, `GET /api/v1/health` | Liveness, no database work |
| `GET /api/v1/ready` | 200 when the database is reachable and candles are stored, else 503. Returns counts of candles and active price models |

## Market data (public)

| Method & path | Query | Returns |
| --- | --- | --- |
| `GET /api/v1/market/overview` | – | Tracked market cap / volume, BTC share, breadth, top movers, stale symbols, all coin rows. Refreshes tickers/snapshots first if older than their TTL |
| `GET /api/v1/market/coins` | `q` (search), `sort` = rank·price·change_24h·change_7d·market_cap·volume·name, `order` = asc·desc, `limit` ≤ 200, `offset` | Paginated coin rows |
| `GET /api/v1/market/coins/{symbol}` | – | Coin row + risk summary + descriptive market summary + data quality |
| `GET /api/v1/market/coins/{symbol}/history` | `start`, `end` (YYYY-MM-DD), `indicators` (bool), `limit` ≤ 5000, `offset` | Completed daily candles with indicators (computed before slicing) |
| `GET /api/v1/market/providers/attribution` | – | Attribution strings |

A coin row has separate blocks so different measures are never mixed up:

```json
{
  "symbol": "BTC", "name": "Bitcoin",
  "price": {"value": 80005.3, "quote_currency": "USDT", "provider": "binance", "pair": "BTCUSDT",
            "kind": "last trade on exchange", "change_pct_24h": -0.0163, "as_of": "2026-10-24T14:27:41Z",
            "age_seconds": 1, "freshness": "live"},
  "exchange_volume": {"provider": "binance", "base_volume_24h": 11178.8, "quote_volume_24h": 905127909.3,
                      "trade_count_24h": 1478224, "note": "Volume and executed trades on this single exchange pair…"},
  "market": {"provider": "coingecko", "market_cap_usd": 1.61e12, "market_cap_rank": 1, "volume_24h_usd": 2.07e10,
             "circulating_supply": 20102809, "freshness": "live", "…": "…"},
  "last_candle": {"date": "2026-10-23", "open": 81416.09, "close": 81189.43, "trade_count": 2208383, "…": "…"}
}
```

`freshness` is `live` (fetched in this request), `cached` (younger than `STALE_AFTER_SECONDS`), `stale` (older, provider failing) or `missing`.

## Predictions and models (public)

| Method & path | Query | Returns |
| --- | --- | --- |
| `GET /api/v1/predictions` | – | Every coin × horizon: latest forecast, selected model, test RMSE vs no-change, signal status |
| `GET /api/v1/predictions/{symbol}` | – | Per horizon: model version and ranges, forecast (return, implied price, 80% range, P(up)), evaluation vs baselines, research signal with its checks, recent stored predictions with realised outcomes, live track record |
| `GET /api/v1/price-models` | – | Summary metrics of every active model |
| `GET /api/v1/price-models/performance` | `symbol`, `horizon` | Full stored metrics and metadata for one model |
| `GET /api/v1/price-models/{symbol}/oos` | `horizon`, `segment` = validation·test | Walk-forward out-of-sample predictions behind the metrics. `date` = last day used, `target_date` = day forecast |

`status: "current"` means the newest completed candle was available. `constant_forecast: true` means a baseline is selected, so the predicted return changes only when models are retrained. `history` lists each day once; forecasts stored after their target day closed have `made_before_outcome: false` and do not count in the live track record.

Inference runs only when a newer candle exists than the last stored prediction; nothing is retrained on a request.

## Accounts

State-changing calls need either the app header (no session yet) or the session's CSRF token.

| Method & path | Auth | Body / notes |
| --- | --- | --- |
| `POST /api/v1/auth/register` | `X-Requested-With: CryptoSentinel` | `{email, password, display_name?}` → sets `cs_session` cookie (HttpOnly, SameSite=Lax, Secure when `COOKIE_SECURE`), returns `{user, csrf_token}`. 5/hour/IP |
| `POST /api/v1/auth/login` | app header | `{email, password}`. 10/min and 60/hour per IP; account locks for 15 min after 5 failures. Unknown e-mail and wrong password give the same response |
| `POST /api/v1/auth/logout` | session + `X-CSRF-Token` | Deletes the server-side session |
| `GET /api/v1/auth/me` | optional session | `{user: null}` or `{user, csrf_token}` |
| `POST /api/v1/auth/password-reset/request` | app header | `{email}` → always 202, whether the account exists or not; processed after the response. Without SMTP the message says that no e-mail can be sent. 5/hour |
| `POST /api/v1/auth/password-reset/confirm` | app header | `{token, password}`; single-use 30-minute token; ends all sessions |
| `POST /api/v1/me/password` | session + CSRF | `{current_password, new_password}`; ends other sessions |
| `POST /api/v1/me/delete` | session + CSRF | `{password}`; deletes account, sessions, watchlist, preferences |
| `GET /api/v1/me/watchlist` | session | `{items: [{symbol, added_at}]}` |
| `PUT /api/v1/me/watchlist/{symbol}` / `DELETE …` | session + CSRF | Max 50 coins |
| `GET /api/v1/me/preferences` / `PUT …` | session (+ CSRF for PUT) | `{default_coin, default_horizon, chart_range, theme, show_indicators}`, validated |

## Data status and jobs

| Method & path | Auth | Notes |
| --- | --- | --- |
| `GET /api/v1/data-status` | public | Ticker/snapshot freshness, candle coverage per coin, provider health (`paused_until`: no calls before that time after HTTP 429), last success/failure per job, recent runs, scheduler state, active model versions, `jobs_protected` |
| `POST /api/v1/jobs/market-refresh` | `X-Job-Token`; refused with 503 when the server has no `JOB_TOKEN` | Background: new candles → snapshot → predictions. 6/hour |
| `POST /api/v1/jobs/train-price-models` | same | Background retrain + re-evaluate. 2/hour |

## Ask AI assistant

| Method & path | Auth | Notes |
| --- | --- | --- |
| `GET /api/v1/assistant/status` | public | `{configured, provider, model, message, limits}`. Never returns keys. |
| `POST /api/v1/assistant/chat` | `X-Requested-With: CryptoSentinel` | Body `{messages: [{role: "user"|"assistant", content}], page?}`. The last message must be the user's, at most 2,000 characters; at most 40 messages, of which the last 12 turns / 12,000 characters are sent. 6/min, 40/h, 150/day per IP. Responds with `text/event-stream`: `meta` (`provider`, `model`, `coins`, `sources` with `as_of`/`freshness`, `headlines` with `publisher`/`published_at`/`url`), then `delta` `{text}` events, then `done` or `error` `{detail, code}`. Errors before streaming are JSON `{detail, code}`: 503 `ai_not_configured` / `ai_auth` / `ai_model`, 429 `ai_quota` / `ai_rate_limited`, 502 `ai_unavailable` / `ai_bad_request`, 504 `ai_timeout`, 422 validation. Inside a stream, a final `error` event with `ai_refused` (the provider declined) or `ai_truncated` (`AI_MAX_TOKENS` reached) can follow partial text. |

The server adds verified data for the coins named in the question (or the coin page given in `page`): price with timestamp and freshness, market data, the last 8 daily candles, indicators, risk measures, stored forecasts with model version and test errors, and headlines of the last 7 days (BTC, ETH, SOL). No user data is sent to the provider.

## Sentiment research study (unchanged)

`GET /api/v1/status`, `/assets`, `/market/{symbol}`, `/market/quotes/live`, `/sentiment/{symbol}/daily|sources|records`, `POST /sentiment/analyze`, `GET /sentiment/engines`, `/forecasts/{symbol}/latest|history`, `/backtest/{symbol}`, `/models/performance`, `/models/runs`, `POST /jobs/refresh`, `POST /jobs/train` (now also protected by `JOB_TOKEN`), `GET /jobs/status`. See README §12 of the original study documentation, kept in the README.
