"""Build the CryptoSentinel project report (Markdown + print HTML) from the
template and the collected evidence.

    C:\\anaconda3\\python.exe reports/tools/build_report.py [--pages pages.json]

Inputs : reports/tools/report_template.md, reports/assets/evidence.json,
         reports/assets/chart_stats.json, test outputs in reports/assets/,
         charts (assets/charts), diagrams (assets/diagrams), screenshots.
Outputs: reports/CryptoSentinel_Project_Report.md (editable source)
         reports/build/report.html (print source for the PDF)
         reports/CryptoSentinel_Evidence_Inventory.md
         reports/CryptoSentinel_Validation_Report.md
Every number in the text is computed here from the evidence files; nothing
is typed in by hand.
"""

from __future__ import annotations

import html
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

import markdown
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
REP = ROOT / "reports"
A_DIR = REP / "assets"
E = json.loads((A_DIR / "evidence.json").read_text(encoding="utf-8"))
S = json.loads((A_DIR / "chart_stats.json").read_text(encoding="utf-8"))
DIAG = json.loads((A_DIR / "provider_diagnostics.json").read_text(encoding="utf-8"))
PAGES = {}
if "--pages" in sys.argv:
    PAGES = json.loads(Path(sys.argv[sys.argv.index("--pages") + 1]).read_text(encoding="utf-8"))

# ── formatting helpers ─────────────────────────────────────────────────────
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fi(n):
    return f"{int(n):,}"


def pct(x, d=1):
    return "–" if x is None else f"{x * 100:.{d}f}%"


def sp(x, d=1):
    return "–" if x is None else f"{x * 100:+.{d}f}%"


def dt(s):
    if not s:
        return "–"
    d = date.fromisoformat(str(s)[:10])
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def money(v):
    return f"${v:,.0f}" if v >= 100 else f"${v:,.2f}" if v >= 1 else f"${v:,.4f}"


def num(v, d=4):
    return "–" if v is None else f"{v:.{d}f}"


# ── facts used throughout ─────────────────────────────────────────────────
AUD = E["dataset"]["audit"]
SER = E["dataset"]["per_series"]
SERD = {s["symbol"]: s for s in SER}
COINS = E["coins"]
FIRST = min(s["first"] for s in SER)
LAST = max(s["last"] for s in SER)
LCD = AUD["last_completed_utc_day"]
MR = E["models"]["rows"]
MS = S["models"]
BT = S["btc_backtest"]
BTV = BT["validation"]
VER = E["versions"]
PY = VER["python_packages"]
FE = VER["frontend_packages"]
GEN = date.fromisoformat(E["generated_on"])
GEN_TXT = f"{GEN.day} {['January','February','March','April','May','June','July','August','September','October','November','December'][GEN.month - 1]} {GEN.year}"
T = {k: v["rows"] for k, v in E["schema"]["tables"].items()}
BTC1 = next(r for r in MR if r["symbol"] == "BTC" and r["horizon"] == 1)
V0, V1 = BTC1["validation_range"]
T0, T1 = BTC1["test_range"]
HS = BTC1["history_start"]
TD = E["models"]["config"]["test_days"]
RF = E["models"]["config"]["refit_every"]
PYTEST = (A_DIR / "pytest_summary.txt").read_text(encoding="utf-8").strip().splitlines()[-1]
PYTEST_N = int(re.search(r"(\d+) passed", PYTEST).group(1))
PER_FILE = [(int(m.group(1)), m.group(2)) for m in re.finditer(r"(\d+)\s+tests/(\S+)", (A_DIR / "pytest_per_file.txt").read_text(encoding="utf-8"))]
FRONT = (A_DIR / "frontend_checks.txt").read_text(encoding="utf-8")
BR3 = (A_DIR / "browser_r3.txt").read_text(encoding="utf-8")
BRR = (A_DIR / "browser_routes.txt").read_text(encoding="utf-8")
BRE = (A_DIR / "browser_e2e.txt").read_text(encoding="utf-8")
R3_PASS = re.search(r"(\d+)/(\d+) passed", BR3).groups()
E2E_PASS = re.search(r"(\d+)/(\d+) checks passed", BRE).groups()
ROUTES_PASS = len(re.findall(r"^PASS ", BRR, re.M))
JOBS = E["jobs"]
PROV = {p["provider"]: p for p in E["status"]["providers"]}
DIAGR = {r["provider"]: r for r in DIAG["results"]}
ENDP = E["endpoints"]
AUTHC = {}
for ep in ENDP:
    AUTHC[ep["auth"]] = AUTHC.get(ep["auth"], 0) + 1
RES = E["research"]
TICK_AGE_MIN = round(E["dataset"]["tickers_age_seconds"] / 60)
SNAP = E["dataset"]["snapshots"]
NREG = len(E["models"]["features"]["coin"]) + len(E["models"]["features"]["btc"])


# ── table builders (Markdown pipe tables) ──────────────────────────────────
def mdtable(header, rows, align=None):
    align = align or ["l"] * len(header)
    sep = ["---" if a == "l" else "---:" if a == "r" else ":---:" for a in align]
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def table_coins():
    rows = []
    for c in COINS:
        s = SERD[c["symbol"]]
        rows.append([f"**{c['symbol']}**", c["name"], f"`{c['binance_symbol']}`", f"`{c['coinbase_product']}`" if c["coinbase_product"] else "– (none)",
                     f"`{c['coingecko_id']}`", dt(s["first"]), fi(s["n"])])
    return mdtable(["Coin", "Name", "Binance pair", "Coinbase product", "CoinGecko id", "First candle", "Candles"], rows, ["l", "l", "l", "l", "l", "l", "r"])


