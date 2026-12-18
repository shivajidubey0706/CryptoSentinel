# Implementation report

Six rounds of work, newest first.

- **Round 6 (18 Dec 2026):** the research page uses current candles and real headlines instead of a frozen dataset, on branch `research-live-data`. Not deployed.
  - **Data:** Binance candles for BTC, ETH and SOL; headlines from publisher RSS feeds and the GDELT archive, with publisher, time and link. The 2020–2025 dataset is kept as history.
  - **Labels:** live, cached, stale, historical or unavailable, computed from the stored data (`/api/v1/research/status`).
  - **Automation:** the daily refresh also collects news, scores it and updates the 1- and 3-day forecasts; the weekly job retrains the study.
  - **Result:** no model beats "no change" and sentiment does not help. Figures and gaps are in the README, section 8.

- **Round 5 (17 Dec 2026):** production audit on branch `cryptosentinel-production-fixes`. Details below and in [docs/BUG_FIX_REPORT.md](docs/BUG_FIX_REPORT.md).

- **Round 4 (25 Oct 2026):** provider `ConnectError`s traced to the laptop resuming from sleep (not code), plus real reliability fixes.
  - **Security:** job endpoints now fail closed with a strong local `JOB_TOKEN`.
  - **Audits:** candles (0 problems) and models (0 issues) audited with new read-only scripts.
  - **UI:** site-wide section backdrops and a clearer status page.
  - **Tests:** backend 107 passed. Browser: 11 routes × 3 modes, 26/26 and 40/40.
  - **Details:** [docs/PROVIDER_CONNECTIVITY_REPORT.md](docs/PROVIDER_CONNECTIVITY_REPORT.md), [docs/BUG_FIX_REPORT.md](docs/BUG_FIX_REPORT.md), [docs/UI_ENHANCEMENT_REPORT.md](docs/UI_ENHANCEMENT_REPORT.md).

- **Round 3 (25 Oct 2026):** premium theme, top market ticker, layered hero backdrop, scroll experience and progress bar, and an Ask AI root-cause fix.
  - The fix: `backend/.env` was missing, keys are now hot-reloaded, and the Anthropic request settings are updated.
  - Full details: [docs/UI_ENHANCEMENT_REPORT.md](docs/UI_ENHANCEMENT_REPORT.md).
  - Backend: 86 tests pass. Browser checks: 26/26 for the new features, and 40/40 on the earlier regression suite.
  - A real AI answer has not been verified (no key available).

- **Round 2 (25 Oct 2026):** bug fixes, animations, sign-in modal and Ask AI.
- **Round 1 (24 Oct 2026):** real market data, models, accounts and website. Its report follows unchanged after round 2.

The bug details are in [docs/BUG_FIX_REPORT.md](docs/BUG_FIX_REPORT.md).

---

# Round 5: production audit (17 Dec 2026)

**Status: fixed and tested locally, not deployed.** The live site keeps its old behaviour until this branch is merged and the settings in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (section 0) are in place.

