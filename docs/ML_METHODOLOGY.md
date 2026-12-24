# Price models: methodology and evaluation

Code: `backend/app/services/price_models.py` (features, training, evaluation, persistence, inference) and `backend/app/services/indicators.py`. Tests: `backend/tests/test_price_models.py`.

The separate sentiment study (does news sentiment predict 1–3 day BTC, ETH and SOL returns?) is documented in the README section *Sentiment research study* and on the `/methodology` page.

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
| Return (regression) | `zero` (no change), `hist_mean` (training mean), `ridge` (RidgeCV; 1 day: α ∈ logspace(−1, 4, 30), leave-one-out; 7 days: α ∈ logspace(−1, 6, 15), five time-ordered folds with a 7-row gap; median imputation + missing flags + standard scaling), `hgb` (HistGradientBoostingRegressor, lr 0.03; 1 day: 150 iterations, depth 3, min leaf 40, L2 1; 7 days: 50 iterations, depth 2, min leaf 200, L2 10) |
| Direction (classification) | `base_rate` (training up-share), `logit` (L2, C = 0.05, same preprocessing), `hgb_clf` (same settings as `hgb`) |

Deep learning was not added: with ~1,300–3,400 daily rows per coin and no linear or boosted model significantly beating a no-change forecast, an LSTM is not justified. Adding one would need the same evaluation and would only be reported if it won.

## 4. Validation design (no shuffling)

1. Usable rows are ordered by date. The **last 365 labelled days** (`PM_TEST_DAYS`) form the **test** period.
2. Out-of-sample predictions start `PM_MIN_TRAIN_DAYS` (365) after the first usable row. Expanding walk-forward with a refit every 30 days. A block starting at day *s* trains only on rows with *t* ≤ *s* − *h*: their targets were fully observed at *s*. This **embargo** stops overlapping 7-day labels leaking (tested by `test_walk_forward_embargo_and_segments`).
3. Imputation and scaling are fitted inside each pipeline, on that refit's training rows only.
   Validation rows whose *h*-day target reaches into the test period are **purged** (`test_validation_targets_never_reach_into_the_test_period`). Before pm-1.1.0 the last validation targets were computed from the first test-period prices.
4. **Selection** uses validation predictions only (out-of-sample days before the test period). The default is `zero` (no change), or `base_rate` for direction. `hist_mean` or an ML model replaces it only if its validation loss (squared error for returns, Brier score for direction) is lower **and** the difference is significant (Diebold–Mariano, p < 0.05). Before pm-1.1.0 any lead, however small, was enough; the 0.02–0.19% leads that this let through did not hold up on test data. `test_selection_ignores_test_period` makes the model perfect on test only and checks the selection and interval do not change.
5. The **test period** is predicted by the same walk-forward but never influences any choice. It is a held-out estimate, not a fully independent one: see the note at the end of section 5a.
6. **80% interval** shown on the site: the forecast plus the 10th–90th percentile of the selected model's last 365 out-of-sample errors. Its coverage repeats that calculation for each test day with only the errors known by then (`live_style_coverage`).
   The range shown to visitors uses the last 365 out-of-sample errors instead; `live_test_coverage` measures that range the same way on test.
7. **Diebold–Mariano** test (squared errors, Newey–West variance with *h*−1 lags, Harvey–Leybourne–Newbold correction) of the best non-baseline model against no-change on the test period.
8. **Regimes**: test RMSE split by high/low volatility (30-day volatility above/below the median of all *earlier* days; no look-ahead).
9. **Research backtest** (1-day horizon only, non-overlapping): hold the coin for the next day when the best ML model predicts a return above the round-trip cost, else hold cash. 10 bps fee + 5 bps slippage per side on every position change; long-only, no leverage; compared with buy-and-hold (one entry cost) on validation and test separately.