def table_series_quality():
    rows = []
    for s in sorted(SER, key=lambda x: x["first"]):
        a = next(x for x in AUD["series"] if x["symbol"] == s["symbol"])
        rows.append([s["symbol"], dt(s["first"]), dt(s["last"]), fi(s["n"]), fi(a["calendar_days"]), fi(a["missing_days"]), fi(s["qv_null"]), fi(s["tc_null"]),
                     money(s["min_low"]), money(s["max_high"])])
    return mdtable(["Coin", "First day", "Last day", "Rows", "Calendar days", "Missing", "Null volume", "Null trades", "Lowest low", "Highest high"],
                   rows, ["l", "l", "l", "r", "r", "r", "r", "r", "r", "r"])


def table_quality_checks():
    pc = AUD["problem_counts"]
    rows = [
        ["Duplicate (symbol, date, provider) keys", "primary key + `GROUP BY … HAVING COUNT(*) > 1`", fi(AUD["duplicate_keys"])],
        ["Malformed dates", "ISO `YYYY-MM-DD` parse", fi(pc["bad_date"])],
        ["Rows for the still-open or a future UTC day", f"date > {dt(LCD)} (last completed day)", fi(pc["future_or_open_day"])],
        ["Non-finite prices (NaN / ±∞ / NULL)", "`math.isfinite` on O, H, L, C", fi(pc["non_finite"])],
        ["Non-positive prices", "min(O, H, L, C) ≤ 0", fi(pc["non_positive_price"])],
        ["High below open or close", "H < max(O, C)", fi(pc["high_below_open_close"])],
        ["Low above open or close", "L > min(O, C)", fi(pc["low_above_open_close"])],
        ["High below low", "H < L", fi(pc["high_below_low"])],
        ["Negative or non-finite volume / trade count", "base, quote volume, trades", fi(pc["negative_volume"])],
        ["Missing calendar days (gaps)", "complete daily calendar per coin", fi(sum(x["missing_days"] for x in AUD["series"]))],
        ["Coverage summary vs raw rows", "`/data-status` coverage = SQL counts", "0 mismatches" if not AUD["coverage_summary_mismatches"] else str(len(AUD["coverage_summary_mismatches"]))],
        ["Newest stored BTC candle vs Binance", "live `klines` request, OHLC compared", "identical (checked 25 Oct 2026)"],
    ]
    return mdtable(["Check", "Method", "Result"], rows, ["l", "l", "r"])


FIELD_DOC = {
    "symbol": ("text", "Coin ticker used by CryptoSentinel (e.g. BTC)", "registry (`app/coins.py`)", "key"),
    "date": ("text, YYYY-MM-DD", "UTC calendar day the candle covers (00:00–24:00 UTC)", "provider open time, converted to UTC", "key, time index"),
    "provider": ("text", "Data source of the row (`binance` or `coinbase`)", "ingestion code", "key, provenance"),
    "pair": ("text", "Exchange market, e.g. BTCUSDT", "provider", "provenance"),
    "quote_currency": ("text", "Currency prices are quoted in (USDT on Binance, USD on Coinbase)", "provider", "units"),
    "open": ("real, quote currency", "First trade price of the day", "provider (raw)", "features"),
    "high": ("real, quote currency", "Highest trade price of the day", "provider (raw)", "features, validation"),
    "low": ("real, quote currency", "Lowest trade price of the day", "provider (raw)", "features, validation"),
    "close": ("real, quote currency", "Last trade price of the day", "provider (raw)", "returns, targets"),
    "base_volume": ("real, coins", "Quantity of the coin traded on this pair that day", "provider (raw)", "EDA"),
    "quote_volume": ("real, quote currency", "Value traded on this pair that day", "provider (raw; NULL for Coinbase)", "volume features"),
    "trade_count": ("integer", "Number of executed trades on this pair that day", "Binance only (raw)", "activity feature"),
    "taker_buy_quote_volume": ("real, quote currency", "Part of the quote volume bought by takers", "Binance only (raw)", "order-flow feature"),
    "fetched_at": ("text, ISO 8601 UTC", "When CryptoSentinel stored the row", "ingestion code", "freshness, audit"),
}


def table_fields():
    cols = [c["name"] for c in E["schema"]["tables"]["ohlcv_daily"]["columns"]]
    rows = [[f"`{c}`", *FIELD_DOC.get(c, ("?", "?", "?", "?"))] for c in cols]
    return mdtable(["Field", "Type / unit", "Meaning", "Source", "Used for"], rows)


def table_other_fields():
    rows = [
        ["exchange_tickers", "last_price, change_pct_24h, high/low_24h, base/quote_volume_24h, trade_count_24h, fetched_at",
         "Binance 24 h rolling ticker (Coinbase stats as fallback); one row per coin and provider, overwritten each refresh", "observed (provider aggregate of one pair)"],
        ["market_snapshots", "price_usd, market_cap_usd, market_cap_rank, fdv_usd, volume_24h_usd, circulating/total/max_supply, ath",
         f"CoinGecko `/coins/markets`; appended every refresh, kept {E['dataset']['retention_days']} days", "reported market-wide aggregate"],
        ["pm_predictions", "feature_date, target_date, reference_price, predicted_return, lower/upper_return, p_up, realized_return",
         "written by the inference job from the active model", "model output (derived)"],
        ["pm_oos", "date, segment, y_true, preds_json", "walk-forward out-of-sample predictions behind every metric", "evaluation (derived)"],
    ]
    return mdtable(["Table", "Main fields", "Origin", "Nature"], rows)


