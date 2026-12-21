# Production readiness audit

State on 21 December 2026 (evening UTC) of the branch `release-candidate`. **PASS** means it was run and observed. **BLOCKED** means it was not run, with the reason. The live site still runs the older `main` (`0eef745`).

## Summary

| Area | Status | Evidence or reason |
| --- | --- | --- |
| Backend tests with PostgreSQL 18 | PASS | 216 passed, 0 skipped |
| Component tests, types, lint, build | PASS | 12 of 12; clean checkout built |
| Browser journeys | PASS | 12 of 12 against a local backend with PostgreSQL and real providers |
| Browser journeys on the Vercel preview of this branch | PASS | 21 Dec, preview of `51b763c` using the test backend: every one of the 12 passed. A full run gave 9; the other 3 failed on a dropped connection and slow loading from the test computer, and passed when run again unchanged. No test was changed to pass |
| Preview linked to the test backend only | PASS | Same `database_created_at` through the preview and on `cryptosentinel-test`; the preview's site address is its own; the live backend is a separate server |
| Shared proxy secret, Vercel and Render | PASS | The test backend counted sign-ins made through the preview under the visitor's address, which it does only with the matching secret; a wrong secret is ignored |
| Accounts survive a lost disk | PASS on local PostgreSQL | Server killed, disk erased, restarted: accounts, coins and preferences kept |
| The same on Neon | PASS | 21 Dec: 28 of 28 checks on the separate project `CryptoSentinel-test` (pooled connection, compute id confirmed by the owner). Schema created by migrations 1 and 2, sign-up, sign-in, sessions, CSRF, separation of users, watchlist, preferences, then server killed, disk erased and restarted: everything kept. Invented `example.com` accounts deleted afterwards. The production project was not touched |
| The same on Render | PASS | 21 Dec, test service `cryptosentinel-test` (Oregon, Free, branch `release-candidate`) on the test database: 24 of 24 checks, including a restart with a new local disk. The invented accounts were deleted afterwards |
| Copy of the data to the production database | PASS | Owner ran the read-only comparison: nothing missing, no permanent value differs |
| The one account that existed before the release | Kept | Copied on 19 Dec with the same password hash; ownership confirmed by its owner on 21 Dec. Kept unchanged; sessions were not copied, so it signs in again after the release. The copy is not run again |
| CI on GitHub: `backend`, `frontend`, `e2e`, `docker` | PASS | Latest run 50840106135 on `51b763c`, all four jobs succeeded; the Docker image becomes ready with 512 MB and 36 active models |
| Forecasts of 0% | Intended, tested | No model is significantly more accurate than no change (0 of 36 on validation and on test), so no change is used; all 36 models still compute their own forecasts. New tests check this and that a model which genuinely wins is used |
| Old CoinGecko figures | Labelled | Markets and coin pages say when market cap, supply and volume come from an old snapshot |
| Daily refresh of the live site | PASS | Scheduled workflow on `main` succeeded at every run from 19 Dec 05:28 to 21 Dec 16:05 UTC; GitHub starts it several hours late |
| Accounts on the live site | FAIL until release | The live code does not use PostgreSQL; its database was created again on 20 Dec at 18:26 UTC |
| Ask AI with a real provider | BLOCKED | No key |
| Password-reset e-mail | BLOCKED | No SMTP settings; the page says so |
| Portfolio (holdings, amounts, profit) | NOT IMPLEMENTED | Accounts store a watchlist and preferences |
| E-mail verification at sign-up | NOT IMPLEMENTED | |

## Live backend on Render

Settings read by the owner on the dashboard on 21 December 2026 (nothing was changed):

| Setting | Value |
| --- | --- |
| Service | CryptoSentinel, `https://cryptosentinel-v8n7.onrender.com` |
| Repository, branch | `shivajidubey0706/CryptoSentinel`, `main` |
| Region | Oregon (US West) |
| Root directory, Dockerfile | `backend/`, so the image is built from `backend/Dockerfile` (the only Dockerfile in the repository, unchanged by this release) |
| Auto-Deploy | On Commit |

What this means:

- Pushing another branch does not deploy: Render builds only commits on `main`. Earlier pushes of `fix-render-startup`, `research-live-data` and `postgres-database` left the live service on `main`.
- **Merging into `main` deploys at once.** `DATABASE_URL` is already set on the live service, so the first start of this release connects to the production Neon database. Take the database dump before merging, not after.
- Render runs in Oregon, the production Neon database in Singapore. Every database round trip crosses the Pacific (typically 150 to 200 ms). It works, but sign-in and saving coins are slower than with both in one region. Measure it on the test service before release; the region of either cannot be changed in place.

## Forecasts

Test year, selected model "no change" against the best machine-learning model (run `pm-20261219T165526Z-23e3f6`). Lower is better for all errors. MAPE is measured on the price.

