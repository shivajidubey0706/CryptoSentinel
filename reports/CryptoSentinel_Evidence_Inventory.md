# CryptoSentinel — Evidence Inventory

Generated 2026-10-25 09:48:42 UTC from `reports/assets/evidence.json`, `chart_stats.json` and test outputs. Every number in the report is filled from these files by `reports/tools/build_report.py`; none is typed by hand. No secret values were read.

| Claim | Value | Source |
| --- | --- | --- |
| Stored daily candles | 48,761 | `SELECT COUNT(*) FROM ohlcv_daily` (read-only); `scripts/audit_candles.py` |
| Coins | 18 | `backend/app/coins.py`, `settings.coins` |
| History range | 2017-08-17 – 2026-10-23 | per-coin MIN/MAX(date) query |
| Duplicates / invalid OHLC / gaps | 0 / 0 / 0 | `scripts/audit_candles.py` |
| Extreme-wick candles (low < 50% close) | 17 | `make_charts.py` query on ohlcv_daily |
| Newest BTC candle equals Binance | yes | `audit_candles.py --live` (24–25 Oct 2026) |
| API endpoints | 48 | FastAPI route tables (collect_evidence.py) |
| Frontend page routes | 18 | `frontend/app/**/page.tsx` |
| Active models | 36 | `pm_models WHERE is_active=1` |
| Baseline selected | 30 of 36 | metrics_json selected_regressor |
| Best ML beat no-change on validation | 8 (max gain 0.1856%) | metrics_json validation RMSE |
| DM significantly better / worse | 0 / 8 | metrics_json dm_best_ml_vs_zero_test |
| 80% interval coverage (test) | 77.5% – 99.5% | metrics_json interval.test_coverage |
| Direction models beating base rate | 0 of 36 | metrics_json classification (base_rate selected 36/36) |
| BTC 1-day test backtest | strategy +0.0%, buy-and-hold -26.4% | recomputed from pm_oos; equals stored metrics (assert) |
| Model artefacts / metrics / inference | 36/36 load, recompute, reproduce | `scripts/verify_models.py` |
| Backend tests | 107 passed in 55.70s | `python -m pytest -q tests` |
| Frontend checks | typecheck, lint, build pass | `assets/frontend_checks.txt` |
| Browser suites | 26/26, 11/11 routes, 40/40 | `assets/browser_*.txt` |
| Provider connectivity | binance HTTP 200, coinbase HTTP 200, coingecko HTTP 200 | `scripts/diagnose_providers.py` |
| Scheduler | not_scheduled | `/api/v1/data-status`; job_runs triggers |
| User accounts at generation | 0 | `SELECT COUNT(*) FROM users` |

External references (44) were checked against publisher/repository records or official documentation pages (Binance market-data endpoints, Coinbase get-product-candles, CoinGecko /coins/markets) on 24–25 Oct 2026.
