# Price models: methodology and evaluation

Code: `backend/app/services/price_models.py` (features, training, evaluation, persistence, inference) and `backend/app/services/indicators.py`. Tests: `backend/tests/test_price_models.py`.

The separate sentiment study (does news sentiment predict 1–3 day BTC/ETH returns?) is documented in the README section *Sentiment research study* and on the `/methodology` page.

## 1. Target

For coin *c*, horizon *h* ∈ {1, 7} days and UTC day *t*:

```
R(t, h) = close(t + h) / close(t) − 1
```

The prediction is made at the close of day *t* (00:00 UTC on *t*+1) from candles up to and including *t*. Direction = 1 if R > 0. Rows whose forward window is incomplete or touches a missing day have no target and are excluded.

## 2. Features (23 per coin, + 4 BTC context for other coins)

All are computed on the complete calendar index, so a shift of *k* rows is exactly *k* days and gaps propagate as missing values.

| Group | Features |
| --- | --- |
| Returns / momentum | log return today, 3 lags, 7/30/90-day summed log returns |
| Volatility | 7- and 30-day std of log returns, their ratio, 14-day Parkinson (high-low) volatility |
| Candle shape | log(high/low), close position within the day's range |
| Trend | close vs EMA 12, EMA 26, SMA 50, SMA 200; distance from the 365-day high |
| Momentum indicators | RSI(14)/100, MACD histogram / close |
| Activity | log quote volume vs prior 30-day mean, log trade count vs prior 30-day mean, taker-buy share |
| BTC context | BTC log return, 7-day momentum, 30-day volatility, SMA-200 gap (same day *t*) |

**Leakage guard:** `test_features_never_use_future_candles` multiplies every price after day *t* by 5 and volume by 0.01, and asserts every feature at or before *t* is unchanged. `test_indicators_are_causal_and_bounded` does the same for the chart indicators.

## 3. Candidates

| Kind | Models |
| --- | --- |
| Return (regression) | `zero` (no change), `hist_mean` (training mean), `ridge` (RidgeCV, α ∈ logspace(−1, 4, 30), median imputation + missing flags + standard scaling), `hgb` (HistGradientBoostingRegressor: 150 iterations, lr 0.03, depth 3, min leaf 40, L2 1.0) |
| Direction (classification) | `base_rate` (training up-share), `logit` (L2, C = 0.05, same preprocessing), `hgb_clf` (same settings as `hgb`) |

Deep learning was not added: with ~1,300–3,400 daily rows per coin and no linear or boosted model beating a no-change forecast, an LSTM is not justified. Adding one would need the same evaluation and would only be reported if it won.

## 4. Validation design (no shuffling)

1. Usable rows are ordered by date. The **last 365 labelled days** (`PM_TEST_DAYS`) form the **test** period.
2. Out-of-sample predictions start `PM_MIN_TRAIN_DAYS` (365) after the first usable row. Expanding walk-forward with a refit every 30 days. A block starting at day *s* trains only on rows with *t* ≤ *s* − *h*: their targets were fully observed at *s*. This **embargo** stops overlapping 7-day labels leaking (tested by `test_walk_forward_embargo_and_segments`).
3. Imputation and scaling are fitted inside each pipeline, on that refit's training rows only.
4. **Selection** uses validation predictions only (out-of-sample days before the test period): lowest RMSE for the return model, lowest Brier score for the direction model, baselines included. `test_selection_ignores_test_period` makes the model perfect on test only and checks the selection and interval do not change.
5. The **test period** is predicted by the same walk-forward but never influences any choice. It is the final, untouched estimate.
6. **80% interval**: 10th–90th percentile of the selected model's validation residuals; coverage is then measured on test.
7. **Diebold–Mariano** test (squared errors, Newey–West variance with *h*−1 lags, Harvey–Leybourne–Newbold correction) of the best non-baseline model against no-change on the test period.
8. **Regimes**: test RMSE split by high/low volatility (30-day volatility above/below the median of all *earlier* days; no look-ahead).
9. **Research backtest** (1-day horizon only, non-overlapping): hold the coin for the next day when the best ML model predicts a return above the round-trip cost, else hold cash. 10 bps fee + 5 bps slippage per side on every position change; long-only, no leverage; compared with buy-and-hold (one entry cost) on validation and test separately.

