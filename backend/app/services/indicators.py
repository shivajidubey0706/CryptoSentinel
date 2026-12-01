"""Technical indicators and risk measures from stored daily candles.

All functions are causal: the value on day t uses closes up to and including
day t only, so the same code feeds the charts and the price-model features.
Crypto trades every day, so annualisation uses 365 days.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

ANN = 365


def sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n, min_periods=n).mean()


def ema(close: pd.Series, n: int) -> pd.Series:
    return close.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI (0–100)."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std()
    return pd.DataFrame({"bb_mid": mid, "bb_upper": mid + k * sd, "bb_lower": mid - k * sd})


def realized_vol(close: pd.Series, n: int = 30) -> pd.Series:
    """Annualised standard deviation of daily log returns over n days."""
    return np.log(close).diff().rolling(n, min_periods=max(5, int(n * 0.8))).std() * math.sqrt(ANN)


def drawdown(close: pd.Series) -> pd.Series:
    return close / close.cummax() - 1


def indicator_frame(df: pd.DataFrame) -> pd.DataFrame:
    close = df["close"].astype(float)
    out = pd.DataFrame(index=df.index)
    out["sma_20"], out["sma_50"], out["sma_200"] = sma(close, 20), sma(close, 50), sma(close, 200)
    out["ema_12"], out["ema_26"] = ema(close, 12), ema(close, 26)
    out["rsi_14"] = rsi(close)
    out = out.join(macd(close)).join(bollinger(close))
    out["vol_30_ann"] = realized_vol(close, 30)
    out["drawdown"] = drawdown(close)
    return out


def _clean(v) -> float | None:
    return None if v is None or not np.isfinite(v) else float(v)


def risk_summary(df: pd.DataFrame, btc_close: pd.Series | None = None, lookback: int = 365) -> dict:
    """Backward-looking risk measures. None of these predict future losses;
    they describe what has happened in the stored history."""
    close = df["close"].astype(float).dropna()
    if len(close) < 31:
        return {"available": False, "reason": "fewer than 31 daily closes"}
    r = np.log(close).diff().dropna()
    simple = close.pct_change().dropna()
    recent = simple.tail(lookback)
    dd = drawdown(close)
    trough = dd.idxmin()
    peak = close.loc[:trough].idxmax()
    q05 = float(np.quantile(recent, 0.05))
    out = {
        "available": True,
        "as_of": close.index[-1].strftime("%Y-%m-%d"),
        "history_start": close.index[0].strftime("%Y-%m-%d"),
        "lookback_days": int(len(recent)),
        "vol_30d_ann": _clean(r.tail(30).std() * math.sqrt(ANN)),
        "vol_365d_ann": _clean(r.tail(365).std() * math.sqrt(ANN)) if len(r) >= 200 else None,
        "max_drawdown": _clean(dd.min()),
        "max_drawdown_peak": peak.strftime("%Y-%m-%d"),
        "max_drawdown_trough": trough.strftime("%Y-%m-%d"),
        "current_drawdown": _clean(dd.iloc[-1]),
        "var_95_1d": _clean(-q05),
        "cvar_95_1d": _clean(-recent[recent <= q05].mean()),
        "best_day": {"date": simple.idxmax().strftime("%Y-%m-%d"), "return": _clean(simple.max())},
        "worst_day": {"date": simple.idxmin().strftime("%Y-%m-%d"), "return": _clean(simple.min())},
        "notes": {
            "var": "Historical 1-day 95% Value-at-Risk: the loss exceeded on 5% of days in the lookback window.",
            "cvar": "Average loss on those worst 5% of days.",
            "vol": "Annualised with 365 days (crypto trades every day).",
        },
    }
    if btc_close is not None:
        b = btc_close.astype(float).pct_change()
        both = pd.concat([simple, b], axis=1, keys=["a", "b"], sort=True).dropna().tail(lookback)
        if len(both) >= 60 and both["b"].var() > 0:
            out["beta_to_btc"] = _clean(both["a"].cov(both["b"]) / both["b"].var())
            out["corr_to_btc"] = _clean(both["a"].corr(both["b"]))
    scenarios = []
    last = float(close.iloc[-1])
    for days in (1, 7, 30):
        window = close.pct_change(days).dropna()
        if len(window) < 30:
            continue
        worst_end = window.idxmin()
        scenarios.append({
            "horizon_days": days,
            "worst_return": _clean(window.min()), "worst_window_end": worst_end.strftime("%Y-%m-%d"),
            "p05_return": _clean(np.quantile(window, 0.05)),
            "price_if_worst_repeats": _clean(last * (1 + window.min())),
            "price_if_p05": _clean(last * (1 + np.quantile(window, 0.05))),
        })
    out["scenarios"] = scenarios
    out["scenario_note"] = "Historical replay: what the latest close would become if a past move of that size happened again. Not a forecast."
    return out


def market_summary(df: pd.DataFrame, ind: pd.DataFrame) -> dict:
    """Plain-language, descriptive summary of recent behaviour. It reports
    what happened and where indicators sit; it makes no directional call."""
    close = df["close"].astype(float)
    valid = close.dropna()
    if len(valid) < 31:
        return {"available": False}
    last_day = valid.index[-1]
    i = ind.loc[last_day]
    ch = {d: _clean(valid.iloc[-1] / valid.iloc[-1 - d] - 1) for d in (1, 7, 30) if len(valid) > d}
    vol_now = _clean(i["vol_30_ann"])
    vol_hist = ind["vol_30_ann"].dropna()
    vol_pct = _clean((vol_hist < vol_now).mean()) if vol_now is not None and len(vol_hist) else None
    qv = df["quote_volume"].astype(float)
    vol_ratio = _clean(qv.loc[last_day] / qv.loc[:last_day].iloc[-31:-1].mean()) if qv.notna().sum() > 31 else None
    facts = []
    if ch.get(7) is not None:
        facts.append(f"{'Up' if ch[7] >= 0 else 'Down'} {abs(ch[7]) * 100:.1f}% over the last 7 days and "
                     f"{'up' if (ch.get(30) or 0) >= 0 else 'down'} {abs(ch.get(30) or 0) * 100:.1f}% over 30 days.")
    if vol_now is not None and vol_pct is not None:
        facts.append(f"30-day realised volatility is {vol_now * 100:.0f}% annualised, higher than on {vol_pct * 100:.0f}% of past days.")
    if np.isfinite(i.get("rsi_14", np.nan)):
        zone = "above 70 (often read as overbought)" if i["rsi_14"] > 70 else "below 30 (often read as oversold)" if i["rsi_14"] < 30 else "between 30 and 70"
        facts.append(f"RSI(14) is {i['rsi_14']:.0f}, {zone}.")
    if np.isfinite(i.get("sma_200", np.nan)):
        facts.append(f"The close is {'above' if valid.iloc[-1] > i['sma_200'] else 'below'} its 200-day average ({(valid.iloc[-1] / i['sma_200'] - 1) * 100:+.1f}%).")
    if vol_ratio is not None:
        facts.append(f"Exchange volume on the last day was {vol_ratio:.2f}× its 30-day average.")
    return {
        "available": True, "as_of": last_day.strftime("%Y-%m-%d"), "changes": ch,
        "vol_30d_ann": vol_now, "vol_percentile": vol_pct, "rsi_14": _clean(i.get("rsi_14")),
        "volume_vs_30d": vol_ratio, "facts": facts,
        "note": "Descriptive only. Indicator readings such as 'overbought' are conventions, not reliable predictions.",
    }