The backtest decides at a day's close from data up to that close and is assumed to trade at that same price, so it ignores the spread beyond the fixed slippage, market impact, taxes and interest on cash. A position earns the next day's close-to-close return; the decisions come from the walk-forward predictions, never from a model that has seen the day. It is a research result, not a tradable one. The separate sentiment study tests 1–3 day horizons for BTC, ETH and SOL with its own baselines; there a forecast may use the historical mean when that validates best, and a machine-learning model needs the same significant advantage.

After evaluation, the selected return and direction models (and the best ML regressor, used only for the research signal) are refitted on all labelled rows and saved to `backend/data/models/price/<version>/<SYMBOL>_h<h>.joblib` with metadata (data source and range, features, parameters, validation and test ranges, live interval). `pm_models` records each version; exactly one is active per coin and horizon. Inference loads the artefact, computes features for the latest completed day and stores the prediction in `pm_predictions` (append-only, unique per version/coin/horizon/day). Realised returns are filled once the target day's candle arrives.

Models are retrained only by `python scripts/pipeline.py train-price-models`, the `POST /api/v1/jobs/train-price-models` job, or the weekly scheduler. Page loads never train.

## 5. Results of the reference run

> These are the results of code `pm-1.1.0`. Section 5a describes what `pm-1.2.0` changed.

Run `pm-20261217T174424Z-3204e8`, code `pm-1.1.0`, trained 17 Dec 2026 on Binance daily candles up to 2026-12-16. For BTC, 1 day: validation 2018-09-11 → 2025-12-14, test 2025-12-16 → 2026-12-15. For 7 days: validation to 2025-12-02, test 2025-12-10 → 2026-12-09.

Ratios are RMSE divided by the RMSE of always predicting no change: below 1 is better. "Selection p" compares the best ML model with the best baseline on validation; a small p with a ratio above 1 means the ML model was significantly *worse*. "DM p" compares the best ML model with no change on the test year.

