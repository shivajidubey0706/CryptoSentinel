"""JSON helpers: NaN/inf become null, numpy scalars become Python numbers."""

from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi import HTTPException

from app.coins import COIN_REGISTRY
from app.config import settings


def clean(v):
    if v is None:
        return None
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if v is pd.NaT:
        return None
    return v


def records(df: pd.DataFrame) -> list[dict]:
    return [{k: clean(v) for k, v in row.items()} for row in df.to_dict("records")]


def coin_symbol(symbol: str) -> str:
    s = (symbol or "").upper().strip()
    if s not in COIN_REGISTRY or s not in settings.coins:
        raise HTTPException(404, f"Unknown coin '{symbol[:20]}'. Supported: {', '.join(settings.coins)}")
    return s
