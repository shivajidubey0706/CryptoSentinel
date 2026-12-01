# Bug-fix report

Date: 25 Oct 2026 (UTC 24 Oct). Environment: Windows 11, Node 24.19, Next.js 16.4.3 (dev server on :3000, your process), Python 3.14.8, FastAPI backend on :8000 (your process, `--reload`).

## How the issues were collected

The development overlay itself can't be exported, so I drove headless Chrome (DevTools protocol) through every page of your running dev server and recorded every `console.error`, `console.warn`, uncaught exception and failed request. React's development warnings are what the overlay counts, so this is the same list. I also ran `tsc`, ESLint, the production build, the backend test suite and every backend endpoint.

## The overlay's "28 issues": one underlying bug

| | |
| --- | --- |
| **Symptom** | `Encountered two children with the same key` repeated many times. On the default 1Y view of `/research` the log held **42** copies for 7 labels: 13 Jan, 20 Jan, 27 Jan, 3 Feb, 10 Feb, 17 Feb and 24 Feb. The count changes with the selected range and how often React re-renders in dev (strict mode renders twice, and SWR revalidation renders again). 7 labels × 2 charts × 2 renders = 28, the number you saw. |
| **Root cause** | `components/dashboard/SentimentSection.tsx` groups days into weekly buckets (more than 120 days → weekly) and labels each bucket with `fmtDate(key, false)`, which omits the year. A range covering January–February of two different years produces two buckets called "13 Jan". `components/charts/SvgCharts.tsx` (`StackedBars`, line 83) used that display label as the React key: `<g key={r.label}>`. There are two stacked-bar charts on the page (share and count), so every duplicate label warned twice per render. |
| **Second effect of the same cause** | The tooltip showed "13 Jan" with no year, so the two weeks couldn't be told apart even visually. |
| **Fix** | `StackRow` now has a required `key`, set to the bucket's ISO start date (`2025-01-13`), which is unique by construction. `<g key={r.key}>` uses it. Axis labels include the year when the range spans more than one calendar year, and the tooltip always shows the full date ("Week of 13 Jan 2025"). Nothing is suppressed. |
| **Files** | `frontend/components/charts/SvgCharts.tsx`, `frontend/components/dashboard/SentimentSection.tsx` |
| **Verified** | After the fix, `/research` logged **0** console errors on the default view and after clicking each preset: 3M, 6M, 1Y, 2Y and All. "All" draws 308 weekly bars per chart over six years, the worst case for repeated labels. |

## Other issues found and fixed

| # | Issue | Root cause | Fix | Files | Verified |
| --- | --- | --- | --- | --- | --- |
| 2 | Next.js warning on `/watchlist` and `/account`: "Detected `scroll-behavior: smooth` on the `<html>` element…" | `globals.css` sets `html { scroll-behavior: smooth }`. Next 16 needs `data-scroll-behavior="smooth"` on `<html>` so it can turn smooth scrolling off during route changes. Without it, navigation scrolls animate. | Added `data-scroll-behavior="smooth"` to `<html>` | `frontend/app/layout.tsx` | 0 warnings on both pages |
| 3 | Potential duplicate keys in `HBars` | `key={item.label}`. Feature labels come from a display mapping (`featureLabel`), so two features could map to the same text. | Optional stable `id` (the raw feature name / source type), falling back to an index-qualified label | `SvgCharts.tsx`, `PredictionSection.tsx`, `SentimentSection.tsx` | typecheck, no warnings |
| 4 | Backend `Pandas4Warning` in the test run: "Sorting by default when concatenating all DatetimeIndex is deprecated" | `pd.concat([...], axis=1)` in `risk_summary` relied on the implicit sort that pandas 4 will drop. The following `.tail(lookback)` needs sorted dates, so a silent behaviour change would have computed beta/correlation on the wrong window. | `sort=True` made explicit | `backend/app/services/indicators.py:109` | warning gone; tests pass |

## Checked with no problem found

- **Every `.map()` render in the frontend** (64 keyed lists): the keys are unique identifiers (symbols, ids, hrefs, ISO dates, `version-feature_date`, composite `symbol-provider`) or indexes over static arrays.
- **TypeScript and ESLint:** `npm run typecheck` and `npm run lint` were clean before and after.
- **Production build:** passes, 22 routes.
- **Backend:** every public endpoint returned 200. The only non-2xx responses were the expected ones: `/api/v1/models/performance` without its required query gives 422, and an unknown coin gives 404. 71 tests passed before the changes and 83 after.
- **Hydration:** no hydration warnings on any page. The theme script on `<html>` is already covered by `suppressHydrationWarning`.
- **Remaining test-run warnings** come from third-party packages, not this code: slowapi uses the deprecated `asyncio.iscoroutinefunction`, vaderSentiment uses `codecs.open`, and Starlette's TestClient warns about httpx. They can't be fixed here without patching those libraries.

## New problems found while building the new features (fixed before release)

| Problem | Fix |
| --- | --- |
| Sign-in modal put initial focus on the close button: `querySelector('input, button')` returns the first match in document order, and the close button comes first. | Focus the first input, falling back to the first button (`components/auth/AuthModal.tsx`) |
| The Ask AI context builder ran pandas and SQLite work (about 1.5 s) inside an `async` endpoint, which would block the server's event loop. | Moved to `run_in_threadpool` (`backend/app/routers/assistant.py`) |
| Streamed answers could be compressed or buffered by the proxy. | The proxy sends `Cache-Control: no-store, no-transform`; chunks verified to arrive about 0.4 s apart through it |
| Disabled suggestion chips looked clickable. | Disabled style added |