After evaluation, the selected return and direction models (and the best ML regressor, used only for the research signal) are refitted on all labelled rows and saved to `backend/data/models/price/<version>/<SYMBOL>_h<h>.joblib` with metadata (data source and range, features, parameters, validation and test ranges, live interval). `pm_models` records each version; exactly one is active per coin and horizon. Inference loads the artefact, computes features for the latest completed day and stores the prediction in `pm_predictions` (append-only, unique per version/coin/horizon/day). Realised returns are filled once the target day's candle arrives.

Models are retrained only by `python scripts/pipeline.py train-price-models`, the `POST /api/v1/jobs/train-price-models` job, or the weekly scheduler. Page loads never train.

## 5. Results of the reference run

Run `pm-20261024T142244Z-67df59`, trained 24 Oct 2026 on Binance daily candles up to 2026-10-23. For BTC: validation 2018-09-11 → 2025-10-22, test 2025-10-23 → 2026-10-22 (other coins: validation starts one year after their first usable day; same test year for the 1-day models, test ends 2026-10-16 for 7-day models).

Ratios are RMSE divided by the no-change forecast's RMSE on the same days: below 1 = better than no change. "DM p" tests the best ML model against no change on test; "(ML worse)" means its statistic was positive.

| Coin | h | Selected | Best ML RMSE / no-change (val.) | Selected RMSE / no-change (test) | Direction acc. (test) | Up days (test) | 80% coverage (test) | DM p, best ML vs no-change (test) |
|---|---|---|---|---|---|---|---|---|
| BTC | 1d | ridge | 0.9991 (ridge) | 1.0002 | 48.2% | 48.2% | 89.6% | 0.934 (ML worse) |
| BTC | 7d | hist_mean | 1.0822 (hgb) | 1.0310 | 47.1% | 47.1% | 91.0% | 0.396 (ML worse) |
| ETH | 1d | ridge | 0.9992 (ridge) | 1.0041 | 50.7% | 50.7% | 87.7% | 0.209 (ML worse) |
| ETH | 7d | hist_mean | 1.0835 (hgb) | 1.0248 | 47.4% | 47.4% | 89.3% | 0.003 (ML worse) |
| BNB | 1d | ridge | 0.9981 (ridge) | 1.0086 | 51.2% | 51.2% | 94.5% | 0.044 (ML worse) |
| BNB | 7d | hist_mean | 1.0317 (hgb) | 1.1119 | 48.2% | 48.2% | 92.9% | 0.230 (ML worse) |
| XRP | 1d | hist_mean | 1.0000 (ridge) | 1.0031 | 50.7% | 42.5% | 89.3% | 0.935 (ML worse) |
| XRP | 7d | hist_mean | 1.0592 (hgb) | 1.0210 | 62.2% | 37.8% | 90.7% | 0.200 (ML worse) |
| SOL | 1d | zero | 1.0051 (ridge) | 1.0000 | 50.4% | 47.7% | 92.1% | 0.270 (ML worse) |
| SOL | 7d | zero | 1.1940 (hgb) | 1.0000 | 46.0% | 43.8% | 91.2% | 0.001 (ML worse) |
| TRX | 1d | hist_mean | 1.0093 (ridge) | 1.0091 | 51.8% | 51.8% | 98.9% | 0.100 (ML worse) |
| TRX | 7d | hist_mean | 1.0803 (hgb) | 1.0555 | 57.0% | 57.0% | 99.5% | 0.220 (ML worse) |
| DOGE | 1d | ridge | 0.9994 (ridge) | 1.0023 | 56.7% | 43.3% | 91.8% | 0.595 (ML worse) |
| DOGE | 7d | hist_mean | 1.0387 (hgb) | 1.1337 | 61.9% | 38.1% | 94.2% | 0.088 (ML worse) |
| ADA | 1d | ridge | 0.9982 (ridge) | 1.0046 | 58.9% | 41.1% | 85.5% | 0.340 (ML worse) |
| ADA | 7d | zero | 1.0709 (hgb) | 1.0000 | 59.2% | 40.8% | 84.1% | 0.461 (ML worse) |
| LINK | 1d | ridge | 0.9991 (ridge) | 1.0042 | 47.4% | 47.4% | 93.2% | 0.504 (ML worse) |
| LINK | 7d | zero | 1.1081 (hgb) | 1.0000 | 44.4% | 44.4% | 93.4% | 0.006 (ML worse) |
| XLM | 1d | zero | 1.0004 (ridge) | 1.0000 | 51.2% | 41.1% | 85.2% | 0.739 (ML better) |
| XLM | 7d | zero | 1.0884 (ridge) | 1.0000 | 61.9% | 38.1% | 84.9% | 0.019 (ML worse) |
| BCH | 1d | zero | 1.0060 (ridge) | 1.0000 | 46.6% | 46.6% | 88.2% | 0.906 (ML worse) |
| BCH | 7d | zero | 1.0952 (hgb) | 1.0000 | 52.1% | 45.2% | 82.2% | 0.001 (ML worse) |
| LTC | 1d | zero | 1.0014 (ridge) | 1.0000 | 44.7% | 47.4% | 92.9% | 0.746 (ML worse) |
| LTC | 7d | zero | 1.0908 (hgb) | 1.0000 | 56.7% | 43.3% | 91.8% | 0.040 (ML worse) |
| AVAX | 1d | zero | 1.0016 (ridge) | 1.0000 | 51.8% | 46.3% | 89.9% | 0.592 (ML worse) |
| AVAX | 7d | zero | 1.2392 (hgb) | 1.0000 | 57.0% | 43.0% | 92.3% | 0.120 (ML worse) |
| DOT | 1d | zero | 1.0033 (ridge) | 1.0000 | 58.9% | 41.1% | 83.0% | 0.240 (ML better) |
| DOT | 7d | zero | 1.1263 (hgb) | 1.0000 | 60.8% | 39.2% | 80.5% | 0.781 (ML worse) |
| NEAR | 1d | zero | 1.0041 (ridge) | 1.0000 | 55.1% | 44.9% | 81.6% | 0.310 (ML better) |
| NEAR | 7d | zero | 1.1199 (hgb) | 1.0000 | 50.4% | 49.6% | 81.6% | 0.853 (ML better) |
| UNI | 1d | zero | 1.0020 (ridge) | 1.0000 | 54.2% | 45.8% | 82.2% | 0.252 (ML worse) |
| UNI | 7d | zero | 1.1090 (hgb) | 1.0000 | 56.4% | 43.6% | 77.5% | 0.102 (ML worse) |
| SUI | 1d | hist_mean | 0.9997 (ridge) | 1.0029 | 56.4% | 43.6% | 88.5% | 0.255 (ML worse) |
| SUI | 7d | hist_mean | 1.0480 (hgb) | 1.0210 | 58.4% | 41.6% | 82.2% | 0.000 (ML worse) |
| ATOM | 1d | zero | 1.0012 (ridge) | 1.0000 | 55.1% | 44.9% | 93.2% | 0.953 (ML worse) |
| ATOM | 7d | zero | 1.1427 (hgb) | 1.0000 | 57.5% | 42.5% | 88.2% | 0.070 (ML worse) |

