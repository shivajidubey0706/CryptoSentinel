"""Central configuration. Everything tunable comes from environment variables
(see backend/.env.example) so no secret or path is hard-coded in the code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

from app.coins import configured_coins  # noqa: E402  (reads COINS after .env is loaded)


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_bool(name: str, default: bool) -> bool:
    return _env(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in _env(name, default).split(",") if item.strip()]


@dataclass(frozen=True)
class Asset:
    symbol: str
    name: str
    coingecko_id: str
    binance_symbol: str
    # Whole-word patterns used to tag text that arrives without coin tags
    # (RSS headlines, Reddit posts). Kept deliberately narrow: "sol" is too
    # common a word, so Solana needs its name, $SOL or the upper-case ticker.
    keywords: tuple[str, ...] = field(default_factory=tuple)


ASSET_REGISTRY: dict[str, Asset] = {
    "BTC": Asset("BTC", "Bitcoin", "bitcoin", "BTCUSDT", ("bitcoin", "btc", r"\$btc", "satoshi", "sats")),
    "ETH": Asset("ETH", "Ethereum", "ethereum", "ETHUSDT", ("ethereum", "eth", r"\$eth", "ether", "vitalik")),
    "SOL": Asset("SOL", "Solana", "solana", "SOLUSDT", ("solana", r"\$sol", "(?-i:SOL)")),
}


@dataclass(frozen=True)
class Settings:
    database_path: Path
    database_url: str = field(repr=False)  # PostgreSQL (Neon), the permanent store; "" = everything in database_path. Secret
    data_mode: str  # "live" (default: keep the study current) or "sample" (offline: stored data only)
    assets: tuple[str, ...]
    market_providers: tuple[str, ...]
    news_sources: tuple[str, ...]
    sentiment_engine: str  # auto | vader | vader_crypto | crypto_lr | finbert
    coingecko_api_key: str
    cryptopanic_api_key: str
    reddit_client_id: str
    reddit_client_secret: str
    reddit_subreddits: tuple[str, ...]
    rss_feeds: tuple[str, ...]
    gdelt_domains: tuple[str, ...]        # news sites searched in the GDELT archive
    news_ttl_seconds: int                 # collect news again when the last success is older than this
    http_timeout: float
    http_retries: int
    cors_origins: tuple[str, ...]
    # Research design (all dates are UTC calendar days, inclusive)
    study_start: str
    validation_end: str
    sentiment_label_cutoff: str
    min_train_days: int
    refit_every: int
    random_seed: int
    # ── Market platform (coins table, coin pages, price models) ──
    coins: tuple[str, ...]
    ohlcv_providers: tuple[str, ...]      # tried in order per coin: binance, coinbase
    backfill_start: str                   # earliest UTC day requested in a backfill
    quote_ttl_seconds: int                # exchange ticker considered fresh for this long
    snapshot_ttl_seconds: int             # CoinGecko market snapshot considered fresh for this long
    stale_after_seconds: int              # older than this → flagged stale in the UI
    snapshot_retention_days: int
    # ── Scheduler ──
    scheduler_enabled: bool
    auto_catch_up: bool                   # run an overdue daily refresh at start-up / when a page is viewed
    daily_refresh_utc: str                # HH:MM, after the UTC day closes
    weekly_train_weekday: int             # 0=Mon … 6=Sun, -1 disables scheduled training
    # ── Price models ──
    pm_horizons: tuple[int, ...]
    pm_min_train_days: int
    pm_test_days: int
    pm_refit_every: int
    fee_bps: float                        # per side, for research backtests
    slippage_bps: float                   # per side
    # ── Security / auth ──
    job_token: str
    trust_proxy_headers: bool
    proxy_shared_secret: str              # if set, X-Forwarded-For is trusted only with this X-Proxy-Secret
    session_days: int
    cookie_secure: bool
    scrypt_n: int
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    public_site_url: str
    dev_log_reset_links: bool
    # ── Ask AI assistant (server-side only; keys never reach the browser) ──
    ai_provider: str                      # anthropic | openai | "" (auto: whichever key is set)
    anthropic_api_key: str
    openai_api_key: str
    openai_base_url: str                  # any OpenAI-compatible Chat Completions endpoint
    ai_model: str                         # "" → provider default (anthropic only; OpenAI needs AI_MODEL)
    ai_effort: str                        # Anthropic output_config.effort: low | medium | high | xhigh | max
    ai_max_tokens: int                    # includes thinking tokens on current Claude models
    ai_env_file: Path | None              # re-read for AI_* changes without a restart (None disables)
    ai_timeout_seconds: float


def _resolve(path: str) -> Path:
    """Relative paths are taken from the backend folder, not the shell's cwd."""
    p = Path(path)
    return p if p.is_absolute() else BACKEND_DIR / p