| Coin, days | MAE no change / ML | RMSE no change / ML | MAPE no change / ML | Direction hit rate of ML | p |
| --- | --- | --- | --- | --- | --- |
| BTC, 1 | 1.67% / 1.68% | 2.54% / 2.55% | 1.69% / 1.69% | 47.1% | 0.26 |
| BTC, 7 | 4.77% / 4.91% | 6.83% / 6.95% | 4.98% / 5.15% | 42.2% | 0.10 |
| ETH, 1 | 2.13% / 2.14% | 3.21% / 3.23% | 2.14% / 2.15% | 49.6% | 0.19 |
| ETH, 7 | 5.86% / 6.11% | 8.35% / 8.57% | 6.11% / 6.41% | 42.2% | 0.05 |
| XRP, 1 | 2.20% / 2.22% | 3.39% / 3.40% | 2.20% / 2.23% | 44.9% | 0.83 |
| XRP, 7 | 6.25% / 6.57% | 9.44% / 9.46% | 6.32% / 6.70% | 44.7% | 0.91 |

No model beats "no change" significantly for any of the 36 coin and horizon pairs. The site therefore forecasts 0% and shows an 80% range. More complex models would face the same test and were not added. Method: [ML_METHODOLOGY.md](ML_METHODOLOGY.md).

## Security

| Check | Result |
| --- | --- |
| Passwords, sessions, CSRF, separation of users, lockout, rate limits | PASS, tested; see [ARCHITECTURE.md](ARCHITECTURE.md#accounts-and-watchlists) |
| SQL injection | PASS: values are always parameters; names placed in SQL come from constants in the code |
| Job endpoints | PASS: refused without the right token, and entirely when no token is configured |
| Error messages and logs | PASS: no connection string, password, token or server path |
| Dependencies | PASS: no known vulnerability reported by `npm audit` and `pip-audit` on 20 Dec |
| Interactive API description (`/docs` on the backend) | Public on purpose; it lists endpoints and grants no access |

## Temporary test resources

| Resource | Status | Remove |
| --- | --- | --- |
| Vercel automation bypass | Revoked by the owner on 21 Dec; local copies overwritten and deleted; never in Git | Done |
| Vercel Toolbar | Off for previews (it injected a script the security policy blocks); production unchanged | Keep off |
| Render service `cryptosentinel-test` | Running from `release-candidate`, test database only | After the release is verified; it shares the free monthly hours |
| Vercel variables for Preview, branch `release-candidate` (`BACKEND_URL`, `PROXY_SHARED_SECRET`, `NEXT_PUBLIC_SITE_URL`) | Point the preview at the test service | Together with the test service |
| Neon project `CryptoSentinel-test` | One account the owner keeps; no invented accounts left | Optional |

## Release checklist

Before merging (nothing here changes production):

- [ ] CI green on the final commit of `release-candidate`
- [ ] Pull request `release-candidate` into `main` opened and reviewed, not merged
- [ ] Dump of `CryptoSentinel-DB` taken and checked with `pg_restore --list` ([OPERATIONS.md](OPERATIONS.md#backup)); kept private
- [ ] Read-only check that the live `DATABASE_URL` is the pooled string of `CryptoSentinel-DB`
- [ ] Optional: free CoinGecko Demo key as `COINGECKO_API_KEY` on the live service

Merge (owner's approval; with Auto-Deploy on Commit this deploys Render and Vercel production):

- [ ] Merge the pull request
- [ ] Render deploy of the new commit finished; `/health` answers
- [ ] `/api/v1/data-status`: `storage.permanent.configured` and `ok` true, 36 active models, candles current
- [ ] Live site: sign-up with an invented `example.com` address, coin added, then *Restart service* in Render, signed in again, coin kept, account deleted
- [ ] The kept account can sign in again (sessions were not copied)
- [ ] `/status` job endpoints Protected; next *Daily market refresh* run green
- [ ] Remaining items of [DEPLOYMENT.md](DEPLOYMENT.md#7-deployment-checklist)

Rollback: Render *Rollback* to the previous deploy and Vercel *Instant Rollback*; the older code ignores the database, so it cannot damage it ([OPERATIONS.md](OPERATIONS.md#rollback)).

## Remaining risks

- **Distance to the database.** Render runs in Oregon, the production database in Singapore; every query crosses the Pacific. Sign-in and saving coins will be slower than on the test service; not measured for production yet.
- **Free plans.** The backend sleeps when idle; the first visit afterwards waits about a minute and pages show "the server has just started". Two free services share the monthly hours until the test service is removed.
- **CoinGecko and GDELT** refuse many requests from Render's shared addresses (HTTP 429). Prices, candles and forecasts come from Binance and Coinbase and are unaffected; market cap is shown with its age.
- **No e-mail.** Without SMTP, password-reset links cannot be sent; the page says so.
- **Old automation branch.** `automated/model-refresh` uses the old selection rules and must not be merged; pull request #4 (`postgres-database`) is superseded by this branch.

## Release order

1. Neon test, test service on Render, preview and browser tests (all done).
2. CI green on the branch (done), then a pull request to `main`.
3. Dump of the production database ([OPERATIONS.md](OPERATIONS.md#backup)).
4. Merge, only with the owner's approval. With Auto-Deploy on, the merge itself deploys.
5. Checklist in [DEPLOYMENT.md](DEPLOYMENT.md#7-deployment-checklist). Rollback: [OPERATIONS.md](OPERATIONS.md#rollback).

Do not merge `automated/model-refresh` from before this release: its models use the old selection rules.