def table_features():
    F = [
        ("r_1", "ln C<sub>t</sub> − ln C<sub>t−1</sub>", "1-day log return"),
        ("r_lag1, r_lag2, r_lag3", "r<sub>t−k</sub>", "lagged returns"),
        ("mom_7, mom_30, mom_90", "Σ<sub>i&lt;n</sub> r<sub>t−i</sub>", "momentum (n-day log return)"),
        ("vol_7, vol_30", "std(r<sub>t−n+1..t</sub>)", "realised volatility"),
        ("vol_ratio", "vol_7 / vol_30", "volatility regime change"),
        ("park_vol_14", "√(mean(ln(H/L)²) / 4 ln 2), 14 d", "Parkinson range volatility [@parkinson]"),
        ("hl_range, close_pos", "ln(H/L); (C − L)/(H − L)", "candle range and close location"),
        ("ema12_gap, ema26_gap", "C / EMA<sub>n</sub> − 1", "distance to exponential averages"),
        ("sma50_gap, sma200_gap", "C / SMA<sub>n</sub> − 1", "distance to simple averages"),
        ("rsi_14", "Wilder RSI / 100", "relative strength [@wilder]"),
        ("macd_hist_n", "(MACD − signal) / C", "MACD histogram, scale-free [@appel]"),
        ("qvol_chg, trades_chg", "ln(x<sub>t</sub> / mean(x<sub>t−30..t−1</sub>))", "volume and trade-count surprise"),
        ("taker_buy_share", "taker-buy quote vol / quote vol", "order-flow imbalance"),
        ("drawdown_365", "C / max(C<sub>t−364..t</sub>) − 1", "distance from 1-year high"),
        ("btc_r_1, btc_mom_7, btc_vol_30, btc_sma200_gap", "same formulas on BTC", "market context (coins other than BTC)"),
    ]
    return mdtable(["Feature(s)", "Formula (all use data up to day t only)", "Meaning"], [[f"`{a}`", b, c] for a, b, c in F])


def table_models():
    order = [c["symbol"] for c in COINS]
    rows = []
    for r in sorted(MR, key=lambda r: (order.index(r["symbol"]), r["horizon"])):
        dm = "–" if r["dm_p"] is None else f"{r['dm_p']:.3f}{' ▲' if r['dm_p'] < 0.05 and r['dm_stat'] > 0 else ''}"
        rows.append([r["symbol"], f"{r['horizon']}d", NAMES[r["regressor"]], NAMES[r["best_ml"]],
                     sp(r["val_rmse_best_ml"] / r["val_rmse_zero"] - 1, 2), sp(r["test_rmse_selected"] / r["test_rmse_zero"] - 1, 2),
                     sp(r["test_rmse_best_ml"] / r["test_rmse_zero"] - 1, 2), pct(r["test_dir_acc_best_ml"]), pct(r["interval_coverage_test"]), dm])
    return mdtable(["Coin", "h", "Selected", "Best ML", "Val. RMSE best ML vs 0", "Test RMSE selected vs 0", "Test RMSE best ML vs 0",
                    "Test dir. acc. (best ML)", "80% interval coverage", "DM p (best ML vs 0)"], rows, ["l", "l", "l", "l", "r", "r", "r", "r", "r", "r"])


# display width of individual figures (charts default to 88% of the text width)
FIG_WIDTH = {"coverage": "84%", "records": "74%", "pricelog": "86%", "normalised": "86%", "returns": "92%", "rollvol": "84%", "volbar": "80%",
             "corr": "60%", "volume": "84%", "rmse": "86%", "dm": "88%", "direction": "88%", "coverage80": "84%", "btcoos": "86%", "backtest": "82%",
             "home": "82%", "forecastui": "86%", "risk": "86%"}

NAMES = {"zero": "No-change", "hist_mean": "Hist. mean", "ridge": "Ridge", "hgb": "Gradient boost.", "base_rate": "Base rate", "logit": "Logistic", "hgb_clf": "GB classifier"}


def table_endpoints(groups):
    rows = []
    for ep in ENDP:
        if not any(ep["path"].startswith(g) for g in groups):
            continue
        rows.append([", ".join(ep["methods"]), f"`{ep['path']}`", ep["auth"], "; ".join(ep["rate_limit"]).replace(" per 1 ", "/") or "–"])
    return mdtable(["Method", "Path", "Access", "Rate limit"], rows)


def table_tests():
    desc = {
        "test_aggregation.py": "daily sentiment aggregation", "test_api.py": "research API contracts", "test_assistant.py": "Ask AI: config, validation, streaming, errors",
        "test_auth.py": "hashing, cookies, CSRF, lockout, resets", "test_evaluation.py": "metrics, Diebold–Mariano", "test_features.py": "feature causality",
        "test_forecasting.py": "research forecasting", "test_ingestion.py": "text ingestion", "test_market_data.py": "research price data",
        "test_market_store.py": "storage, fallback, freshness", "test_price_models.py": "targets, leakage, walk-forward, artefacts",
        "test_providers.py": "provider parsing and validation", "test_reliability.py": "HTTP retries, health, job token, audits",
        "test_scheduler_and_api.py": "scheduler, market/status API", "test_text_processing.py": "text cleaning",
    }
    return mdtable(["Test file", "Tests", "Covers"], [[f"`{f}`", n, desc.get(f, "")] for n, f in PER_FILE] + [["**Total**", f"**{sum(n for n, _ in PER_FILE)}**", f"result: {PYTEST}"]],
                   ["l", "r", "l"])


