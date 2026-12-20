# Testing guide

| Layer | Command | Notes |
| --- | --- | --- |
| Backend | `cd backend`, `python -m pytest -q -rs` | Providers are mocked. PostgreSQL tests are skipped unless `TEST_DATABASE_URL` is set; a skipped test is not a passed one |
| Types, lint, build | `cd frontend`, `npm run typecheck`, `npm run lint`, `npm run build` | |
| Components | `npm test` | Vitest: forecast card, Ask AI panel, API client |
| Browser journeys | `npm run test:e2e` | Playwright with a real backend and the real providers |
| Dependencies | `npm audit`; `pip-audit -r requirements.txt` in `backend` | |

## Browser journeys

Start a backend and a production build of the site, then run the tests. Locally they use the installed Chrome.

```bash
# backend, with a local database or a throw-away PostgreSQL database
python -m uvicorn main:app --port 8000
# frontend
npm run build && npm start
npm run test:e2e              # other address: E2E_BASE_URL=http://127.0.0.1:3135
```

They create and delete accounts, so **never run them against the live site**. One run uses 3 of the 5 sign-ups allowed per hour and address. For a second run within the hour, restart the test backend.

| Journey | Test |
| --- | --- |
| Open the app; every page at three widths; every internal link | `market.spec.ts` |
| Real market data, coin details | `market.spec.ts` |
| Prediction with range, dates, baseline and evaluation | `market.spec.ts` |
| Research headlines | `market.spec.ts` |
| Ask AI | `account.spec.ts`. Without a key it checks the honest message only; a real answer then counts as **not tested** |
| Create account, sign in and out, watchlist, persistence, deletion | `account.spec.ts` |
| Separation of two users, protected endpoints | `account.spec.ts` |
| Failing backend, stale data | `market.spec.ts` |

CI runs all of this for every pull request, the journeys against PostgreSQL 18. It also builds the Docker image and starts it with 512 MB of memory, as on Render Free.

## Read-only checks of stored data

```bash
python scripts/diagnose_providers.py    # can each provider be reached
python scripts/audit_candles.py --live  # candle integrity, newest candle against Binance
python scripts/verify_models.py         # model files load and reproduce their stored results
```
