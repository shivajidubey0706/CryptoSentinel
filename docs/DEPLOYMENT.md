# Deployment guide

## 0. What is deployed today (observed 17 Dec 2026)

| Part | Finding |
| --- | --- |
| Frontend | Vercel, `https://crypto-sentinel-six.vercel.app`. All pages return 200 and the proxy reaches the backend. |
| Backend | Render (`x-render-origin-server: uvicorn`), same API as `main` before this branch. |
| Storage | **Not persistent.** When woken, the backend had 0 candles, 0 models and job history starting at run 1. Every sleep or deploy wipes the database, **including user accounts and watchlists**. |
| Predictions | "No trained model yet" for every coin, because of the empty database. |
| CoinGecko | HTTP 429 (shared Render IP, no API key), so market cap, supply and market-wide volume were missing. |
| Daily workflow | 15 scheduled runs, **15 failures**, all at "Wake the API" with curl exit code 3 (malformed URL): the secret `API_BASE_URL` is empty or missing. |
| Sitemap | Pointed to `http://localhost:3000` (`NEXT_PUBLIC_SITE_URL` not set). |

The production fixes (`cryptosentinel-production-fixes`) were merged and are live since 18 Dec 2026. The research-page update is on `research-live-data` and has **not** been deployed; the live research page keeps showing the old dataset until you merge it and complete the steps below.

### What you need to do

1. **Merge** the pull request. Vercel and Render redeploy from `main` if auto-deploy is on; otherwise use *Redeploy* (Vercel) and *Manual Deploy → Deploy latest commit* (Render).
2. **GitHub** → Settings → Secrets and variables → Actions: add `API_BASE_URL` (the Render address, `https://….onrender.com`, not the Vercel one) and `JOB_TOKEN` (the same value as on Render).
3. GitHub → Actions → *Daily market refresh* → **Run workflow**. It must end green; it now fails unless the backend confirms current data.
4. **Render** → Environment: add `COINGECKO_API_KEY` (free Demo key from coingecko.com). Check `JOB_TOKEN`, `PROXY_SHARED_SECRET`, `COOKIE_SECURE=true` and `PUBLIC_SITE_URL`. If `DATA_MODE` is set to `sample`, change it to `live` or delete it, and delete `NEWS_SOURCES` if it is only `rss`. News needs no key. Optional: `CRYPTOPANIC_API_KEY` (from cryptopanic.com/developers/api) together with `NEWS_SOURCES=rss,gdelt,cryptopanic_api`.
5. **Vercel** → Environment variables: `BACKEND_URL`, `PROXY_SHARED_SECRET` (same as Render) and `NEXT_PUBLIC_SITE_URL=https://crypto-sentinel-six.vercel.app`. Redeploy after changing them.
6. **Decide on storage** (section 2a). Until then, treat accounts on the live site as temporary.

Verify: `/status` shows *Daily candles: Up to date* and *36 of 36 forecasts use the newest completed candle*, and `/research` shows LIVE next to daily closes, news headlines and forecasts.

## 1. Architecture in production

```
Browser ──HTTPS──► Next.js frontend (Vercel or any Node host)
                      └─ /api/backend/* server-side proxy ──HTTPS──► FastAPI backend (container with a persistent disk)
                                                                         ├─ SQLite: candles, snapshots, users, sessions, models
                                                                         ├─ data/models/price/<version>/*.joblib
                                                                         └─ scheduler (in-process) or external cron → /jobs/market-refresh
```

The browser only ever talks to the frontend's own origin, so the session cookie is first-party and the backend URL and secrets stay server-side.

## 2. Requirements and constraints

| Need | Why | Options |
| --- | --- | --- |
| **Persistent disk** for `backend/data/` | SQLite database (users, watchlists, candles) and model files | Render/Railway/Fly.io paid instance with a volume, a VPS, or Docker with a named volume. Free tiers without disks lose all accounts on restart. |
| **One backend process** | SQLite allows one writer; the scheduler lease assumes one active scheduler | Run a single Uvicorn worker (the Dockerfile does). For multiple instances, move to PostgreSQL first (not implemented). |
| ~1 GB RAM for training | pandas/scikit-learn training (~1 min/coin) and scrypt hashing (~128 MB per login) | Starter instances are enough; lower `SCRYPT_N` only if memory is very tight. |
| Outbound HTTPS to Binance, Coinbase, CoinGecko | Data | Binance returns HTTP 451 in some regions (notably US-hosted clouds). Coinbase is the automatic fallback for candles and prices; check `/status` after deploying. |