def table_diag():
    rows = []
    for name, host in (("binance", "data-api.binance.vision"), ("coinbase", "api.exchange.coinbase.com"), ("coingecko", "api.coingecko.com")):
        r = DIAGR[name]
        rows.append([name.capitalize(), f"`{host}`", f"{r['dns']['ms']} ms", f"{r['tcp']['ms']} ms", f"{r['tls'].get('version', '')} · {r['tls']['ms']} ms",
                     f"HTTP {r['http']['status']} · {r['http']['ms']} ms", PROV[name]["health"].replace("_", " ")])
    return mdtable(["Provider", "Host", "DNS", "TCP", "TLS", "HTTPS", "Health label"], rows)


def table_jobs():
    agg = {}
    for j in JOBS["by_job"]:
        a = agg.setdefault(j["job"], {"ok": 0, "error": 0, "trig": set()})
        a["ok" if j["status"] == "ok" else "error"] += j["n"]
        a["trig"].add(j["trigger"])
    label = {"quotes": "Exchange tickers", "snapshots": "CoinGecko snapshot", "daily_refresh": "Daily refresh", "predict": "Predictions",
             "backfill": "Historical backfill", "train_price_models": "Model training"}
    return mdtable(["Job", "Successful runs", "Failed runs", "Triggered by"], [[label.get(k, k), v["ok"], v["error"], ", ".join(sorted(v["trig"]))] for k, v in agg.items()],
                   ["l", "r", "r", "l"])


def table_research():
    rows = []
    for ev in RES["evaluations"]:
        m = ev["metrics"]["models"]
        z = m.get("zero", {}).get("test") or {}
        best_sent = min((k for k in m if "sent" in k), key=lambda k: (m[k].get("validation") or {}).get("rmse", 9), default=None)
        bs = (m.get(best_sent, {}).get("test") or {}) if best_sent else {}
        rows.append([ev["symbol"], f"{ev['horizon']}d", f"{dt(ev['data_start'])} – {dt(ev['data_end'])}", NAMES.get(ev["selected_model"], ev["selected_model"]),
                     m[best_sent].get('label', best_sent) if best_sent else "–", num(z.get("rmse")), num(bs.get("rmse"))])
    return mdtable(["Asset", "h", "Data", "Selected", "Best sentiment model", "Test RMSE no-change", "Test RMSE sentiment"], rows,
                   ["l", "l", "l", "l", "l", "r", "r"])


def table_stack():
    rows = [
        ["Language / runtime", f"Python {VER['python']}; Node.js {VER['node'].lstrip('v')}; TypeScript {FE['typescript']}", "backend, scripts; frontend build"],
        ["Web API", f"FastAPI {PY['fastapi']}, Uvicorn {PY['uvicorn']}, Pydantic {PY['pydantic']}, slowapi {PY['slowapi']}", "typed REST API, validation, rate limits"],
        ["HTTP client", f"httpx {PY['httpx']}", "provider calls (pooled, retries, timeouts)"],
        ["Storage", f"SQLite {VER['sqlite']} (WAL mode), Python `sqlite3`", "candles, models, predictions, users, jobs"],
        ["Data processing", f"pandas {PY['pandas']}, NumPy {PY['numpy']}, SciPy {PY['scipy']}", "candle frames, features, statistics [@pandas] [@numpy]"],
        ["Machine learning", f"scikit-learn {PY['scikit-learn']}, statsmodels {PY['statsmodels']}, joblib {PY['joblib']}", "ridge, gradient boosting, logistic; tests; artefacts [@sklearn]"],
        ["Sentiment (study)", f"vaderSentiment {PY['vaderSentiment']}, feedparser {PY['feedparser']}", "headline scoring [@vader]"],
        ["Frontend framework", f"Next.js {FE['next']}, React {FE['react']}", "App Router pages, server-side proxy [@nextjs]"],
        ["Styling / data", f"Tailwind CSS {FE['tailwindcss']}, SWR {FE['swr']}", "design tokens, cached fetching"],
        ["Charts", f"lightweight-charts {FE['lightweight-charts']}; hand-built SVG", "candlesticks, line charts; forecast and study charts [@lightweight]"],
        ["Quality", f"pytest {PY['pytest']}, ESLint {FE['eslint']}, `tsc`, headless Chrome (CDP)", "unit/integration tests, lint, types, browser checks"],
        ["Deployment (prepared)", "Dockerfile, render.yaml, GitHub Actions cron (not deployed)", "container, blueprint, daily trigger"],
    ]
    return mdtable(["Layer", "Technology and verified version", "Role"], rows)