## Final verification (all run and observed)

| Check | Result |
| --- | --- |
| Dev server console: `/`, `/research` (all 5 presets), `/markets`, `/coins/BTC`, `/coins/ETH`, `/predictions`, `/models`, `/status`, `/watchlist`, `/account`, `/login`, `/signup`, `/help`, `/risk`, `/methodology` | 0 errors, 0 warnings |
| Production build (`next build`) and `next start`: 11 pages + an unknown route at 390 px and 1440 px | 0 console errors; no horizontal overflow; `/nope` returns 404 as intended |
| Backend `pytest` | 83 passed |
| Browser end-to-end (40 checks) | 40/40; details in IMPLEMENTATION_REPORT.md §A |

---

# Round 4 (25 Oct 2026): providers, job security, data and model verification

| # | Issue | Root cause | Fix | Files | Verified |
| --- | --- | --- | --- | --- | --- |
| R4-1 | Status page showed `ConnectError` for all three providers | **Environment, not code:** the laptop resumed from sleep at 21:30:09 UTC; DNS still wasn't answering at 21:30:53 (Windows event 1014); the errors are from 21:31:29–45. | No code change for the outage itself; see [PROVIDER_CONNECTIVITY_REPORT.md](PROVIDER_CONNECTIVITY_REPORT.md). | – | DNS, TCP, TLS and HTTPS 200 for all providers, before and after the fixes |
| R4-2 | Coinbase stayed "failed" for hours | It's a fallback, so nothing contacted it after the outage; status showed the last raw result. | Reachability probes stored separately (migration 3, additive); health labels Healthy / Degraded / Unavailable / Not checked, each with a reason | `app/db.py`, `app/services/jobs.py`, `app/services/market_store.py` | Live: Coinbase "Healthy · reachable now; its last data fetch, 2 h ago, had failed" |
| R4-3 | HTTP client weaknesses | New client per request; a single 15 s timeout; fixed back-off; no per-host limit; vague errors | Pooled shared client, 5 s connect timeout, full-jitter back-off, 3 requests per host, safe error categories | `app/services/http.py` | 4 new tests |
| R4-4 | **Job endpoints open to anyone when `JOB_TOKEN` was unset** (fail open) | `require_job_token` only checked when a token existed | **Fail closed:** no or weak token (<32 chars) gives 503 with every job refused; missing header 401; wrong token 403; constant-time comparison; checked as a dependency before any work; never accepted in the URL. A strong local token was generated into `backend/.env` (git-ignored, never printed). | `app/deps.py`, `main.py`, `.env.example` | Live: 401 / 403 / 200 and a 409 duplicate; tests for all four endpoints |
| R4-5 | The same job could start twice | `lock.locked()` checked in the request, but the lock was only acquired later inside the background task (race) | Acquired atomically in the request, released when the job ends | `app/routers/system.py` | Live 200 then 409; test |
| R4-6 | Status page "Run daily refresh now" / "Retrain models" buttons | Would need the job token in the browser (they only worked because jobs were unprotected) | Removed; the page explains how operators start jobs | `components/market/DataStatusView.tsx` | – |
| R4-7 | Prediction job reported "36 inserted" when nothing new was written | Counted computed forecasts, not inserted rows (`INSERT OR IGNORE`) | Counts only rows actually written | `app/services/price_models.py` | Test: re-run counts 1 new row, not 2 |
| R4-8 | The scheduler looked active on the status page | Times were shown as if scheduled, but `SCHEDULER_ENABLED` is off and no OS task exists: **0 scheduled runs ever recorded** | Status shows *Not scheduled* with the consequence, and how many scheduled runs exist | `app/routers/system.py`, status page | Live |
| R4-9 | Tests silently used the developer's `backend/.env` | Settings load `.env` at import | Autouse fixture isolates tests from local secrets | `tests/conftest.py` | 107 passed |
| R4-10 | A large grey diagonal beam on the sign-in, sign-up, reset and account pages: the primary-button hover "sheen" escaped `<Button>` | The `btn-primary` class was used without `.btn` (no `position: relative` / `overflow: hidden`) | Containment moved into `.btn-primary` | `app/globals.css` | Screenshot plus computed-style check on 4 pages |
| R4-11 | New CSS not appearing in your dev server | Turbopack missed one write of `globals.css` (a `touch` didn't help, a content change did) | No code issue: the production build contained the rules. Noted in case it recurs (save the file again or restart `npm run dev`). | – | CSS bundle grew 93.7 KB → 99.4 KB with the rules present |

**Data audits (read-only, no fixes needed):**
- **Candles:** 48,761 rows; 0 duplicate keys; 0 invalid OHLC, non-finite, non-positive or negative-volume values; 0 rows for an open day; 0 gaps across all 18 coins; merged series ordered and unique; coverage summary matches the raw rows; newest BTC candle identical to Binance's. Run `scripts/audit_candles.py --live`.
- **Models:** 36 of 36 artefacts load; periods are chronological; test RMSE recomputed from the stored walk-forward predictions equals the stored metric for every model; inference reproduces all 36 stored forecasts; 38 predictions all have valid versions, targets and reference prices and were created after their feature day closed. Run `scripts/verify_models.py`.