### 2a. Storage: what survives on which host

| Data | Free host without a disk | Host with a disk at `/app/data` |
| --- | --- | --- |
| Candles | Restored from `backend/seed/`, newest days fetched again at start | Kept |
| Price models and their evaluation | Restored from `backend/seed/` | Kept; newer bundles are adopted |
| Prediction history | Only what is in the bundle; later forecasts are lost | Kept, append-only |
| Sentiment study | Restored from `backend/seed/` | Kept |
| **Accounts, sessions, watchlists** | **Lost at every restart or sleep** | Kept |

**SQLite itself is suitable** for this app: one process, small writes, WAL mode, a 30 s busy timeout. The problem is only a host that deletes the file. Two ways to fix it:

- **Free option: PostgreSQL on Neon.** Set `DATABASE_URL` in Render; accounts, watchlists and collected data then survive restarts. Steps, limits and rollback: [DATABASE_MIGRATION.md](DATABASE_MIGRATION.md).
- **Paid option: a disk.** Move the Render service to a paid instance and attach a 1 GB disk at `/app/data` (this is what `render.yaml` describes), then set `SCHEDULER_ENABLED=true`. No code change.
- **Managed PostgreSQL**, if the backend must stay on a free instance. Only `users`, `sessions`, `password_resets`, `watchlist` and `user_preferences` need it, because everything else can be rebuilt. Plan: add a `DATABASE_URL` setting and a small repository layer for those five tables (`services/auth.py`, `routers/account.py`), create them in PostgreSQL, copy existing rows, and switch reads over once the row counts match. Not implemented; nothing was migrated.

The status page shows when the database file was created. If that date keeps moving, the disk is not being kept.

### 2b. The seed bundle (`backend/seed/`)

Real data exported from a trained installation: Binance candles, the active models with their out-of-sample evaluation, stored forecasts and the historical sentiment study. It never contains accounts, sessions, watchlists or job history (allow-list in `app/services/seed.py`, checked by a test).

- At start-up the API restores it into an empty database, checks every file's SHA-256, and never overwrites existing rows or newer models.
- The model files are scikit-learn pickles, so `requirements.txt` pins the exact versions. With a different scikit-learn minor version the bundle is refused and the reason is logged.
- Refresh it with `python scripts/pipeline.py export-seed`, or merge the pull request from the *Weekly model retraining* workflow.

### Backup and recovery

```bash
# consistent copy while the API is running
python -c "import sqlite3; s=sqlite3.connect('data/cryptosentinel.db'); d=sqlite3.connect('backup.db'); s.backup(d)"
```

Also copy `data/models/`. To recover, stop the API, put both back under `backend/data/`, delete any old `-wal`/`-shm` files and start it again. `python scripts/verify_models.py` and `python scripts/audit_candles.py` check the result.

Free-tier and quota notes:
- **CoinGecko** public/Demo: rate-limited; Demo lists 10K calls/month and requires attribution (shown in the footer). The default 5-minute snapshot interval uses ~8,640 calls/month. A paid plan is needed for faster refreshes or >365 days of CoinGecko history (not used).
- **Binance** public data: 6,000 request weight/min per IP; normal use is far below that.
- **GitHub Actions** cron (optional daily trigger): free for public repos; scheduled runs can be delayed.
- **Vercel Hobby** is for non-commercial use; the Coin Metrics sample data used by the research study is also non-commercial (CC BY-NC 4.0).

## 3. Backend

```bash
cd backend
docker build -t cryptosentinel-api .
docker run -d --name cs-api -p 8000:8000 -v cs-data:/app/data --env-file .env cryptosentinel-api
```

The first start restores `backend/seed/` and then fetches the newest candles in the background, so no manual backfill or training is needed. To retrain on the server: `docker exec cs-api python scripts/pipeline.py train-price-models` (about 20 minutes).