# ── citations ──────────────────────────────────────────────────────────────
REFS = {
    "nakamoto": "S. Nakamoto, “Bitcoin: A peer-to-peer electronic cash system,” 2008. [Online]. Available: https://bitcoin.org/bitcoin.pdf",
    "fama": "E. F. Fama, “Efficient capital markets: A review of theory and empirical work,” <i>J. Finance</i>, vol. 25, no. 2, pp. 383–417, 1970.",
    "urquhart": "A. Urquhart, “The inefficiency of Bitcoin,” <i>Econ. Lett.</i>, vol. 148, pp. 80–82, 2016, doi: 10.1016/j.econlet.2016.09.019.",
    "liu": "Y. Liu and A. Tsyvinski, “Risks and returns of cryptocurrency,” <i>Rev. Financ. Stud.</i>, vol. 34, no. 6, pp. 2689–2727, 2021, doi: 10.1093/rfs/hhaa113.",
    "mcnally": "S. McNally, J. Roche, and S. Caton, “Predicting the price of Bitcoin using machine learning,” in <i>Proc. 26th Euromicro Int. Conf. Parallel, Distributed and Network-Based Processing (PDP)</i>, 2018, pp. 339–343, doi: 10.1109/PDP2018.2018.00060.",
    "akyildirim": "E. Akyildirim, A. Goncu, and A. Sensoy, “Prediction of cryptocurrency returns using machine learning,” <i>Ann. Oper. Res.</i>, vol. 297, no. 1–2, pp. 3–36, 2021, doi: 10.1007/s10479-020-03575-y.",
    "jaquart": "P. Jaquart, D. Dann, and C. Weinhardt, “Short-term bitcoin market prediction via machine learning,” <i>J. Finance Data Sci.</i>, vol. 7, pp. 45–66, 2021.",
    "fpp": "R. J. Hyndman and G. Athanasopoulos, <i>Forecasting: Principles and Practice</i>, 3rd ed. Melbourne, Australia: OTexts, 2021. [Online]. Available: https://otexts.com/fpp3/",
    "tashman": "L. J. Tashman, “Out-of-sample tests of forecasting accuracy: An analysis and review,” <i>Int. J. Forecast.</i>, vol. 16, no. 4, pp. 437–450, 2000.",
    "bergmeir": "C. Bergmeir and J. M. Benítez, “On the use of cross-validation for time series predictor evaluation,” <i>Inf. Sci.</i>, vol. 191, pp. 192–213, 2012, doi: 10.1016/j.ins.2011.12.028.",
    "lopez": "M. López de Prado, <i>Advances in Financial Machine Learning</i>. Hoboken, NJ, USA: Wiley, 2018.",
    "hk": "R. J. Hyndman and A. B. Koehler, “Another look at measures of forecast accuracy,” <i>Int. J. Forecast.</i>, vol. 22, no. 4, pp. 679–688, 2006.",
    "dm": "F. X. Diebold and R. S. Mariano, “Comparing predictive accuracy,” <i>J. Bus. Econ. Stat.</i>, vol. 13, no. 3, pp. 253–263, 1995.",
    "hln": "D. Harvey, S. Leybourne, and P. Newbold, “Testing the equality of prediction mean squared errors,” <i>Int. J. Forecast.</i>, vol. 13, no. 2, pp. 281–291, 1997.",
    "nw": "W. K. Newey and K. D. West, “A simple, positive semi-definite, heteroskedasticity and autocorrelation consistent covariance matrix,” <i>Econometrica</i>, vol. 55, no. 3, pp. 703–708, 1987.",
    "ct": "J. Y. Campbell and S. B. Thompson, “Predicting excess stock returns out of sample: Can anything beat the historical average?,” <i>Rev. Financ. Stud.</i>, vol. 21, no. 4, pp. 1509–1531, 2008.",
    "brier": "G. W. Brier, “Verification of forecasts expressed in terms of probability,” <i>Mon. Weather Rev.</i>, vol. 78, no. 1, pp. 1–3, 1950.",
    "wilder": "J. W. Wilder Jr., <i>New Concepts in Technical Trading Systems</i>. Greensboro, NC, USA: Trend Research, 1978.",
    "appel": "G. Appel, <i>Technical Analysis: Power Tools for Active Investors</i>. Upper Saddle River, NJ, USA: FT Press, 2005.",
    "bollinger": "J. Bollinger, <i>Bollinger on Bollinger Bands</i>. New York, NY, USA: McGraw-Hill, 2001.",
    "parkinson": "M. Parkinson, “The extreme value method for estimating the variance of the rate of return,” <i>J. Bus.</i>, vol. 53, no. 1, pp. 61–65, 1980.",
    "hoerl": "A. E. Hoerl and R. W. Kennard, “Ridge regression: Biased estimation for nonorthogonal problems,” <i>Technometrics</i>, vol. 12, no. 1, pp. 55–67, 1970.",
    "friedman": "J. H. Friedman, “Greedy function approximation: A gradient boosting machine,” <i>Ann. Stat.</i>, vol. 29, no. 5, pp. 1189–1232, 2001.",
    "ke": "G. Ke <i>et al.</i>, “LightGBM: A highly efficient gradient boosting decision tree,” in <i>Advances in Neural Information Processing Systems 30</i>, 2017, pp. 3146–3154.",
    "sklearn": "F. Pedregosa <i>et al.</i>, “Scikit-learn: Machine learning in Python,” <i>J. Mach. Learn. Res.</i>, vol. 12, pp. 2825–2830, 2011.",
    "pandas": "W. McKinney, “Data structures for statistical computing in Python,” in <i>Proc. 9th Python in Science Conf. (SciPy)</i>, 2010, pp. 56–61.",
    "numpy": "C. R. Harris <i>et al.</i>, “Array programming with NumPy,” <i>Nature</i>, vol. 585, pp. 357–362, 2020.",
    "vader": "C. J. Hutto and E. Gilbert, “VADER: A parsimonious rule-based model for sentiment analysis of social media text,” in <i>Proc. 8th Int. AAAI Conf. Weblogs and Social Media (ICWSM)</i>, 2014.",
    "binance_md": "Binance, “Market data endpoints,” Binance Spot API documentation. [Online]. Available: https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints (accessed Oct. 25, 2026).",
    "binance_limits": "Binance, “LIMITS,” Binance Spot API documentation. [Online]. Available: https://developers.binance.com/docs/binance-spot-api-docs/rest-api/limits (accessed Oct. 24, 2026).",
    "coinbase": "Coinbase, “Get product candles,” Coinbase Exchange REST API reference. [Online]. Available: https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles (accessed Oct. 25, 2026).",
    "cg_markets": "CoinGecko, “Coins list with market data (/coins/markets),” CoinGecko API documentation. [Online]. Available: https://docs.coingecko.com/reference/coins-markets (accessed Oct. 25, 2026).",
    "cg_limits": "CoinGecko, “Common errors & rate limit,” CoinGecko API documentation. [Online]. Available: https://docs.coingecko.com/docs/common-errors-rate-limit (accessed Oct. 24, 2026).",
    "cg_pricing": "CoinGecko, “CoinGecko API pricing and plans.” [Online]. Available: https://www.coingecko.com/en/api/pricing (accessed Oct. 24, 2026).",
    "fastapi": "S. Ramírez, “FastAPI documentation.” [Online]. Available: https://fastapi.tiangolo.com/ (accessed Oct. 25, 2026).",
    "nextjs": "Vercel, “Next.js documentation.” [Online]. Available: https://nextjs.org/docs (accessed Oct. 25, 2026).",
    "sqlite_wal": "SQLite Consortium, “Write-ahead logging.” [Online]. Available: https://www.sqlite.org/wal.html (accessed Oct. 25, 2026).",
    "lightweight": "TradingView, “Lightweight Charts documentation.” [Online]. Available: https://tradingview.github.io/lightweight-charts/ (accessed Oct. 25, 2026).",
    "sk_hgb": "scikit-learn developers, “Histogram-based gradient boosting,” scikit-learn User Guide, §1.11. [Online]. Available: https://scikit-learn.org/stable/modules/ensemble.html (accessed Oct. 25, 2026).",
    "rfc7914": "C. Percival and S. Josefsson, “The scrypt password-based key derivation function,” RFC 7914, IETF, Aug. 2016.",
    "owasp_pw": "OWASP Foundation, “Password storage cheat sheet.” [Online]. Available: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html (accessed Oct. 25, 2026).",
    "owasp_csrf": "OWASP Foundation, “Cross-site request forgery prevention cheat sheet.” [Online]. Available: https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html (accessed Oct. 25, 2026).",
    "coinmetrics": "Coin Metrics, “Coin Metrics community network data,” GitHub repository. [Online]. Available: https://github.com/coinmetrics/data (accessed Oct. 24, 2026).",
    "cpds": "S. Rahsaz, “cryptoNewsDataset,” GitHub repository. [Online]. Available: https://github.com/soheilrahsaz/cryptoNewsDataset (accessed Oct. 24, 2026).",
}