| Topic | Result |
| --- | --- |
| Root cause | The Render backend loses its disk, so it has no candles or models; the daily workflow has no `API_BASE_URL`; old forecasts were not marked as old |
| Fix | Seed bundle (about 17 MB) restored at start-up, automatic catch-up, stale labels, retries, a workflow that confirms the result |
| Providers | Binance (primary candles and prices), Coinbase (fallback), CoinGecko (market cap, supply). All three reached and compared on 17 Dec 2026 |
| Models | Retrained on data to 16 Dec 2026. A baseline is selected for all 36; no ML model beats "no change" significantly ([results](docs/ML_METHODOLOGY.md#5-results-of-the-reference-run)) |
| New metrics | F1, calibration error, AUC, price MAPE, RMSE relative to no-change |
| Daily refresh | Three attempts a day by GitHub Actions, plus catch-up on page views. **0 of 15 scheduled runs have succeeded so far** |
| Weekly training | New workflow `weekly-train.yml`, which opens a pull request. Not run yet: it needs to be on `main` |
| Database | SQLite kept. Suitable with a persistent disk; the current host has none, so **accounts and watchlists on the live site are lost at every restart** |

## Tests (17 Dec 2026)

| Check | Result |
| --- | --- |
| `python -m pytest -q` | 130 passed, 0 failed, 0 skipped |
| `npm ci`, `typecheck`, `lint`, `build` | All pass; 22 static pages |
| `verify_models.py` | 36 models loaded, metrics recomputed and inference reproduced; 0 issues |
| `audit_candles.py --live` | 0 problems |
| Browser (Chrome, production build, empty-disk backend) | 57 of 58 checks passed on the final build: 18 routes at desktop and phone width, forecasts, stale and outage states, sign-up, watchlist. The one failure was a timeout loading `/login` at phone width; it passed in the previous run and in 15 repeat loads afterwards, and the cause was not found |
| Refresh job | Two days removed from 18 coins, job called: 401 without a token, 403 with a wrong one, then 36 of 36 forecasts current |

Not tested: the live deployment of this branch, the two workflows on GitHub, the Docker image (Docker is not installed here), real password-reset e-mail, Ask AI answers (no key used).

## Remaining limits

- Forecasts made on the live server after the bundle was saved are lost when it restarts, until it has a disk.
- A sleeping Render instance takes about a minute to answer the first visitor.
- GitHub starts scheduled runs late, by 1 to 21 hours so far.
- The seed bundle adds about 8 MB to the repository each time it is refreshed.

# Round 2: fixes, animations, sign-in modal and Ask AI (25 Oct 2026)

## A. Summary

| Area | Result |
| --- | --- |
| **The overlay's 28 issues** | One root cause: weekly chart buckets labelled without a year ("13 Jan" for both 2025 and 2026) were used as React keys in `SvgCharts.tsx`. Fixed with ISO-date keys and year-aware labels. Two smaller warnings were also fixed (`scroll-behavior`, a pandas deprecation). The dev console now has 0 errors on every page. |
| **Animations** | 10 effects, all CSS/SVG with no new packages. They respect `prefers-reduced-motion` and pause when off-screen or when the tab is hidden. |
| **Sign-in modal** | Opens once on first visit for signed-out visitors, with "Continue as guest". It uses the existing backend auth (scrypt hashes, HttpOnly session cookie, CSRF). No second auth system was added. |
| **Ask AI** | Floating chat with streaming answers. It uses a server-side, provider-agnostic service (Anthropic or OpenAI-compatible) grounded in this site's verified data. **No AI key is configured on this machine, so no real AI answer was produced.** The panel says so and never fabricates one. Streaming was verified end to end with a local mock provider. |
| **Database** | The existing SQLite database was kept, no schema change was needed, and no data was deleted. Supabase was evaluated and not adopted (§E). |
| **Tests** | Backend: 83 passed (71 + 12 new). Frontend: typecheck, lint and build pass. Browser end-to-end: 40/40 checks. |

## B. Animations and how to see them

| Effect | Where / how to interact | Implementation |
| --- | --- | --- |
| Floating coin background | Home hero and the sign-in modal header. A dozen faint coins (₿, Ξ and abstract) drift slowly. | `components/motion/CoinField.tsx`: CSS transforms only, so the GPU composites them. Paused by IntersectionObserver when off-screen and on `visibilitychange` when the tab is hidden. Fewer coins on phones. Uses the Unicode currency signs, not trademarked logos. |
| Market pulse | The Live/Cached badge next to each price. A soft ring plays twice **only when a new provider timestamp arrives** (or once on load if the data was fetched during that request). | `FreshnessBadge` + `useArrivals` in `components/market/bits.tsx`. It replaced a ring that pulsed forever, which implied live movement. |
| Price change flash | Prices tint green or red for 0.9 s when the refreshed value really differs from the previous one. It never animates on first render. | `FlashValue` (existing, kept) |
| Interactive charts | Candles and line charts: crosshair with a read-out (existing). Sentiment stacked bars: hover dims the other bars; focus the chart and use ← → Home End to read each bar. Feature-contribution bars grow in from zero. | `SvgCharts.tsx` |
| Forecast visual | `/predictions`: the 60-day observed history draws itself as a solid blue line. Then the model forecast (dashed amber) and its 80% range (shaded cone) fade in from the last close, with a 1-day/7-day toggle. Hover or arrow keys read out each day or the forecast. There's a text summary for screen readers. | `components/charts/ForecastChart.tsx` |
| Scroll reveal | Landing sections and feature cards fade up as they enter the viewport. | `Reveal` (existing) |
| Coin cards | Lift, accent border and glow on hover or keyboard focus. | `.coin-card` |
| Page transitions | Each page fades up on navigation. The header, modal and chat stay mounted. | `app/template.tsx` + `.page-enter` |
| Skeletons | Shimmering placeholders shaped like the real coin cards, stat tiles, coin table and candle chart. | `CoinCardSkeleton`, `StatTilesSkeleton`, `TableSkeleton`, `ChartSkeleton` in `components/ui/Skeleton.tsx` |
| Ask AI | The button lifts on hover; the panel scales in from the corner and out on close. Messages rise in, there's a typing indicator while waiting, and text streams in. | `components/assistant/AskAI.tsx` |

**Reduced motion:** all durations go to roughly zero, the coin drift, shimmer and typing animations are switched off, and hover lifts are disabled. A browser check confirmed `animation-name: none` on the coins with reduced motion emulated.

## C. Sign-in modal and authentication

- **Existing system reused.** The modal calls the same `login`/`register` functions as `/login` (`lib/session.tsx`), which hit FastAPI.
  - Passwords are hashed with stdlib `hashlib.scrypt` and a per-user salt.
  - Server-side sessions use an HttpOnly, SameSite=Lax cookie (`Secure` when `COOKIE_SECURE=true`).
  - Each session has a CSRF token.
  - Login is rate-limited (10/min, 60/h per IP), with a 15-minute lockout after 5 failures and generic error messages.
  - Supabase Auth was not added: a second, conflicting auth system would be riskier than the working one. It was evaluated in §E.
- **Behaviour:**
  - Opens 0.9 s after the first visit when the backend confirms the visitor is signed out.
  - Not shown on `/login`, `/signup` or the reset pages, or when the backend is unreachable.
  - Shown once per browser: a `cs.welcome-shown.v1` flag in localStorage, with an in-memory fallback if storage is blocked. That flag is the only thing stored.
  - Also opens from the header "Sign in" button and from a signed-out watchlist star (with a message saying why).
- **Contents:**
  - Brand, heading and a short list of account benefits.
  - Sign in / Create account switch.
  - E-mail and password fields with a show/hide toggle, plus an optional display name when signing up.
  - Field-level validation on blur and submit, with server errors shown in an alert.
  - A spinner while working, then a success screen with an animated check before it closes itself.
  - "Forgot password?" goes to the existing reset flow; e-mail is only sent when SMTP is configured, as before.
  - **"Continue as guest →"** and the close button both dismiss it; every public page works without an account.
- **Accessibility:**
  - `role="dialog"` with `aria-modal`, a label and a description.
  - Focus starts in the e-mail field, Tab is trapped inside, Escape closes, and focus returns to where it was.
  - Background scrolling is locked while it's open.
  - It fits a 390 px screen.
- **The page forms** (`/login`, `/signup`, `/reset-password`) also got the password visibility toggle.
- **Verified end to end through the real backend:**
  - Sign-up worked and `/auth/me` returned the new user.
  - The cookie is invisible to `document.cookie`, and the password appears in neither localStorage nor sessionStorage.
  - The session survived a reload.
  - A watchlist write and read persisted; a write without the CSRF token got 403.
  - Logout ended the session, after which the protected API returned 401.
  - **Isolation:** a second account saw an empty watchlist, the first account's CSRF token was refused for the second session (403), and requests with no cookie got 401.
  - All three test accounts were deleted afterwards through `/me/delete`.

## D. Ask AI

**Request path:** Browser → `/api/backend/api/v1/assistant/chat` (same-origin Next.js proxy) → FastAPI `app/routers/assistant.py` → `app/services/assistant.py` → provider. The provider is either Anthropic's Messages API or any OpenAI-compatible Chat Completions endpoint.

**Configuration** (all in `backend/.env`; nothing goes in the frontend):

| Variable | Meaning |
| --- | --- |
| `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` | Enables the assistant. Without either, `/assistant/status` reports "not configured" and chat returns 503 `ai_not_configured`. |
| `AI_PROVIDER` | `anthropic` or `openai`; empty means whichever key is set |
| `AI_MODEL` | Optional for Anthropic (default `claude-sonnet-5-5`); required for OpenAI-compatible providers |
| `OPENAI_BASE_URL` | For OpenAI-compatible services (default `https://api.openai.com/v1`) |
| `AI_MAX_TOKENS`, `AI_TIMEOUT_SECONDS` | 900 and 60 by default |

**Grounding (no invented numbers):**

- Before each answer the server finds the coins in the question. Tickers must be in capitals or written as `$link`, so lower-case ordinary words like "near" and "link" don't count; full names do. The coin page the user is on is also included.
- For up to 3 coins it adds verified data from the database:
  - current price with provider, timestamp and freshness label;
  - CoinGecko market cap and volume;
  - the last 8 completed daily candles with returns;
  - indicator values (SMA, RSI, MACD, volatility, drawdown) and the descriptive summary;
  - risk measures;
  - for each horizon: the stored forecast, 80% range, P(up), model version and training date, the selected model, test RMSE against no-change, signal status and the live track record.
- It also adds a market overview (top movers, breadth), how up to date the data is and model counts.
- The system prompt requires every figure to come from that block, with its timestamp. It also requires the assistant to:
  - say plainly when data is missing or stale;
  - not claim to know *why* a price moved, since there's no news feed;
  - always mention forecast uncertainty and the comparison with the baseline;
  - never recommend buying, selling or holding, never promise returns, and never claim to see accounts, change settings or trade.
- **Nothing personal is sent:** no e-mail, session, watchlist or IP address. The test suite checks this, and the mock-provider run confirmed it.

**Safety and limits:**

- Requires the app header (`X-Requested-With`), so other websites can't post to it cross-site.
- Pydantic validation: user and assistant roles only, up to 40 messages, questions up to 2,000 characters.
- History is trimmed to the last 12 turns and 12,000 characters, then merged so roles alternate.
- Rate limits: 6/min, 40/h and 150/day per visitor IP.
- Timeouts: 10 s to connect, 60 s to read.
- Provider errors are mapped to clear messages: key rejected, model not available, quota used up, rate-limited, provider unavailable, timeout, network failure.
- Error bodies are never logged (they can echo the request), and the key never appears in a response. The tests check both.

**Streaming:** server-sent events (`meta` → `delta`… → `done` or `error`). The panel renders text as it arrives and has a Stop button. A safe formatter handles paragraphs, bullets, **bold** and `code` as React text, never HTML. Under each answer is a "data used" line, e.g. "ETH as of 24 Oct 2026, 22:17 UTC (cached)".

**Panel:**

- Floating button on every page.
- Chat panel with timestamps, a typing indicator, and suggestion chips that depend on the page (coin pages, `/predictions`, `/models`).
- New chat, Stop and Try again buttons.
- Enter sends; Shift+Enter adds a new line.
- Escape closes and returns focus to the button.
- Full-screen on phones.
- Says "Educational only, not financial advice".

**What was verified:**

| Check | Result |
| --- | --- |
| No key configured (this machine): status endpoint, chat endpoint, UI | 503 `ai_not_configured` with setup instructions. The panel shows the message, and the input and suggestions are disabled. **No answer is simulated.** |
| Provider error mapping and network/timeout handling | 12 pytest cases using mocked HTTP transports for both API formats |
| Streaming through backend + Next.js proxy + browser | Run on a separate backend (:8001) and production frontend (:3001) pointed at a **local mock** OpenAI-compatible server that streams a reply labelled "[MOCK PROVIDER]". Chunks arrived about 0.4 s apart through the proxy (not buffered). The browser rendered partial and then full text, bold and lists, and the data-used line, with 0 console errors. The mock received ETH's live price with timestamp, the last candles, and both forecasts with version and test RMSE, with no e-mail and no session. |
| A real Anthropic/OpenAI answer | **Not tested: no API key is available here.** Set a key in `backend/.env`, restart the backend, and ask a question in the panel. |

## E. Database decision

**The existing SQLite database is kept.** It already holds:

- users (scrypt hashes), sessions (hashed tokens), password resets, watchlists and preferences, which are user-owned and separate from market tables;
- candles keyed by (symbol, date, provider) with idempotent upserts;
- tickers, snapshots, provider status, job runs, models with versions and metrics, and an append-only prediction history.

Its migrations run automatically and are additive only. This round added **no schema changes**, and no data was moved or deleted.

**Supabase / managed Postgres** was evaluated and not adopted for now:

- Everything listed in the brief already works and is tested.
- A second auth provider would conflict with the working sessions and CSRF.
- Row Level Security matters most when the browser talks to the database directly, which this architecture never does: every query goes through FastAPI with server-side authorization.

**When to switch:** if you run more than one backend instance, or a host without a persistent disk. SQLite allows one writer, and the file must survive restarts. That would be a planned migration (export, schema in Postgres, swap `app/db.py`), not something done automatically. See `docs/DEPLOYMENT.md`.

## F. Market data (Phase 7 check)

- Prices come from real Binance responses, with Coinbase as the fallback.
- Market cap, supply and volume come from real CoinGecko responses.
- The "Cached" label was correct: on inspection the BTC price was a real Binance response 33 s old, inside its 60 s refresh window. "Live" appears only on the request that actually fetched from the provider.
- There are no mock arrays in the app. Mocks exist only inside `backend/tests/` and the mock provider used for the streaming check, which lives outside the project (the session's temporary folder).
- Candles are completed UTC days, ordered, with gaps left empty rather than filled.
- Forecasts come from the stored model inference (`pm_predictions`).

## G. Files changed or added (round 2)

**Backend:**

| File | Change |
| --- | --- |
| `app/services/assistant.py` | New: provider client and error mapping |
| `app/routers/assistant.py` | New: chat and status endpoints, grounding context |
| `app/config.py` | AI settings |
| `main.py` | Router registration |
| `app/services/indicators.py` | Concat sort made explicit |
| `tests/test_assistant.py` | New: 12 tests |
| `.env.example` | AI section |

**Frontend:**

| File | Change |
| --- | --- |
| `components/charts/SvgCharts.tsx` | Duplicate-key fix, hover and keyboard read-outs, bar growth |
| `components/dashboard/SentimentSection.tsx`, `PredictionSection.tsx` | Keys and labels |
| `app/layout.tsx` | `data-scroll-behavior`, providers, Ask AI |
| `app/template.tsx` | New: page transition |
| `app/globals.css` | Motion, skeleton, modal and chat styles; reduced-motion rules |
| `components/assistant/AskAI.tsx` | New |
| `components/auth/AuthModal.tsx` | New |
| `components/auth/AuthForms.tsx` | Shared `Field`/`PasswordField` with visibility toggle and inline errors |
| `components/motion/CoinField.tsx` | New |
| `components/charts/ForecastChart.tsx` | New |
| `components/ui/Skeleton.tsx`, `ui/index.ts` | Shaped skeletons |
| `components/market/bits.tsx` | Arrival pulse; signed-out star opens the modal |
| `components/layout/AppShell.tsx` | Header "Sign in" opens the modal |
| `components/landing/Landing.tsx`, `market/MarketsView.tsx`, `market/CoinDetailView.tsx`, `predictions/PredictionsView.tsx` | Skeletons, coin field, hover cards, forecast chart |
| `app/api/backend/[...path]/route.ts` | `no-transform` so streams aren't buffered |

**Docs:** `docs/BUG_FIX_REPORT.md` (new), this report, `docs/API.md`, `docs/DEPLOYMENT.md`, `README.md`.

## H. Tests run in round 2 (actual results)

| Command / check | Result |
| --- | --- |
| `python -m pytest -q tests` (backend) | **83 passed** |
| `npm run typecheck`, `npm run lint` | pass, no output |
| `npm run build` (Next 16.4.3) | pass, 22 routes |
| Dev-server console sweep (15 pages + 5 research presets) | 0 errors, 0 warnings |
| Production server sweep (11 pages + 404) at 390 px and 1440 px | 0 console errors, no horizontal overflow |
| Browser end-to-end (`e2e.mjs`, 40 checks, fresh profiles, desktop + mobile with reduced motion) | **40/40**: first-visit modal; focus and Tab trap; Escape and guest; not shown again on later pages; header open; field validation; password toggle; real sign-up; HttpOnly cookie; no password in storage; session persists; watchlist persists; CSRF enforced; Ask AI open, not-configured message and disabled send, page-aware chips, Escape; chart keyboard read-outs; logout; 401 after logout; mobile modal fits; reduced motion stops drift; mobile Ask AI full-width; no console errors |
| Cross-user isolation (curl through the proxy) | Second user: empty watchlist; first user's CSRF token refused (403); no cookie gives 401 |
| Mock-provider streaming (backend :8001 + `next start` :3001) | Incremental chunks; UI rendered the stream; grounding payload checked |

**Not run:** a real AI provider (no key); real e-mail delivery (no SMTP); a screen-reader session (only automated accessibility checks were run); Safari or Firefox (Chrome only).

## I. Commands

```powershell
# Backend (from backend/)
.venv\Scripts\Activate.ps1
uvicorn main:app --port 8000          # add --reload while developing
python -m pytest -q tests

# Frontend (from frontend/)
npm run dev                            # http://localhost:3000
npm run typecheck; npm run lint; npm run build; npm start

# Enable Ask AI: add to backend/.env, then restart the backend
#   ANTHROPIC_API_KEY=...        (or OPENAI_API_KEY=... plus AI_MODEL=...)
```

## J. Remaining issues and limits

- **Ask AI with a real provider is untested here** (no key). The default Anthropic model id `claude-sonnet-5-5` is used when `AI_MODEL` is empty; set `AI_MODEL` if your account uses a different model.
- **The assistant doesn't search the web.** It can describe a price move but can't verify its cause, and it says so.
- **Password-reset e-mails** still need SMTP settings.
- **The sign-in modal's "seen" flag is per browser.** Clearing site data shows it once more, which is intended.
- **Third-party deprecation warnings** remain in the backend test output (slowapi, vaderSentiment, Starlette TestClient).
- **The project is still not under Git.** Commit this state before further changes.

---

# Round 1: real data, models, accounts and website (24 Oct 2026)

Before-state: [PROJECT_AUDIT.md](PROJECT_AUDIT.md). The original source is archived in `.backup/original-source-2026-10-24.tar.gz` (the project is not under Git). The report from the earlier Bullseye → sentiment-study conversion is preserved at the end of this file.

## 1. What was broken or missing at the start

- **Empty database**: the pipeline had never run; every page showed "no data". `/api/v1/forecasts/BTC/latest` → 404.
- **Stale static data by default**: sample mode only, bundled data ending 2 Dec 2025 (~11 months old).
- **Only 3 assets**, no market table, coin pages, market cap/supply, trade counts or freshness tracking. Live history capped at 365 (CoinGecko) / 1,000 (Binance) days, no resumable backfill.
- **No scheduler** and no job history.
- **Price models**: few features, no persisted artefacts (refit on every run, then discarded), no direction model, no interval-coverage check, no cost-aware backtest.
- **No user accounts**, watchlist or preferences.
- **Security**: unauthenticated job endpoints by default; rate limits keyed on the proxy's IP (shared by all visitors); `next@16.2.6` with a critical advisory plus 5 vulnerable transitive packages; up to 60 s blocking sleeps on provider 429s inside request threads.
- **Stale root `.env.example`** describing the old Bullseye stock app; `frontend/.gitignore` also ignored `.env.example`.

## 2. What changed and why

### Data (Phase 3–4)
- `app/coins.py`: 18-coin registry; every CoinGecko ID, Binance pair and Coinbase product verified against the providers' live listings.
- `app/services/providers.py`: Binance klines (paginated, from listing day) and 24 h tickers; Coinbase candles (300/page) and stats as fallback; CoinGecko markets. Pure normalisers validate shape, positivity and OHLC consistency, drop the running day, and never invent fields a provider lacks.
- `app/services/market_store.py`: idempotent upserts, resumable per-provider backfill with a 2-day overlap, fallback that only fills newer days, complete-calendar series with gaps kept as gaps, TTL-based refresh on read with short back-off caps and a 30 s retry throttle, `live / cached / stale / missing` labels, snapshot retention.
- `app/services/jobs.py`: `job_runs` (trigger, status, rows, details, error) and `provider_status` (last success/error, consecutive failures, latency).
- `app/services/scheduler.py`: idempotent `daily_refresh` and `weekly_train`; optional in-process scheduler protected by a database lease; CLI `scheduler` worker; GitHub Actions trigger (`.github/workflows/daily-refresh.yml`); cron / Task Scheduler instructions in `docs/DEPLOYMENT.md`.
- DB migration 2 (additive): `ohlcv_daily`, `market_snapshots`, `exchange_tickers`, `provider_status`, `job_runs`, `pm_models`, `pm_oos`, `pm_predictions`, `users`, `sessions`, `password_resets`, `watchlist`, `user_preferences`. Applied automatically; existing tables untouched.

### ML (Phase 5–6)
- `app/services/price_models.py`: 23 causal features + 4 BTC-context features; baselines (no-change, historical mean, base rate), ridge, histogram gradient boosting, logistic regression, gradient-boosting classifier; expanding walk-forward with an h-day embargo; final 365 days held out as an untouched test year; selection on validation only; validation-based 80% intervals with measured test coverage; Diebold–Mariano vs no-change; volatility regimes; cost-aware long/cash backtest; versioned joblib artefacts with metadata; inference that loads artefacts and never retrains; append-only predictions with realised outcomes.
- `app/services/indicators.py`: SMA/EMA/RSI/MACD/Bollinger, realised volatility, drawdown, historical VaR/CVaR, beta/correlation to BTC, stress-scenario replay, and a purely descriptive market summary.
- Research signal (`app/routers/predictions.py`): a stance appears only if the model beats no-change on validation **and** is significantly better on test (DM p < 0.05) **and** its backtest beats buy-and-hold on test. Never "buy/sell", never leverage, no trading connection.

### Accounts and security (Phase 7, 10)
- `app/services/auth.py`: stdlib scrypt (N=2^17, r=8, p=1, per-user salt, parameters stored for future upgrades, rehash on login), constant-time comparison, timing-equalised unknown-user path, 5-failure / 15-minute lockout, 256-bit session tokens stored only as SHA-256 hashes, sliding 14-day expiry, per-session CSRF token, single-use 30-minute reset tokens (hashed), SMTP delivery when configured, all sessions ended on password change/reset, account deletion. No new dependency (the user's running server uses the global Python, which would have broken on reload).
- `app/deps.py`: visitor IP from the proxy's `X-Forwarded-For`, trusted only per `TRUST_PROXY_HEADERS` and, when set, `PROXY_SHARED_SECRET`; `slowapi` limits on every auth and job route; job token now guards new and old job endpoints; app-header requirement on login/signup/reset.
- Next.js proxy: forwards each `Set-Cookie` separately and passes the visitor IP (+ optional shared secret).
- `next` 16.2.6 → **16.4.3** and `eslint-config-next` 16.4.3 (minor upgrade; `npm audit fix` without `--force`) → 0 vulnerabilities.
- HTTP client: `max_wait` caps back-off on request paths; 418/451 are treated as failures, not retried.

### Website (Phase 8)
New pages: landing, markets, coin detail, predictions, models, watchlist, account, login, signup, forgot/reset password, help & methodology, risk disclosure; extended status page; the research dashboard moved to `/research`. Existing design tokens, primitives, theme system and chart wrapper were reused; one new chart component (candlesticks + volume + moving averages). Animations: value flash only when a live price actually changes, a single soft pulse ring only on live data, scroll reveals, view fades, skeletons; all disabled under `prefers-reduced-motion`. Every summary figure on the landing, models and predictions pages is computed from API data (three sentences I had first written as fixed text were changed to computed values before release).

### Docs and config (Phase 12–13)
`README.md` (restructured, study sections preserved), `docs/DATA_SOURCES.md`, `docs/ML_METHODOLOGY.md`, `docs/API.md`, `docs/DEPLOYMENT.md`, `backend/Dockerfile`, `backend/.dockerignore`, `render.yaml`, all three `.env.example` files.

## 3. Data providers integrated (all verified live from this machine)

| Provider | Used for | Verified |
| --- | --- | --- |
| Binance public data API | Daily candles since listing, 24 h tickers, trade counts | 48,761 candles stored; tickers for 18/18 coins |
| Coinbase Exchange | Fallback candles and tickers | Live fetch of BTC-USD candles 2026-10-01 → 10-23 (23 rows, 0 rejected) |
| CoinGecko | Market cap, rank, supply, market-wide volume, ATH | Snapshots for 18/18 coins |

## 4. Data available and freshness (at 24 Oct 2026, ~14:50 UTC)

- 18 coins, 48,761 daily candles, **0 missing days**, from 2017-08-17 (BTC, ETH) to **2026-10-23**, the last completed UTC day. Per-coin ranges: `docs/DATA_SOURCES.md` §5.
- Exchange tickers and CoinGecko snapshots refreshed on demand (60 s / 300 s TTL) and labelled live / cached / stale with their age.
- Sentiment study: bundled data to 2 Dec 2025 (static, as before), re-run today.

## 5. Models trained and results

Version `pm-20261024T142244Z-67df59`, 36 models (18 coins × 1-day and 7-day), all artefacts load and produce predictions (`/api/v1/ready` reports 36 active). Full table: `docs/ML_METHODOLOGY.md` §5.

- Validation: best ML model ahead of no-change in 8/36 cases, by at most 0.19% RMSE. A baseline was selected in 30/36.
- Untouched test year: the 6 selected ML models had RMSE 1.0002–1.0086 × no-change (none better). DM p < 0.05 in 8 cases, **all with ML worse**.
- Direction: no classifier beat the base rate on validation Brier score (0/36).
- 80% intervals covered 77.5–99.5% of test outcomes.
- Research signals: 0/36 pass the evidence checks, so no stance is shown anywhere.
- Sentiment study re-run: VADER + crypto lexicon selected; zero-return baseline selected for BTC and ETH at 1 and 3 days (consistent with the README's documented findings).

**Conclusion:** no forecasting edge was found. The site presents forecasts as estimates next to the baselines they failed to beat.

## 6. Tests run (actual results)

| Check | Result |
| --- | --- |
| Original backend suite before changes (fresh venv, Python 3.14.8) | 27 passed |
| Backend suite after changes `python -m pytest -q tests` | **71 passed** in 47 s (44 new tests; warnings are third-party deprecations) |
| `npm run typecheck` / `npm run lint` | pass / pass (no findings) |
| `npm run build` (Next 16.4.3) | pass (all 19 pages, proxy route, sitemap, robots) |
| `npm audit` | 0 vulnerabilities |
| Production server (`next start`) HTTP check of 19 pages + sitemap | all 200; unknown route and invalid coin symbol 404 |
| Security headers on responses | HSTS, `X-Frame-Options: DENY` (confirmed: it blocked my iframe test harness), nosniff, referrer policy |
| End-to-end through the proxy (curl) | register 201 with HttpOnly cookie → `/auth/me` → watchlist PUT without CSRF 403 → with CSRF 200 → logout → watchlist 401 → login → watchlist persisted; login without app header 403. Test user deleted afterwards. |
| Headless Chrome over DevTools protocol, 390 / 820 / 1440 px | no console errors, exceptions or failed requests on any page; no horizontal overflow (one 14 px table overflow on `/status` at 390 px found and fixed) |
| Real ingestion | backfill 48,761 rows; second run 0 inserted / 0 updated |
| User's running backend on :8000 (auto-reloaded) | `/api/v1/ready` 200 with 48,761 candles, 36 models |

Not run: Docker image build (Docker is not installed on this machine), real e-mail delivery (no SMTP), any production deployment, screen-reader testing.

## 7. Exact commands

```powershell
# backend (from backend/)
.venv\Scripts\Activate.ps1
uvicorn main:app --port 8000
python scripts/pipeline.py daily-refresh          # run daily (or SCHEDULER_ENABLED=true)
python scripts/pipeline.py train-price-models     # weekly retrain
python -m pytest -q tests

# frontend (from frontend/)
npm run dev                                       # http://localhost:3000
npm run build; npm start                          # production
```

## 8. Missing credentials / external setup

- **SMTP** (`SMTP_*`) for password-reset e-mails. Without it the reset form works but cannot send mail (the UI says so).
- **`JOB_TOKEN`**, **`PROXY_SHARED_SECRET`**, `COOKIE_SECURE=true`, `CORS_ORIGINS`, `PUBLIC_SITE_URL` for production.
- Optional `COINGECKO_API_KEY` (Demo) for higher CoinGecko limits.
- A host with a **persistent disk** (see `docs/DEPLOYMENT.md`).

## 9. Working locally (verified)

Real data ingestion and refresh, markets table, coin pages with charts/indicators/risk, predictions and models pages, accounts with watchlist and preferences, data-status page, sentiment research pages, CLI jobs, all tests.

Note: the `next dev` server that was already running on port 3000 (PID 25480) was found stopped near the end of the session, most likely because `node_modules/next` was replaced during the security upgrade. Restart it with `cd frontend; npm run dev`. The already-running backend on port 8000 reloaded the new code automatically and is serving it.

## 10. Remaining before production

1. Choose a host with a persistent volume; deploy backend (Dockerfile / `render.yaml`) and frontend (Vercel); set the secrets above.
2. Verify Binance reachability from the host's region (else Coinbase fallback; TRX has no Coinbase pair).
3. Enable the scheduler or the daily GitHub Actions trigger and confirm a successful run on `/status`.
4. Configure SMTP and test a reset e-mail end to end.
5. Put the project under Git (`git init`) before further changes; back up the database volume.
6. For multiple backend instances or heavy traffic, migrate SQLite to PostgreSQL (not implemented).
7. Optional: accessibility audit with a screen reader; light-theme visual pass (dark theme was checked by screenshot).
8. Licences: Coin Metrics sample (research study) is non-commercial; CoinGecko attribution must stay visible.

---

## Appendix: earlier report (Bullseye → sentiment study conversion)

Kept: Next.js 16 / React 19 / Tailwind 4 app, `components/ui` primitives, light/dark theme, `/api/backend` proxy, warm-up pill, error pages, FastAPI + slowapi + CORS. Added for the study: SQLite storage, Coin Metrics and CryptoPanic sample data, text cleaning and de-duplication, four sentiment engines with vote-based selection, daily aggregation, walk-forward return forecasting with sentiment ablation, Diebold–Mariano and HAC Granger tests, methodology and status pages, 27 tests. Removed: NSE screener, Ask AI, e-mail alerts, Supabase auth/storage, stock pages and workflows. Live CoinGecko/Binance/RSS/CryptoPanic/Reddit fetchers for the study were unit-tested against documented shapes; on 24 Oct 2026 the CoinGecko and Binance endpoints were confirmed reachable from this machine.