`render.yaml` in the repository root is an example blueprint (Docker, 1 GB disk at `/app/data`, generated `JOB_TOKEN`, scheduler on).

Required production environment (`backend/.env.example` documents everything):

| Variable | Value |
| --- | --- |
| `JOB_TOKEN` | At least 32 random characters (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), stored as a platform secret. **Fails closed:** without it every `/api/v1/jobs/*` request returns 503; with it, a missing header gives 401 and a wrong one 403 (constant-time check). Header only (`X-Job-Token`), never a URL. Never set it in the frontend. |
| `COOKIE_SECURE` | `true` (HTTPS only) |
| `CORS_ORIGINS` | Your frontend origin(s) |
| `PUBLIC_SITE_URL` | Frontend URL (password-reset links) |
| `PROXY_SHARED_SECRET` | Random string, same as the frontend's |
| `SCHEDULER_ENABLED` | `true` on an always-on host; otherwise `false` + cron (section 5) |
| `AUTO_CATCH_UP` | `true` (default): restore the seed bundle and run an overdue refresh at start-up or on a page view |
| `DATABASE_URL` | Secret. PostgreSQL connection string (Neon, pooled). Set it only in Render, never in Git, GitHub or Vercel |
| `DATA_MODE` | `live` (default) or `sample` (no fetching for the sentiment study) |
| `NEWS_SOURCES` | `rss,gdelt` (default, no keys). Add `cryptopanic_api` or `reddit` with their keys |
| `COINGECKO_API_KEY` | Free Demo key. Needed in practice on shared hosts, where anonymous calls get HTTP 429 |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Needed for password-reset e-mails. Without them the reset form accepts requests but cannot send mail. |
| `DEV_LOG_RESET_LINKS` | Must stay `false` |
| `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` (+ `AI_PROVIDER`, `AI_MODEL`, `AI_EFFORT`, `AI_MAX_TOKENS`, `OPENAI_BASE_URL`) | Optional. Enables Ask AI. Keep these as server secrets only; never set them as `NEXT_PUBLIC_*`. Without them the chat panel shows that AI is not configured. Set a spending limit at the provider; the backend rate-limits to 150 questions/day per IP. |

Health checks: liveness `GET /health`; readiness `GET /api/v1/ready` (503 until candles exist).

Database migrations are applied automatically at start-up (`schema_version` table, additive migrations only). Back up the volume (`cryptosentinel.db`, `-wal`, `-shm`, and `data/models/`) before upgrades; SQLite's `.backup` command or a stopped-container copy both work.

## 4. Frontend

Vercel: import the repository with root directory `frontend`, then set

| Variable | Value |
| --- | --- |
| `BACKEND_URL` | `https://<your-backend>` (server-side only) |
| `PROXY_SHARED_SECRET` | Same value as the backend |
| `NEXT_PUBLIC_SITE_URL` | `https://<your-site>` |

Any Node host: `npm ci && npm run build && npm start` (port 3000). Security headers (HSTS, `X-Frame-Options: DENY`, nosniff, referrer and permissions policies) are set in `next.config.ts`.

## 5. Scheduling

| Where | How |
| --- | --- |
| Always-on server / container | `SCHEDULER_ENABLED=true`: tickers every 60 s, CoinGecko snapshot every 5 min, daily refresh after 00:15 UTC, retraining on Sundays. A lease row prevents two processes running jobs at once. Alternatively run `python scripts/pipeline.py scheduler` as a separate worker. |
| Sleeping host (Render free) | Keep the scheduler off. `.github/workflows/daily-refresh.yml` wakes the backend, starts the refresh and waits until `/api/v1/data-status` confirms that every coin has its newest candle and forecast, then until `/api/v1/research/status` confirms news collected in this run and current research forecasts. `.github/workflows/weekly-train.yml` retrains the price models and the sentiment study on a GitHub runner and proposes the new bundle as a pull request, because a small instance cannot train. |
| Linux cron (local or VPS) | `20 0 * * * cd /srv/cryptosentinel/backend && .venv/bin/python scripts/pipeline.py daily-refresh >> logs/daily.log 2>&1` and `0 3 * * 0 … train-price-models` |
| Windows Task Scheduler (local) | `schtasks /Create /SC DAILY /ST 05:50 /TN "CryptoSentinel daily refresh" /TR "C:\Users\<you>\Desktop\CryptoSentinel\backend\.venv\Scripts\python.exe C:\Users\<you>\Desktop\CryptoSentinel\backend\scripts\pipeline.py daily-refresh"` (pick a local time after 00:15 UTC; 05:50 IST = 00:20 UTC). |

