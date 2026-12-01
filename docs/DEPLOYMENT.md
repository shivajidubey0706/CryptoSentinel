# Deployment guide

Status: **prepared, not deployed.** Everything below was built for a public deployment, but no production host, domain, SMTP account or managed database was available in this session, so none of it has been verified in production.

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
| ~1 GB RAM | pandas/scikit-learn training (~1 min/coin) and scrypt hashing (~128 MB per login) | Starter instances are enough; lower `SCRYPT_N` only if memory is very tight. |
| Outbound HTTPS to Binance, Coinbase, CoinGecko | Data | Binance returns HTTP 451 in some regions (notably US-hosted clouds). Coinbase is the automatic fallback for candles and prices; check `/status` after deploying. |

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
docker exec cs-api python scripts/pipeline.py backfill            # first run: ~1 min
docker exec cs-api python scripts/pipeline.py train-price-models  # ~20 min for 18 coins
docker exec cs-api python scripts/pipeline.py all                 # optional: sentiment study (~2 min)
```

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
| Sleeping / serverless host | Keep the scheduler off. Use `.github/workflows/daily-refresh.yml` (secrets `API_BASE_URL`, `JOB_TOKEN`) or the platform's cron to `POST /api/v1/jobs/market-refresh` daily, and `POST /api/v1/jobs/train-price-models` weekly. Prices still refresh on demand when pages are viewed. |
| Linux cron (local or VPS) | `20 0 * * * cd /srv/cryptosentinel/backend && .venv/bin/python scripts/pipeline.py daily-refresh >> logs/daily.log 2>&1` and `0 3 * * 0 … train-price-models` |
| Windows Task Scheduler (local) | `schtasks /Create /SC DAILY /ST 05:50 /TN "CryptoSentinel daily refresh" /TR "C:\Users\<you>\Desktop\CryptoSentinel\backend\.venv\Scripts\python.exe C:\Users\<you>\Desktop\CryptoSentinel\backend\scripts\pipeline.py daily-refresh"` (pick a local time after 00:15 UTC; 05:50 IST = 00:20 UTC). |

All jobs are idempotent and safe to retry; each run appears on the `/status` page with its outcome.

### Scheduler: what is actually running

`/status` shows the real mode:
- **Scheduled · in API**: `SCHEDULER_ENABLED=true`, and the thread runs inside the API.
- **Scheduled · worker**: a separate `pipeline.py scheduler` process holds the lease.
- **Not scheduled**: nothing runs automatically.

It also shows how many scheduled runs have really been recorded. On the development machine (25 Oct 2026) the mode was **Not scheduled**: 0 scheduled runs, and every run so far came from the CLI or the API. Prices still refresh when pages are viewed, but **new daily candles, predictions and retraining only happen when triggered**.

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
- [ ] `backfill` and `train-price-models` run once; `/api/v1/ready` returns 200
- [ ] `/status` shows Binance or Coinbase succeeding from the host's region
- [ ] `/status` shows the scheduler as **Scheduled** (or an external cron is configured), and at least one scheduled run has succeeded
- [ ] SMTP configured and a reset e-mail received (or reset feature consciously left unavailable)
- [ ] Sign-up, sign-in, watchlist add/remove, sign-out tested on the live site
- [ ] Database backup schedule in place
- [ ] Attribution visible (footer); licences reviewed if the use is commercial
- [ ] `.env` files and `backend/data/` are not in Git