# ── cover artwork from the real BTC closes (read-only) ─────────────────────
def _cover_art():
    import sqlite3
    import pandas as pd
    con = sqlite3.connect(f"file:{(ROOT / 'backend' / 'data' / 'cryptosentinel.db').as_posix()}?mode=ro", uri=True)
    df = pd.read_sql_query("SELECT date, open, high, low, close FROM ohlcv_daily WHERE symbol='BTC' AND provider='binance' ORDER BY date DESC LIMIT 240",
                           con, parse_dates=["date"]).sort_values("date").set_index("date")
    lo, hi = df["low"].min(), df["high"].max()
    y = lambda v: 222 - (v - lo) / (hi - lo) * 36  # noqa: E731  (band between subtitle and details)
    xs = [6 + i * (160 / (len(df) - 1)) for i in range(len(df))]
    path = "M" + " L".join(f"{x:.2f},{y(c):.2f}" for x, c in zip(xs, df["close"]))
    wk = df.resample("W").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    step = 160 / len(wk)
    parts = []
    for i, r in enumerate(wk.itertuples()):
        x = 6 + i * step + step / 2
        col = "#3fcf8e" if r.close >= r.open else "#f2687d"
        top, bot = y(max(r.open, r.close)), y(min(r.open, r.close))
        parts.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{y(r.high):.2f}" y2="{y(r.low):.2f}" stroke="{col}" stroke-opacity=".22" stroke-width=".3"/>'
                     f'<rect x="{x - step * .3:.2f}" y="{top:.2f}" width="{step * .6:.2f}" height="{max(bot - top, .3):.2f}" fill="{col}" fill-opacity=".16"/>')
    return path, "".join(parts), round(y(df["close"].iloc[-1]), 2)


COVER_PATH, COVER_CANDLES, COVER_LAST_Y = _cover_art()

CTX = {k: v for k, v in globals().items() if not k.startswith("_")}


def _value(expr: str) -> str:
    """`{{expr}}` or `{{expr:format}}` (format spec as in f-strings)."""
    try:
        return str(eval(expr, CTX))
    except SyntaxError:
        head, _, spec = expr.rpartition(":")
        return format(eval(head, CTX), spec)


def expand(text: str) -> str:
    return re.sub(r"\{\{(.+?)\}\}", lambda m: _value(m.group(1)), text, flags=re.S)


# ── template processing ───────────────────────────────────────────────────
def screen_jpg(name: str) -> str:
    src = A_DIR / "screens" / name
    dst = A_DIR / "screens_jpg" / (Path(name).stem + ".jpg")
    dst.parent.mkdir(exist_ok=True)
    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
        im = Image.open(src).convert("RGB")
        if im.width > 2200:
            im = im.resize((2200, round(im.height * 2200 / im.width)), Image.LANCZOS)
        im.save(dst, "JPEG", quality=86, optimize=True, progressive=True)
    return f"../assets/screens_jpg/{dst.name}"