| Coin | h | Selected | Best ML RMSE / no-change (val.) | Selection p | Best ML RMSE / no-change (test) | DM p (test) | Selected price MAPE (test) | Up-share / direction acc. (test) | 80% coverage |
|---|---|---|---|---|---|---|---|---|---|
| BTC | 1d | hist_mean | 0.9992 (ridge) | 0.565 | 1.0030 | 0.259 (worse) | 1.70% | 47.9% / 47.9% | 87.4% |
| BTC | 7d | hist_mean | 1.0816 (hgb) | 0.000 | 1.0097 | 0.498 (worse) | 5.28% | 42.7% / 42.7% | 88.5% |
| ETH | 1d | hist_mean | 0.9994 (ridge) | 0.805 | 1.0043 | 0.187 (worse) | 2.15% | 49.9% / 49.9% | 87.7% |
| ETH | 7d | hist_mean | 1.0826 (hgb) | 0.000 | 1.0571 | 0.012 (worse) | 6.48% | 42.2% / 42.2% | 89.3% |
| BNB | 1d | hist_mean | 0.9982 (ridge) | 0.884 | 1.0101 | 0.017 (worse) | 1.70% | 50.7% / 50.7% | 94.0% |
| BNB | 7d | hist_mean | 1.0316 (hgb) | 0.006 | 1.0105 | 0.332 (worse) | 5.55% | 46.0% / 46.0% | 90.4% |
| XRP | 1d | hist_mean | 1.0001 (ridge) | 0.873 | 1.0013 | 0.826 (worse) | 2.23% | 42.7% / 53.7% | 90.1% |
| XRP | 7d | hist_mean | 1.0591 (hgb) | 0.001 | 1.0554 | 0.145 (worse) | 6.82% | 35.9% / 64.1% | 88.8% |
| SOL | 1d | zero | 1.0052 (ridge) | 0.195 | 1.0039 | 0.322 (worse) | 2.39% | 47.1% / 52.9% | 91.0% |
| SOL | 7d | zero | 1.1932 (hgb) | 0.000 | 1.1068 | 0.005 (worse) | 6.91% | 41.9% / 54.0% | 91.0% |
| TRX | 1d | hist_mean | 1.0093 (ridge) | 0.053 | 1.0299 | 0.051 (worse) | 0.92% | 51.5% / 51.5% | 97.5% |
| TRX | 7d | hist_mean | 1.0804 (hgb) | 0.000 | 1.0355 | 0.280 (worse) | 2.67% | 55.1% / 55.1% | 98.1% |
| DOGE | 1d | zero | 0.9994 (ridge) | 0.662 | 1.0044 | 0.390 (worse) | 2.38% | 43.8% / 56.2% | 91.5% |
| DOGE | 7d | zero | 1.0388 (hgb) | 0.380 | 1.0383 | 0.068 (worse) | 6.68% | 35.9% / 64.1% | 91.2% |
| ADA | 1d | zero | 0.9983 (ridge) | 0.554 | 1.0038 | 0.464 (worse) | 2.81% | 43.3% / 56.7% | 86.8% |
| ADA | 7d | zero | 1.0706 (hgb) | 0.000 | 1.0245 | 0.327 (worse) | 8.30% | 36.7% / 63.3% | 86.0% |
| LINK | 1d | zero | 0.9992 (ridge) | 0.813 | 1.0037 | 0.587 (worse) | 2.52% | 47.1% / 47.1% | 94.0% |
| LINK | 7d | zero | 1.1078 (hgb) | 0.000 | 1.0592 | 0.005 (worse) | 6.78% | 40.8% / 40.8% | 92.3% |
| XLM | 1d | zero | 1.0004 (ridge) | 0.876 | 0.9945 | 0.551 (better) | 2.81% | 41.6% / 55.1% | 85.8% |
| XLM | 7d | zero | 1.0884 (ridge) | 0.000 | 1.0507 | 0.015 (worse) | 7.70% | 35.6% / 64.4% | 84.1% |
| BCH | 1d | zero | 1.0056 (ridge) | 0.194 | 1.0040 | 0.498 (worse) | 2.57% | 44.1% / 44.9% | 88.5% |
| BCH | 7d | zero | 1.0928 (hgb) | 0.000 | 1.1669 | 0.000 (worse) | 8.11% | 41.1% / 52.9% | 79.5% |
| LTC | 1d | zero | 1.0014 (ridge) | 0.278 | 1.0028 | 0.486 (worse) | 2.01% | 47.9% / 45.2% | 94.0% |
| LTC | 7d | zero | 1.0902 (hgb) | 0.000 | 1.0267 | 0.082 (worse) | 6.14% | 41.4% / 58.6% | 90.1% |
| AVAX | 1d | zero | 1.0016 (ridge) | 0.628 | 1.0037 | 0.495 (worse) | 2.59% | 46.0% / 52.6% | 91.0% |
| AVAX | 7d | zero | 1.2359 (hgb) | 0.000 | 1.0272 | 0.186 (worse) | 6.84% | 41.4% / 58.6% | 91.8% |
| DOT | 1d | zero | 1.0027 (ridge) | 0.332 | 0.9981 | 0.698 (better) | 2.80% | 41.1% / 58.9% | 85.5% |
| DOT | 7d | zero | 1.1228 (hgb) | 0.000 | 1.0047 | 0.682 (worse) | 8.48% | 36.7% / 63.3% | 80.8% |
| NEAR | 1d | zero | 1.0040 (ridge) | 0.126 | 0.9977 | 0.322 (better) | 3.83% | 44.9% / 55.1% | 82.2% |
| NEAR | 7d | zero | 1.1152 (hgb) | 0.000 | 0.9993 | 0.981 (better) | 10.45% | 46.6% / 53.4% | 84.1% |
| UNI | 1d | zero | 1.0023 (ridge) | 0.343 | 1.0016 | 0.667 (worse) | 3.35% | 46.8% / 53.2% | 82.5% |
| UNI | 7d | zero | 1.1012 (hgb) | 0.000 | 1.0309 | 0.099 (worse) | 9.74% | 41.9% / 58.1% | 78.4% |
| SUI | 1d | zero | 1.0001 (ridge) | 0.989 | 1.0032 | 0.272 (worse) | 3.03% | 43.8% / 56.2% | 90.1% |
| SUI | 7d | zero | 1.0827 (hgb) | 0.046 | 1.2480 | 0.000 (worse) | 8.78% | 37.0% / 63.0% | 86.0% |
| ATOM | 1d | zero | 1.0012 (ridge) | 0.715 | 0.9997 | 0.950 (better) | 2.59% | 44.4% / 55.6% | 92.6% |
| ATOM | 7d | zero | 1.1428 (hgb) | 0.000 | 0.9985 | 0.943 (better) | 7.58% | 41.6% / 58.4% | 88.5% |