### What this shows

- **No model reliably beats predicting "no change".** On validation the best ML model was ahead in 8 of 36 cases, by at most 0.19% RMSE. The 6 ML models that were selected all had test RMSE equal to or worse than no change (ratios 1.0002–1.0086).
- **Significant differences go the wrong way.** The 8 cases with DM p < 0.05 all have the ML model *less* accurate than no change (mostly 7-day gradient boosting, which overfits overlapping weekly returns). The 4 "ML better" cases are far from significant (p ≥ 0.24).
- **Direction:** no classifier beat the base rate on validation Brier score, so every "probability of a rise" shown is the historical up-share. Direction accuracies above 50% in the table come from the base rate predicting "down" for coins that mostly fell in the test year (e.g. XRP 62% accuracy = 1 − 37.8% up days); they are not skill.
- **Intervals** cover 77.5–99.5% of test outcomes against an 80% target: mostly conservative, because the test year was calmer than the validation history.
- **Backtest (BTC, 1 day):** on validation the rule returned +104.6% (Sharpe 0.53, 9% time invested, 192 position changes) against buy-and-hold +1,646% (Sharpe 0.96). On the test year it never cleared the cost threshold and stayed in cash (0%) while buy-and-hold lost 26.4%. Staying out is not evidence of skill, which is why the signal rule requires a higher Sharpe *and* return and treats an undefined Sharpe as a failure.
- **Research signal:** with these results, no coin or horizon passes all three evidence checks, so the site shows no buy/sell stance anywhere.

This matches the sentiment study's finding (README) and the wider literature: daily OHLCV-derived features carry little exploitable short-horizon information for liquid crypto assets. The platform reports this rather than presenting the forecasts as reliable.

## 6. Reproducing

```bash
cd backend
python scripts/pipeline.py backfill             # real candles (resumable)
python scripts/pipeline.py train-price-models   # ≈ 1 min per coin on a laptop; seed 42
python -m pytest -q tests/test_price_models.py
```

Results change as new days of data arrive (the test year moves forward). Each run stores its own version and metrics, and the Models page always shows the active version's stored numbers.