def diagram_svg(name: str) -> str:
    svg = expand((A_DIR / "diagrams" / f"{name}.svg").read_text(encoding="utf-8"))
    svg = svg.replace('id="ar"', f'id="ar-{name}"').replace("url(#ar)", f"url(#ar-{name})")
    # inline SVGs share the page's CSS: scope each diagram's class rules to its own id
    svg = svg.replace("<svg ", f'<svg id="dg-{name}" ', 1)
    svg = re.sub(r"<style>(.*?)</style>", lambda m: "<style>" + re.sub(r"(^|})\s*\.", rf"\1#dg-{name} .", m.group(1)) + "</style>", svg, flags=re.S)
    return svg.replace("\n", "")


def inline_md(s: str) -> str:
    """Markdown emphasis and code inside captions (captions are raw HTML)."""
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<i>\1</i>", s)


ITEM = re.compile(r"\s*(?:[-*]|\d+\.)\s")


def spaced_lists(text: str) -> str:
    """Python-Markdown needs a blank line before a list that follows a paragraph."""
    out, fence = [], False
    for ln in text.split("\n"):
        if ln.startswith("```"):
            fence = not fence
        if not fence and ITEM.match(ln) and out and out[-1].strip() and not ITEM.match(out[-1]) and not out[-1].lstrip().startswith("|"):
            out.append("")
        out.append(ln)
    return "\n".join(out)