def load_settings() -> Settings:
    default_db = BACKEND_DIR / "data" / "cryptosentinel.db"
    return Settings(
        database_path=_resolve(_env("DATABASE_PATH", str(default_db))),
        database_url=_env("DATABASE_URL", ""),
        data_mode=_env("DATA_MODE", "live").lower(),
        assets=tuple(s.upper() for s in _env_list("ASSETS", "BTC,ETH,SOL") if s.upper() in ASSET_REGISTRY),
        market_providers=tuple(_env_list("MARKET_PROVIDERS", "coingecko,binance")),
        news_sources=tuple(_env_list("NEWS_SOURCES", "rss,gdelt")),
        sentiment_engine=_env("SENTIMENT_ENGINE", "auto").lower(),
        coingecko_api_key=_env("COINGECKO_API_KEY", ""),
        cryptopanic_api_key=_env("CRYPTOPANIC_API_KEY", ""),
        reddit_client_id=_env("REDDIT_CLIENT_ID", ""),
        reddit_client_secret=_env("REDDIT_CLIENT_SECRET", ""),
        reddit_subreddits=tuple(_env_list("REDDIT_SUBREDDITS", "Bitcoin,ethereum,solana,CryptoCurrency")),
        rss_feeds=tuple(
            _env_list(
                "RSS_FEEDS",
                "https://www.coindesk.com/arc/outboundfeeds/rss/,"
                "https://cointelegraph.com/rss,"
                "https://decrypt.co/feed,"
                "https://bitcoinmagazine.com/.rss/full/,"
                "https://www.theblock.co/rss.xml,"
                "https://cryptoslate.com/feed/,"
                "https://www.newsbtc.com/feed/,"
                "https://bitcoinist.com/feed/,"
                "https://u.today/rss,"
                "https://crypto.news/feed/,"
                "https://cointelegraph.com/rss/tag/solana",
            )
        ),
        gdelt_domains=tuple(_env_list("GDELT_DOMAINS", "cointelegraph.com,coindesk.com,newsbtc.com,decrypt.co,u.today,bitcoinist.com")),
        news_ttl_seconds=int(_env("NEWS_TTL_SECONDS", "10800")),
        http_timeout=float(_env("HTTP_TIMEOUT_SECONDS", "15")),
        http_retries=int(_env("HTTP_RETRIES", "3")),
        cors_origins=tuple(_env_list("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")),
        study_start=_env("STUDY_START", "2022-01-01"),
        validation_end=_env("VALIDATION_END", "2024-06-30"),
        sentiment_label_cutoff=_env("SENTIMENT_LABEL_CUTOFF", "2021-12-31"),
        min_train_days=int(_env("MIN_TRAIN_DAYS", "365")),
        refit_every=int(_env("REFIT_EVERY_DAYS", "30")),
        random_seed=int(_env("RANDOM_SEED", "42")),
        coins=tuple(configured_coins()),
        ohlcv_providers=tuple(p for p in _env_list("OHLCV_PROVIDERS", "binance,coinbase") if p in {"binance", "coinbase"}),
        backfill_start=_env("BACKFILL_START", "2017-01-01"),
        quote_ttl_seconds=int(_env("QUOTE_TTL_SECONDS", "60")),
        snapshot_ttl_seconds=int(_env("SNAPSHOT_TTL_SECONDS", "300")),
        stale_after_seconds=int(_env("STALE_AFTER_SECONDS", "900")),
        snapshot_retention_days=int(_env("SNAPSHOT_RETENTION_DAYS", "30")),
        scheduler_enabled=_env_bool("SCHEDULER_ENABLED", False),
        auto_catch_up=_env_bool("AUTO_CATCH_UP", True),
        daily_refresh_utc=_env("DAILY_REFRESH_UTC", "00:15"),
        weekly_train_weekday=int(_env("WEEKLY_TRAIN_WEEKDAY", "6")),
        pm_horizons=tuple(int(h) for h in _env_list("PM_HORIZONS", "1,7")),
        pm_min_train_days=int(_env("PM_MIN_TRAIN_DAYS", "365")),
        pm_test_days=int(_env("PM_TEST_DAYS", "365")),
        pm_refit_every=int(_env("PM_REFIT_EVERY_DAYS", "30")),
        fee_bps=float(_env("BACKTEST_FEE_BPS", "10")),
        slippage_bps=float(_env("BACKTEST_SLIPPAGE_BPS", "5")),
        job_token=_env("JOB_TOKEN", ""),
        trust_proxy_headers=_env_bool("TRUST_PROXY_HEADERS", True),
        proxy_shared_secret=_env("PROXY_SHARED_SECRET", ""),
        session_days=int(_env("SESSION_DAYS", "14")),
        cookie_secure=_env_bool("COOKIE_SECURE", False),
        scrypt_n=int(_env("SCRYPT_N", str(2**17))),
        smtp_host=_env("SMTP_HOST", ""),
        smtp_port=int(_env("SMTP_PORT", "587")),
        smtp_user=_env("SMTP_USER", ""),
        smtp_password=_env("SMTP_PASSWORD", ""),
        smtp_from=_env("SMTP_FROM", ""),
        public_site_url=_env("PUBLIC_SITE_URL", "http://localhost:3000").rstrip("/"),
        dev_log_reset_links=_env_bool("DEV_LOG_RESET_LINKS", False),
        ai_provider=_env("AI_PROVIDER", "").lower(),
        anthropic_api_key=_env("ANTHROPIC_API_KEY", ""),
        openai_api_key=_env("OPENAI_API_KEY", ""),
        openai_base_url=_env("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        ai_model=_env("AI_MODEL", ""),
        ai_effort=_env("AI_EFFORT", "medium").lower(),
        ai_max_tokens=int(_env("AI_MAX_TOKENS", "16000")),
        ai_env_file=BACKEND_DIR / ".env",
        ai_timeout_seconds=float(_env("AI_TIMEOUT_SECONDS", "60")),
    )


settings = load_settings()

SAMPLE_DIR = BACKEND_DIR / "data" / "sample"
SAMPLE_PRICES = SAMPLE_DIR / "prices_daily_coinmetrics.csv"
SAMPLE_NEWS = SAMPLE_DIR / "news_cryptopanic_btc_eth.csv.gz"
HORIZONS = (1, 3)
