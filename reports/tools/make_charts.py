"""Charts for the project report, generated from the real database.

Run with a Python that has matplotlib (here: Anaconda):
    C:\\anaconda3\\python.exe reports/tools/make_charts.py

The SQLite database is opened read-only. Every statistic quoted in the report
from these charts is written to reports/assets/chart_stats.json.
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter, PercentFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "backend" / "data" / "cryptosentinel.db"
OUT = ROOT / "reports" / "assets" / "charts"
OUT.mkdir(parents=True, exist_ok=True)
EV = json.loads((ROOT / "reports" / "assets" / "evidence.json").read_text(encoding="utf-8"))

NAVY, BLUE, CYAN, VIOLET, AMBER, GREY, RED, GREEN = "#0b1f3a", "#2563c9", "#0b8fa3", "#6a55d6", "#c27c0e", "#8a94a6", "#c42a48", "#0b7a4a"
INK, INK2, GRID = "#1b2333", "#4a5568", "#e3e8ef"
PALETTE = [BLUE, CYAN, VIOLET, AMBER, "#2f9e6e", "#d45d79"]

plt.rcParams.update({
    "font.family": "Segoe UI", "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9, "axes.edgecolor": "#c5cdd9",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.7,
    "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "legend.fontsize": 8.5, "svg.fonttype": "path",
    "axes.titleweight": "semibold", "axes.titlecolor": INK, "axes.titlelocation": "left", "figure.dpi": 100,
})

stats: dict = {}


def save(fig, name):
    fig.savefig(OUT / f"{name}.svg", bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)
    print("chart", name)


con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
raw = pd.read_sql_query("SELECT symbol, date, open, high, low, close, quote_volume, trade_count FROM ohlcv_daily WHERE provider='binance'", con, parse_dates=["date"])
close = raw.pivot(index="date", columns="symbol", values="close").sort_index()
qvol = raw.pivot(index="date", columns="symbol", values="quote_volume").sort_index()
logret = np.log(close).diff()
coins = [c["symbol"] for c in EV["coins"]]
last_day = close.index.max()

# ── extreme intraday wicks (valid candles whose low is below half the close) ──
w = raw[raw["low"] < 0.5 * raw["close"]].sort_values(["date", "symbol"])
stats["wicks"] = {"n": int(len(w)), "events": [{"symbol": r.symbol, "date": r.date.strftime("%Y-%m-%d"), "low_over_close": float(r.low / r.close)} for r in w.itertuples()],
                  "dates": sorted({d.strftime("%Y-%m-%d") for d in w["date"]})}

# ── 1. data availability timeline ──────────────────────────────────────────
per = {r["symbol"]: r for r in EV["dataset"]["per_series"]}
order = sorted(coins, key=lambda s: per[s]["first"])
fig, ax = plt.subplots(figsize=(7.2, 4.1))
for i, s in enumerate(order):
    a, b = pd.Timestamp(per[s]["first"]), pd.Timestamp(per[s]["last"])
    ax.barh(i, (b - a).days + 1, left=mdates.date2num(a), height=0.62, color=BLUE if s in ("BTC", "ETH") else CYAN, alpha=0.9)
    ax.text(mdates.date2num(b) + 25, i, f"{per[s]['n']:,} days", va="center", fontsize=7.5, color=INK2)
ax.set_yticks(range(len(order)), order)
ax.invert_yaxis()
ax.xaxis_date()
ax.set_xlim(mdates.date2num(pd.Timestamp("2017-06-01")), mdates.date2num(pd.Timestamp("2027-09-01")))
ax.grid(axis="y", visible=False)
ax.set_title("Stored daily candles per coin (Binance spot, completed UTC days)")
ax.set_xlabel("Date (UTC)")
save(fig, "fig_coverage")

# ── 2. records per year ────────────────────────────────────────────────────
by_year = pd.DataFrame(EV["dataset"]["by_year"])
fig, ax = plt.subplots(figsize=(7.2, 2.6))
ax.bar(by_year["year"], by_year["n"], color=BLUE, width=0.65)
for x, n, c in zip(by_year["year"], by_year["n"], by_year["coins"]):
    ax.text(x, n + 80, f"{n:,}\n{c} coins", ha="center", va="bottom", fontsize=7, color=INK2, linespacing=1.1)
ax.set_ylim(0, by_year["n"].max() * 1.28)
ax.set_ylabel("Candles")
ax.set_title("Candles stored per calendar year (2026 runs to 23 Oct)")
ax.grid(axis="x", visible=False)
save(fig, "fig_records_year")

# ── 3. BTC and ETH price history (log scale) ───────────────────────────────
fig, ax = plt.subplots(figsize=(7.2, 3.0))
for s, col in (("BTC", BLUE), ("ETH", VIOLET)):
    ax.plot(close.index, close[s], color=col, lw=1.1, label=f"{s}/USDT close")
ax.set_yscale("log")
ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"${v:,.0f}"))
ax.set_title("BTC and ETH daily close, 17 Aug 2017 – 23 Oct 2026 (log scale)")
ax.set_ylabel("Price (USDT, log scale)")
ax.legend(loc="upper left")
save(fig, "fig_price_log")
stats["btc_eth"] = {s: {"first": float(close[s].dropna().iloc[0]), "last": float(close[s].dropna().iloc[-1]), "max": float(close[s].max()),
                        "max_date": close[s].idxmax().strftime("%Y-%m-%d"), "min": float(close[s].min()), "min_date": close[s].idxmin().strftime("%Y-%m-%d")}
                    for s in ("BTC", "ETH")}

# ── 4. normalised performance since 2021 ───────────────────────────────────
base = pd.Timestamp("2021-01-01")
sel = ["BTC", "ETH", "BNB", "XRP", "SOL", "ADA"]
norm = close.loc[base:, sel]
norm = norm / norm.iloc[0] * 100
fig, ax = plt.subplots(figsize=(7.2, 3.0))
for s, col in zip(sel, PALETTE):
    ax.plot(norm.index, norm[s], lw=1.05, color=col, label=s)
ax.set_yscale("log")
ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
ax.set_title("Growth of 100 invested on 1 Jan 2021 (close-to-close, log scale)")
ax.set_ylabel("Index (1 Jan 2021 = 100)")
ax.legend(ncol=6, loc="upper left")
save(fig, "fig_normalised")
stats["normalised_end"] = {s: float(norm[s].iloc[-1]) for s in sel}

# ── 5. distribution of daily returns ───────────────────────────────────────
fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.9), sharey=True)
stats["returns"] = {}
for ax, s, col in zip(axes, ("BTC", "ETH", "SOL"), (BLUE, VIOLET, CYAN)):
    r = logret[s].dropna()
    sd, mu = r.std(), r.mean()
    kurt = float(((r - mu) ** 4).mean() / sd**4 - 3)
    ax.hist(r, bins=np.linspace(-0.25, 0.25, 101), density=True, color=col, alpha=0.85)
    x = np.linspace(-0.25, 0.25, 400)
    ax.plot(x, np.exp(-0.5 * ((x - mu) / sd) ** 2) / (sd * math.sqrt(2 * math.pi)), color=INK, lw=0.9, ls="--", label="normal, same σ")
    ax.set_title(f"{s}: σ = {sd:.2%}, excess kurtosis {kurt:.1f}", fontsize=8, loc="center")
    ax.tick_params(axis="x", labelsize=7.5)
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlim(-0.2, 0.2)
    stats["returns"][s] = {"n": int(len(r)), "mean": float(mu), "std": float(sd), "excess_kurtosis": kurt, "min": float(r.min()), "max": float(r.max()),
                           "share_abs_gt_5pct": float((r.abs() > 0.05).mean()),
                           "min_date": r.idxmin().strftime("%Y-%m-%d"), "max_date": r.idxmax().strftime("%Y-%m-%d"),
                           "min_simple": float(math.expm1(r.min()))}
axes[0].set_ylabel("Density")
axes[0].legend(loc="upper left", fontsize=7)
fig.suptitle("Distribution of daily log returns (full stored history)", x=0.01, y=1.0, ha="left", fontsize=10, fontweight="semibold", color=INK)
fig.supxlabel("Daily log return", fontsize=9, color=INK2, y=-0.02)
fig.tight_layout(rect=(0, 0.02, 1, 0.95))
save(fig, "fig_returns_hist")

# ── 6. rolling 30-day volatility ───────────────────────────────────────────
vol30 = logret.rolling(30, min_periods=25).std() * math.sqrt(365)
fig, ax = plt.subplots(figsize=(7.2, 2.8))
for s, col in (("BTC", BLUE), ("ETH", VIOLET), ("SOL", CYAN)):
    v = vol30[s].loc["2021-01-01":]
    ax.plot(v.index, v, lw=1.0, color=col, label=s)
ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
ax.set_title("30-day realised volatility, annualised (√365), 2021 – 23 Oct 2026")
ax.set_ylabel("Annualised volatility")
ax.legend(ncol=3, loc="upper right")
save(fig, "fig_rolling_vol")

# ── 7. volatility comparison (last 365 days) ───────────────────────────────
window = logret.loc[last_day - pd.Timedelta(days=364):]
annvol = (window.std() * math.sqrt(365)).reindex(coins).sort_values()
fig, ax = plt.subplots(figsize=(7.2, 3.0))
ax.bar(annvol.index, annvol.values, color=[BLUE if s == "BTC" else CYAN for s in annvol.index], width=0.65)
for i, v in enumerate(annvol.values):
    ax.text(i, v + 0.012, f"{v:.0%}", ha="center", fontsize=7, color=INK2)
ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
ax.set_title(f"Annualised volatility of daily log returns, {window.index.min():%d %b %Y} – {last_day:%d %b %Y}")
ax.grid(axis="x", visible=False)
save(fig, "fig_vol_bar")
stats["annual_vol_365d"] = {k: float(v) for k, v in annvol.items()}
stats["vol_window"] = [window.index.min().strftime("%Y-%m-%d"), last_day.strftime("%Y-%m-%d")]

# ── 8. correlation heatmap ─────────────────────────────────────────────────
corr = window[coins].corr()
fig, ax = plt.subplots(figsize=(6.6, 5.6))
im = ax.imshow(corr.values, cmap="Blues", vmin=0, vmax=1)
ax.set_xticks(range(len(coins)), coins, rotation=90, fontsize=7.5)
ax.set_yticks(range(len(coins)), coins, fontsize=7.5)
ax.grid(False)
for i in range(len(coins)):
    for j in range(len(coins)):
        ax.text(j, i, f"{corr.values[i, j]:.2f}", ha="center", va="center", fontsize=5.6, color="white" if corr.values[i, j] > 0.6 else INK)
cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
cb.ax.tick_params(labelsize=7)
ax.set_title("Pearson correlation of daily log returns (same 365 days)")
save(fig, "fig_corr")
off = corr.values[np.triu_indices(len(coins), 1)]
stats["corr"] = {"mean_pairwise": float(off.mean()), "min": float(off.min()), "max": float(off.max()),
                 "min_pair": [corr.index[i] for i in np.argwhere(corr.values == off.min())[0]],
                 "btc_eth": float(corr.loc["BTC", "ETH"]), "btc_trx": float(corr.loc["BTC", "TRX"])}

# ── 9. monthly exchange volume ─────────────────────────────────────────────
mv = qvol[["BTC", "ETH"]].loc["2019-01-01":].resample("MS").sum() / 1e9
fig, ax = plt.subplots(figsize=(7.2, 2.7))
ax.bar(mv.index, mv["BTC"], width=24, color=BLUE, label="BTC/USDT")
ax.bar(mv.index, mv["ETH"], width=24, bottom=mv["BTC"], color=VIOLET, alpha=0.85, label="ETH/USDT")
ax.set_ylabel("Quote volume (billion USDT)")
ax.set_title("Monthly traded volume on Binance spot pairs (quote currency), 2019 – Oct 2026")
ax.legend(loc="upper left", ncol=2)
ax.grid(axis="x", visible=False)
save(fig, "fig_volume")
stats["volume_peak_month"] = {"month": (mv["BTC"] + mv["ETH"]).idxmax().strftime("%Y-%m"), "bn_usdt": float((mv["BTC"] + mv["ETH"]).max())}

# ── 10. model evaluation: test RMSE ratio vs no-change ─────────────────────
rows = pd.DataFrame(EV["models"]["rows"])
rows["ratio_test"] = rows["test_rmse_selected"] / rows["test_rmse_zero"]
rows["ratio_best_ml"] = rows["test_rmse_best_ml"] / rows["test_rmse_zero"]
rows["val_gain"] = 1 - rows["val_rmse_best_ml"] / rows["val_rmse_zero"]
fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.6), sharey=True)
for ax, h in zip(axes, (1, 7)):
    g = rows[rows["horizon"] == h].set_index("symbol").reindex(coins)
    y = np.arange(len(g))
    ax.barh(y - 0.2, (g["ratio_best_ml"] - 1) * 100, height=0.38, color=VIOLET, label="best ML model")
    ax.barh(y + 0.2, (g["ratio_test"] - 1) * 100, height=0.38, color=BLUE, label="selected model")
    ax.axvline(0, color=INK, lw=0.8)
    ax.set_yticks(y, g.index, fontsize=7.5)
    ax.invert_yaxis()
    ax.set_title(f"{h}-day horizon", fontsize=9)
    ax.set_xlabel("Test RMSE vs no-change (%)")
    ax.grid(axis="y", visible=False)
h1, l1 = axes[0].get_legend_handles_labels()
fig.legend(h1, l1, loc="upper right", ncol=2, fontsize=7.5, bbox_to_anchor=(1.0, 0.985))
fig.suptitle("Untouched test year: RMSE relative to “no change” (0 = equal, > 0 = worse)", x=0.01, y=0.985, ha="left", fontsize=10, fontweight="semibold", color=INK)
fig.tight_layout(rect=(0, 0, 1, 0.93))
save(fig, "fig_rmse_ratio")
stats["models"] = {
    "n": int(len(rows)), "selected_baseline": int(rows["regressor"].isin(["zero", "hist_mean"]).sum()),
    "selected_ridge": int((rows["regressor"] == "ridge").sum()), "selected_hgb": int((rows["regressor"] == "hgb").sum()),
    "best_ml_beats_zero_val": int((rows["val_rmse_best_ml"] < rows["val_rmse_zero"]).sum()),
    "max_val_gain": float(rows["val_gain"].max()),
    "best_ml_ratio_test_min": float(rows["ratio_best_ml"].min()), "best_ml_ratio_test_max": float(rows["ratio_best_ml"].max()),
    "best_ml_better_test": int((rows["ratio_best_ml"] < 1).sum()),
    "selected_ml_rows": rows[~rows["regressor"].isin(["zero", "hist_mean"])][["symbol", "horizon", "regressor", "ratio_test"]].to_dict("records"),
    "dm_sig_better": int(((rows["dm_p"] < 0.05) & (rows["dm_stat"] < 0)).sum()),
    "dm_sig_worse": int(((rows["dm_p"] < 0.05) & (rows["dm_stat"] > 0)).sum()),
    "coverage_min": float(rows["interval_coverage_test"].min()), "coverage_max": float(rows["interval_coverage_test"].max()),
    "coverage_mean": float(rows["interval_coverage_test"].mean()),
    "clf_beats_base_rate_test": int((rows["test_brier_selected_clf"] < rows["test_brier_base_rate"] - 1e-12).sum()),
    "clf_selected_base_rate": int((rows["classifier"] == "base_rate").sum()),
    "dir_acc_min": float(rows["test_dir_acc_best_ml"].min()), "dir_acc_max": float(rows["test_dir_acc_best_ml"].max()),
    "dir_acc_mean": float(rows["test_dir_acc_best_ml"].mean()),
    "test_n": sorted(set(rows["test_n"])), "val_n_range": [int(rows["val_n"].min()), int(rows["val_n"].max())],
}

# ── 11. interval coverage ──────────────────────────────────────────────────
fig, ax = plt.subplots(figsize=(7.2, 2.6))
x = np.arange(len(coins))
for off, h, col in ((-0.2, 1, BLUE), (0.2, 7, CYAN)):
    g = rows[rows["horizon"] == h].set_index("symbol").reindex(coins)
    ax.bar(x + off, g["interval_coverage_test"], width=0.38, color=col, label=f"{h}-day")
ax.axhline(0.8, color=AMBER, lw=1.2, ls="--", label="nominal 80%")
ax.set_xticks(x, coins, fontsize=7.5)
ax.set_ylim(0.6, 1.02)
ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
ax.set_title("Share of test-year outcomes inside the 80% forecast interval", pad=20)
ax.legend(ncol=3, loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=7.5)
ax.grid(axis="x", visible=False)
save(fig, "fig_interval_coverage")

# ── 12. directional accuracy vs up-share ───────────────────────────────────
fig, ax = plt.subplots(figsize=(7.2, 2.6))
for off, h, col in ((-0.2, 1, BLUE), (0.2, 7, CYAN)):
    g = rows[rows["horizon"] == h].set_index("symbol").reindex(coins)
    ax.bar(x + off, g["test_dir_acc_best_ml"], width=0.38, color=col, label=f"best ML, {h}-day")
    ax.scatter(x + off, g["test_up_share"], marker="_", s=90, color=INK, zorder=3, label="share of up days" if h == 1 else None)
ax.axhline(0.5, color=GREY, lw=0.8, ls=":")
ax.set_xticks(x, coins, fontsize=7.5)
ax.set_ylim(0.3, 0.75)
ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
ax.set_title("Test-year directional accuracy of the best ML regressor (bars) vs share of up days (ticks)", pad=20)
ax.legend(ncol=3, loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=7.5)
ax.grid(axis="x", visible=False)
save(fig, "fig_direction")

# ── 13. BTC 1-day: walk-forward predictions vs outcomes, and cost-aware backtest ──
btc = rows[(rows["symbol"] == "BTC") & (rows["horizon"] == 1)].iloc[0]
oos = pd.read_sql_query("SELECT date, segment, y_true, preds_json FROM pm_oos WHERE version=? AND symbol='BTC' AND horizon=1 ORDER BY date",
                        con, params=(btc["version"],), parse_dates=["date"])
p = pd.json_normalize(oos["preds_json"].map(json.loads))
oos = pd.concat([oos.drop(columns="preds_json"), p], axis=1)
test = oos[oos["segment"] == "test"].reset_index(drop=True)
best = btc["best_ml"]
fig, ax = plt.subplots(figsize=(7.2, 2.7))
ax.bar(test["date"], test["y_true"], width=1.0, color=np.where(test["y_true"] >= 0, "#9ec5f0", "#f2b8c2"), label="actual next-day return")
ax.plot(test["date"], test[best], color=NAVY, lw=1.1, label=f"{best} forecast")
ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
ax.set_title(f"BTC, 1-day horizon, test year {btc['test_range'][0]} – {btc['test_range'][1]}: forecasts vs outcomes", pad=20)
ax.legend(loc="lower right", ncol=2, bbox_to_anchor=(1.0, 1.0), fontsize=7.5)
save(fig, "fig_btc_oos")
stats["btc_oos"] = {"model": best, "pred_std": float(test[best].std()), "actual_std": float(test["y_true"].std()),
                    "pred_min": float(test[best].min()), "pred_max": float(test[best].max()), "n": int(len(test))}

cost = (EV["models"]["config"]["fee_bps"] + EV["models"]["config"]["slippage_bps"]) / 10_000
pos = (test[best].to_numpy() > 2 * cost).astype(float)
y = test["y_true"].to_numpy()
changes = np.abs(np.diff(np.concatenate([[0.0], pos])))
strat = pos * y - changes * cost
bh = y.copy()
bh[0] -= cost
eq_s, eq_b = np.cumprod(1 + strat), np.cumprod(1 + bh)
stored = btc["backtest"]["test"]
assert abs((eq_s[-1] - 1) - stored["strategy"]["total_return"]) < 1e-9 and abs((eq_b[-1] - 1) - stored["buy_and_hold"]["total_return"]) < 1e-9, "backtest recomputation mismatch"
fig, ax = plt.subplots(figsize=(7.2, 2.6))
ax.plot(test["date"], eq_b, color=GREY, lw=1.1, label=f"buy and hold ({eq_b[-1] - 1:+.1%})")
ax.plot(test["date"], eq_s, color=BLUE, lw=1.4, label=f"model rule, after costs ({eq_s[-1] - 1:+.1%}, exposure {pos.mean():.0%})")
ax.axhline(1, color=INK, lw=0.6)
ax.set_ylabel("Growth of 1")
ax.set_title("BTC research backtest on the test year (fees 10 bps + slippage 5 bps per side)")
ax.legend(loc="lower left")
save(fig, "fig_btc_backtest")
stats["btc_backtest"] = {"strategy_total": float(eq_s[-1] - 1), "bh_total": float(eq_b[-1] - 1), "exposure": float(pos.mean()),
                         "trades": int(changes.sum()), "matches_stored": True, "validation": btc["backtest"]["validation"]}

# ── 14. Diebold–Mariano statistics ─────────────────────────────────────────
fig, ax = plt.subplots(figsize=(7.2, 2.6))
for off, h, col in ((-0.2, 1, BLUE), (0.2, 7, CYAN)):
    g = rows[rows["horizon"] == h].set_index("symbol").reindex(coins)
    ax.bar(x + off, g["dm_stat"], width=0.38, color=[RED if (pv < 0.05 and st > 0) else col for pv, st in zip(g["dm_p"], g["dm_stat"])],
           label=f"{h}-day")
ax.axhline(0, color=INK, lw=0.8)
ax.set_xticks(x, coins, fontsize=7.5)
ax.set_title("Diebold–Mariano statistic, best ML vs no-change on the test year (red: ML significantly worse, p < 0.05)")
ax.set_ylabel("DM statistic (HLN-corrected)")
ax.legend(loc="upper left", ncol=2)
ax.grid(axis="x", visible=False)
save(fig, "fig_dm")

(ROOT / "reports" / "assets" / "chart_stats.json").write_text(json.dumps(stats, indent=1, default=str), encoding="utf-8")
print("stats written")