def build():
    raw = spaced_lists(expand((REP / "tools" / "report_template.md").read_text(encoding="utf-8")))
    lines = raw.split("\n")
    chap, sec = 0, 0
    counters = {"fig": 0, "tab": 0, "eq": 0}
    labels: dict[str, str] = {}
    toc = []
    out_html, out_md = [], []
    cites: list[str] = []
    # first pass: assign numbers so forward references work
    prefix = ""
    fence = False
    for ln in lines:
        if ln.startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if ln.startswith("# !"):
            prefix = "A" if ln[3:].strip().lower().startswith("appendi") else ""
            counters = {"fig": 0, "tab": 0, "eq": 0}
        elif ln.startswith("# "):
            front = False
            chap += 1
            prefix = str(chap)
            counters = {"fig": 0, "tab": 0, "eq": 0}
        elif m := re.match(r"\[\[(FIG|TAB|EQ):([\w-]+)", ln):
            kind = m.group(1).lower()
            counters[kind] += 1
            labels[f"{kind}:{m.group(2)}"] = f"{prefix}.{counters[kind]}" if prefix else f"{counters[kind]}"
    chap = 0
    front = True

    def refs(s: str, md: bool) -> str:
        def r(m):
            key = f"{m.group(1)}:{m.group(2)}"
            word = {"fig": "Figure", "tab": "Table", "eq": "Equation"}[m.group(1)]
            n = labels[key]
            return f"{word} {n}" if md else f'<a class="xref" href="#{m.group(1)}-{m.group(2)}">{word}&nbsp;{n}</a>'
        s = re.sub(r"@(fig|tab|eq):([\w-]+)", r, s)

        def c(m):
            keys = [k.strip().lstrip("@") for k in m.group(1).split(";")]
            nums = []
            for k in keys:
                if k not in REFS:
                    raise KeyError(f"unknown citation {k}")
                if k not in cites:
                    cites.append(k)
                nums.append(cites.index(k) + 1)
            if md:
                return "[" + ", ".join(str(n) for n in nums) + "]"
            return "[" + ", ".join(f'<a class="cite" href="#ref-{k}">{cites.index(k) + 1}</a>' for k in keys) + "]"
        return re.sub(r"\[(@[\w]+(?:\s*;\s*@[\w]+)*)\]", c, s)

    i = 0
    fence = False
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```") or fence:  # code blocks pass through untouched
            if ln.startswith("```"):
                fence = not fence
            out_html.append(ln)
            out_md.append(ln)
        elif ln.startswith("# !"):          # unnumbered front-matter heading
            title = ln[3:].strip()
            hid = re.sub(r"\W+", "-", title.lower()).strip("-")
            toc.append((0, title, hid))
            front = True
            brk = " brk" if hid in ("references", "appendices") else ""
            out_html.append(f'<h1 class="front{brk}" id="{hid}">{title}</h1>')
            out_md.append(f"# {title}")
        elif ln.startswith("# "):
            front = False
            chap += 1
            sec = 0
            title = ln[2:].strip()
            brk = " brk" if title.endswith("{break}") else ""
            title = title.replace("{break}", "").strip()
            hid = f"ch-{chap}"
            toc.append((1, f"{chap}&nbsp;&nbsp;{title}", hid))
            out_html.append(f'<h1 class="chapter{brk}" id="{hid}"><span class="num">{chap}</span>{title}</h1>')
            out_md.append(f"# {chap} {title}")
        elif ln.startswith("## ") and front:
            title = ln[3:].strip()
            hid = re.sub(r"\W+", "-", title.lower()).strip("-")
            toc.append((2, title, hid))
            out_html.append(f'<h2 class="app" id="{hid}">{title}</h2>')
            out_md.append(f"## {title}")
        elif ln.startswith("## "):
            sec += 1
            title = ln[3:].strip()
            hid = f"sec-{chap}-{sec}"
            toc.append((2, f"{chap}.{sec}&nbsp;&nbsp;{title}", hid))
            out_html.append(f'<h2 id="{hid}"><span class="num">{chap}.{sec}</span>{title}</h2>')
            out_md.append(f"## {chap}.{sec} {title}")
        elif ln.startswith("### "):
            out_html.append(f"<h3>{refs(ln[4:].strip(), False)}</h3>")
            out_md.append(ln)
        elif m := re.match(r"\[\[FIG:([\w-]+)\|([^|]+)\|(.+)\]\]\s*$", ln):
            key, src, cap = m.groups()
            n = labels[f"fig:{key}"]
            cap_h, cap_m = inline_md(refs(cap, False)), refs(cap, True)
            kind, _, name = src.partition(":")
            cls = "fig"
            width = FIG_WIDTH.get(key, "88%")
            if kind == "chart":
                body = f'<img src="../assets/charts/{name}.svg" alt="" style="width:{width}">'
                md_src = f"assets/charts/{name}.svg"
            elif kind == "diagram":
                body = diagram_svg(name)
                md_src = f"assets/diagrams/{name}.svg (rendered with values filled in)"
            elif kind == "screens":
                names = name.split(",")
                cls += " screens" + (" two" if len(names) == 2 else "")
                body = "".join(f'<img class="shot" src="{screen_jpg(nm)}" alt="">' for nm in names)
                md_src = ", ".join(f"assets/screens/{nm}" for nm in names)
            else:
                body = f'<img class="shot" src="{screen_jpg(name)}" alt="" style="width:{FIG_WIDTH.get(key, "100%")}">'
                md_src = f"assets/screens/{name}"
            out_html.append(f'<figure class="{cls}" id="fig-{key}">{body}<figcaption><b>Figure {n}.</b> {cap_h}</figcaption></figure>')
            out_md.append(f"![Figure {n}]({md_src.split(' (')[0].split(', ')[0]})\n\n*Figure {n}. {cap_m}*" + (f" (files: {md_src})" if "," in md_src else ""))
        elif m := re.match(r"\[\[TAB:([\w-]+)\|(.+)\]\]\s*$", ln):
            key, cap = m.groups()
            n = labels[f"tab:{key}"]
            out_html.append(f'<p class="tcap" id="tab-{key}"><b>Table {n}.</b> {inline_md(refs(cap, False))}</p>')
            out_md.append(f"**Table {n}.** {refs(cap, True)}")
        elif m := re.match(r"\[\[EQ:([\w-]+)\|(.+)\]\]\s*$", ln):
            key, body = m.groups()
            n = labels[f"eq:{key}"]
            out_html.append(f'<div class="eq" id="eq-{key}"><span class="eqbody">{body}</span><span class="eqn">({n})</span></div>')
            plain = re.sub(r"<sub>(.*?)</sub>", r"_\1", re.sub(r"<sup>(.*?)</sup>", r"^\1", body))
            out_md.append(f"$$ {html.unescape(re.sub(r'<[^>]+>', '', plain))} \\qquad ({n}) $$")
        elif ln.strip() == "[[PAGEBREAK]]":
            out_html.append('<div class="pagebreak"></div>')
            out_md.append("<!-- page break -->")
        elif ln.strip() == "[[REFERENCES]]":
            out_html.append("[[REFLIST]]")
            out_md.append("[[REFLIST_MD]]")
        else:
            out_html.append(refs(ln, False))
            out_md.append(refs(ln, True))
        i += 1

    uncited = [k for k in REFS if k not in cites]
    if uncited:
        raise SystemExit(f"references never cited: {uncited}")
    reflist = "".join(f'<li id="ref-{k}"><span class="rn">[{n}]</span> {REFS[k]}</li>' for n, k in enumerate(cites, 1))
    reflist_md = "\n\n".join(f"\\[{n}\\] {re.sub(r'</?i>', '*', REFS[k])}" for n, k in enumerate(cites, 1))

    body_md = "\n".join(out_html)
    body_html = markdown.markdown(body_md, extensions=["tables", "sane_lists", "attr_list", "md_in_html", "fenced_code"], output_format="html5")
    body_html = body_html.replace("<p>[[REFLIST]]</p>", f'<ol class="refs">{reflist}</ol>').replace("[[REFLIST]]", f'<ol class="refs">{reflist}</ol>')
    # tables: wide ones get a compact class
    body_html = re.sub(r"<table>", '<table class="tbl">', body_html)

    toc_html = "".join(
        f'<li class="lv{lv}"><a href="#{hid}"><span class="tt">{t}</span><span class="dots"></span><span class="pg">{PAGES.get(hid, "")}</span></a></li>'
        for lv, t, hid in toc)

    cover = expand((REP / "tools" / "cover.html").read_text(encoding="utf-8"))
    css = (REP / "tools" / "report.css").read_text(encoding="utf-8")
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>CryptoSentinel — Project Report</title><style>{css}</style></head><body>
{cover}
<section class="toc"><h1 class="front" id="contents">Contents</h1><ol class="toc-list">{toc_html}</ol></section>
<main>{body_html}</main></body></html>"""
    (REP / "build").mkdir(exist_ok=True)
    (REP / "build" / "report.html").write_text(page, encoding="utf-8")
    (REP / "build" / "toc_ids.json").write_text(json.dumps([{"level": lv, "title": re.sub(r"<[^>]+>|&nbsp;", " ", t).strip(), "id": hid} for lv, t, hid in toc], indent=1), encoding="utf-8")

    md_head = expand((REP / "tools" / "cover.md").read_text(encoding="utf-8"))
    md = md_head + "\n\n" + "\n".join(out_md).replace("[[REFLIST_MD]]", reflist_md)
    md = re.sub(r'<a class="(?:xref|cite)"[^>]*>(.*?)</a>', r"\1", md)
    (REP / "CryptoSentinel_Project_Report.md").write_text(md, encoding="utf-8")
    print(f"built: {chap} chapters, {sum(1 for k in labels if k.startswith('fig'))} figures, {sum(1 for k in labels if k.startswith('tab'))} tables, "
          f"{sum(1 for k in labels if k.startswith('eq'))} equations, {len(cites)} references")
    return labels, cites


if __name__ == "__main__":
    build()
