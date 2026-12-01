"""Coin universe for the market platform (markets table, coin pages, price
models). Separate from config.ASSET_REGISTRY, which is the narrower set used
by the sentiment research study.

Every identifier below was checked against the providers' own listings on
24 Oct 2026 (CoinGecko /coins/markets, Binance /api/v3/exchangeInfo,
Coinbase Exchange /products). A coin without a Coinbase USD product has
coinbase_product=None and simply skips that fallback.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Coin:
    symbol: str
    name: str
    coingecko_id: str
    binance_symbol: str | None      # spot pair quoted in USDT
    coinbase_product: str | None    # spot pair quoted in USD


COIN_REGISTRY: dict[str, Coin] = {
    c.symbol: c
    for c in [
        Coin("BTC", "Bitcoin", "bitcoin", "BTCUSDT", "BTC-USD"),
        Coin("ETH", "Ethereum", "ethereum", "ETHUSDT", "ETH-USD"),
        Coin("BNB", "BNB", "binancecoin", "BNBUSDT", "BNB-USD"),
        Coin("XRP", "XRP", "ripple", "XRPUSDT", "XRP-USD"),
        Coin("SOL", "Solana", "solana", "SOLUSDT", "SOL-USD"),
        Coin("TRX", "TRON", "tron", "TRXUSDT", None),
        Coin("DOGE", "Dogecoin", "dogecoin", "DOGEUSDT", "DOGE-USD"),
        Coin("ADA", "Cardano", "cardano", "ADAUSDT", "ADA-USD"),
        Coin("LINK", "Chainlink", "chainlink", "LINKUSDT", "LINK-USD"),
        Coin("XLM", "Stellar", "stellar", "XLMUSDT", "XLM-USD"),
        Coin("BCH", "Bitcoin Cash", "bitcoin-cash", "BCHUSDT", "BCH-USD"),
        Coin("LTC", "Litecoin", "litecoin", "LTCUSDT", "LTC-USD"),
        Coin("AVAX", "Avalanche", "avalanche-2", "AVAXUSDT", "AVAX-USD"),
        Coin("DOT", "Polkadot", "polkadot", "DOTUSDT", "DOT-USD"),
        Coin("NEAR", "NEAR Protocol", "near", "NEARUSDT", "NEAR-USD"),
        Coin("UNI", "Uniswap", "uniswap", "UNIUSDT", "UNI-USD"),
        Coin("SUI", "Sui", "sui", "SUIUSDT", "SUI-USD"),
        Coin("ATOM", "Cosmos Hub", "cosmos", "ATOMUSDT", "ATOM-USD"),
    ]
}


def configured_coins() -> list[str]:
    """COINS env var (comma-separated symbols) narrows the universe; unknown
    symbols are ignored. Default: every coin in the registry."""
    raw = os.getenv("COINS", "").strip()
    if not raw:
        return list(COIN_REGISTRY)
    wanted = [s.strip().upper() for s in raw.split(",") if s.strip()]
    return [s for s in wanted if s in COIN_REGISTRY] or list(COIN_REGISTRY)