### What this shows

- **No ML model was selected**, for any coin or horizon. On validation the best ML model was ahead of no-change in 6 of 36 cases, by at most 0.18%, and never significantly.
- **On the test year** the best ML model was ahead in 6 of 36 cases, none significant (p ≥ 0.32). It was significantly worse in 7 cases.
- **Direction:** no classifier beat the base rate, so "probability of a rise" is the historical share of up days. Direction accuracy above 50% here reflects how often the coin rose or fell, not forecasting skill.
- **The historical-mean baseline is not better than no change** on the test year (up to 11% higher RMSE, BNB 7 days), because this was a falling market. It is kept where it won on validation: switching after seeing the test result would be test-set selection.
- **80% ranges** covered 78–98% of test outcomes.
- **Price MAPE** (1.7% for BTC at 1 day) looks small only because prices move little in a day. Always predicting "no change" scores 1.69%. It is not evidence of skill.
- **Live check:** the 36 forecasts stored on 24 Oct 2026 have matured. All 36 fell inside their 80% range, and their average error was slightly higher than predicting no change (1.46% against 1.45% at 1 day, 5.55% against 4.95% at 7 days). All came from one date, so this is a small, correlated sample.

Daily price and volume history carries little usable information about the next 1–7 days for these coins. The site reports that rather than presenting the forecasts as reliable. An LSTM or XGBoost would face the same test; neither was added, because the existing boosted models already lose to the baseline by overfitting.

## 5a. Changes in pm-1.2.0

Run `pm-20261219T165526Z-23e3f6`, trained locally on the same candles and scored on the same days as the reference run.

- **Default forecast.** The historical mean used to be selected on any lower validation error. Its lead was never significant (BTC p = 0.69 at 1 day, 0.72 at 7 days), so "no change" is now the default. All 36 selected forecasts are 0%.
- **7-day tuning.** Leave-one-out tuning was misled by overlapping 7-day targets and shrank far too little.
- **Evidence checks.** "Beats no change" now requires significance, and the backtest must also beat cash. The signal needs all four checks.

| 7 days, RMSE / no-change, median of 18 coins | Validation before | Validation after | Test before | Test after |
|---|---|---|---|---|
| Ridge | 1.182 | 1.004 | 1.022 | 1.018 |
| Gradient boosting | 1.090 | 1.015 | 1.033 | 1.017 |

**Not everything improved.** On the test year the 7-day ridge got worse for 9 of 18 coins, including BTC (0.974 → 1.017) and ETH (0.996 → 1.026); the earlier BTC lead was not significant (p = 0.22). No ML model significantly beats no change on validation or test.

**The test year is no longer untouched.** The test results of pm-1.1.0 were known when these rules were changed. The reasons come from validation data and from the overlap of the targets, but only new live forecasts are a fully independent check.

## 6. Reproducing

```bash
cd backend
python scripts/pipeline.py backfill             # real candles (resumable)
python scripts/pipeline.py train-price-models   # ≈ 1 min per coin on a laptop; seed 42
python -m pytest -q tests/test_price_models.py
```

Results change as new days of data arrive (the test year moves forward). Each run stores its own version and metrics, and the Models page always shows the active version's stored numbers.