All jobs are idempotent and safe to retry; each run appears on the `/status` page with its outcome. A refresh that does not complete is recorded as `partial` or `error` and retried after 30 minutes by the scheduler, or after 15 minutes on a page view.

About the GitHub schedule: scheduled workflows run only from the default branch, and GitHub starts them late (this repository's runs started between 1 and 21 hours after the planned 00:20 UTC). The workflow therefore has three attempts a day, and GitHub disables schedules after 60 days without repository activity. If you need a punctual refresh, use an always-on host or an external cron service.

### Scheduler: what is actually running

`/status` shows the real mode:
- **Scheduled · in API**: `SCHEDULER_ENABLED=true`, and the thread runs inside the API.
- **Scheduled · worker**: a separate `pipeline.py scheduler` process holds the lease.
- **Not scheduled**: nothing runs automatically.

It also shows how many scheduled runs have really been recorded. With **Not scheduled**, an overdue refresh still starts on the next page view or cron call (`AUTO_CATCH_UP`), but retraining only happens when triggered.

To schedule locally, choose one:
- add `SCHEDULER_ENABLED=true` to `backend/.env` and restart the backend: daily refresh after 00:15 UTC, retraining on Sundays (about 20 min of CPU; set `WEEKLY_TRAIN_WEEKDAY=-1` to skip it);
- run `python scripts/pipeline.py scheduler` in its own terminal;
- create the Windows Task Scheduler entry from the table above.

All jobs are idempotent and guarded against running twice at once in the same process (a second HTTP request gets 409).

### Diagnostics

```bash
python scripts/diagnose_providers.py    # DNS / TCP / TLS / HTTPS per provider, with timings and proxy env
python scripts/audit_candles.py --live  # read-only candle integrity + newest candle vs Binance
python scripts/verify_models.py         # artefacts load, metrics recompute, inference reproduces, predictions valid
```

## 6. Monitoring

- Uptime check on `/api/v1/ready` and the frontend `/`.
- Alert if `/api/v1/data-status` shows `candles.up_to_date: false` after 01:00 UTC, any provider whose `health` is `unavailable` (or `not_checked` for hours), `scheduler.mode` = `not_scheduled` in production, `job_endpoints.state` ≠ `protected`, or a `daily_refresh` job whose latest status is not `ok`.
- Backend logs go to stdout (provider failures are logged at WARNING, unexpected errors with stack traces at ERROR — never to clients).
- Keep an eye on the 401/429 rate on auth endpoints.
- Ask AI: watch for `AI provider ... returned HTTP` warnings in the logs (key, quota or provider problems) and for 429s on `/assistant/chat`.

## 7. Deployment checklist

- [ ] Persistent volume mounted at `backend/data`
- [ ] `JOB_TOKEN` (≥ 32 chars) and `PROXY_SHARED_SECRET` set as platform secrets; `/status` shows job endpoints **Protected**; `COOKIE_SECURE=true`
- [ ] `CORS_ORIGINS` and `PUBLIC_SITE_URL` set to the real HTTPS origin
- [ ] Single backend worker
- [ ] `/api/v1/ready` returns 200 with 36 active price models (restored from the bundle)
- [ ] The *Daily market refresh* workflow has finished green at least once
- [ ] `/status` shows Binance or Coinbase succeeding from the host's region
- [ ] `/status` shows the scheduler as **Scheduled** (or an external cron is configured), and at least one scheduled run has succeeded
- [ ] SMTP configured and a reset e-mail received (or reset feature consciously left unavailable)
- [ ] Sign-up, sign-in, watchlist add/remove, sign-out tested on the live site
- [ ] Database backup schedule in place
- [ ] Attribution visible (footer); licences reviewed if the use is commercial
- [ ] `.env` files and `backend/data/` are not in Git
