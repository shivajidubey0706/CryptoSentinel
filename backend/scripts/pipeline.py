"""Command-line entry point for the research pipeline.

Examples (run from the backend/ folder):
    python scripts/pipeline.py all                 # sample data → forecasts (offline)
    python scripts/pipeline.py all --live          # also fetch live prices + news
    python scripts/pipeline.py init-db
    python scripts/pipeline.py load-sample
    python scripts/pipeline.py refresh-live        # new prices, news, scores and 1/3-day forecasts
    python scripts/pipeline.py backfill-news       # fill days without news from the GDELT archive (slow: rate limited)
    python scripts/pipeline.py train --engine vader
    python scripts/pipeline.py import-text my_headlines.csv
    python scripts/pipeline.py import-prices my_prices.csv
    python scripts/pipeline.py status

Market platform (real exchange / CoinGecko data, price models):
    python scripts/pipeline.py backfill            # resumable daily-candle backfill for every coin
    python scripts/pipeline.py refresh-quotes      # 24 h exchange tickers + CoinGecko snapshot
    python scripts/pipeline.py daily-refresh       # new candles → snapshot → predictions (cron this daily)
    python scripts/pipeline.py train-price-models  # walk-forward evaluation + versioned artefacts
    python scripts/pipeline.py predict             # predictions from the active models only
    python scripts/pipeline.py scheduler           # long-running worker (quotes, daily refresh, weekly training)
    python scripts/pipeline.py data-status
    python scripts/pipeline.py export-seed         # write backend/seed/ from this database (--research: study too)
    python scripts/pipeline.py restore-seed        # fill missing rows and models from backend/seed/
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import database_path, init_db  # noqa: E402
from app.services import market_data, news_ingestion, pipeline  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="CryptoSentinel research pipeline")
    parser.add_argument("command", choices=["all", "init-db", "load-sample", "refresh-live", "backfill-news", "score", "train",
                                            "import-text", "import-prices", "status",
                                            "backfill", "refresh-quotes", "daily-refresh", "train-price-models",
                                            "predict", "scheduler", "data-status", "export-seed", "restore-seed"])
    parser.add_argument("--research", action="store_true", help="export-seed: also rewrite the sentiment-study part")
    parser.add_argument("--coins", help="comma-separated subset of coins for backfill / train-price-models")
    parser.add_argument("path", nargs="?", help="CSV path for import-text / import-prices")
    parser.add_argument("--live", action="store_true", help="also fetch live market data and news")
    parser.add_argument("--engine", help="force a sentiment engine (vader, vader_crypto, crypto_lr, finbert)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    coins = [c.strip().upper() for c in args.coins.split(",")] if args.coins else None
    if args.command in {"backfill", "refresh-quotes", "daily-refresh", "train-price-models", "predict", "scheduler", "data-status"}:
        return market_command(args.command, coins)
    if args.command in {"export-seed", "restore-seed"}:
        from app.services import seed

        init_db()
        report = seed.export(args.research) if args.command == "export-seed" else seed.restore()
        print(json.dumps(report, indent=2)); return 1 if report.get("status") in {"corrupt", "incompatible"} else 0
    if args.command == "init-db":
        init_db(); print(f"database ready at {database_path()}"); return 0
    if args.command == "status":
        print(json.dumps(pipeline.status(), indent=2)); return 0
    if args.command == "backfill-news":
        init_db()
        report = news_ingestion.fill_news_gaps(max_requests=600)
        print(json.dumps(report, indent=2)); return 0 if not report["days_left"] else 1
    if args.command == "import-text":
        init_db(); print(json.dumps(news_ingestion.import_text_csv(args.path), indent=2)); return 0
    if args.command == "import-prices":
        init_db()
        for symbol, df in market_data.load_price_csv(args.path).items():
            print(symbol, market_data.store_prices(symbol, df, "csv"), "rows")
        return 0

    steps = {
        "all": list(pipeline.STEPS),
        "load-sample": ["load-sample"],
        "refresh-live": list(pipeline.REFRESH_STEPS),
        "score": ["train-text-model", "evaluate-engines", "score", "aggregate"],
        "train": ["score", "aggregate", "train", "realize"],
    }[args.command]
    live = True if (args.live or args.command == "refresh-live") else None
    report = pipeline.run(steps, live=live, engine=args.engine)
    print(json.dumps(report, indent=2, default=str)[:20000])
    return 0 if report.get("status") == "completed" else 1


def market_command(command: str, coins: list[str] | None) -> int:
    from app.services import market_store, price_models, scheduler

    init_db()
    if command == "backfill":
        report = market_store.update_candles(coins, trigger="cli", job="backfill")
        ok = report["status"] != "error"
    elif command == "refresh-quotes":
        report = {"tickers": market_store.refresh_tickers(), "snapshots": market_store.refresh_snapshots()}
        ok = report["tickers"].get("status") != "error"
    elif command == "daily-refresh":
        report = scheduler.daily_refresh(trigger="cli")
        ok = report["candles"]["status"] == "ok" and not any(v.startswith("error") for v in report["predictions"].values())
    elif command == "train-price-models":
        r = price_models.train(coins, trigger="cli")
        report = {"version": r["version"], "models": {k: {kk: v.get(kk) for kk in ("status", "regressor", "classifier", "best_ml", "reason")}
                                                       for k, v in r["models"].items()}}
        report["predictions"] = price_models.predict_all(trigger="cli")
        ok = all(v["status"] != "error" for v in r["models"].values())
    elif command == "predict":
        report, ok = price_models.predict_all(trigger="cli"), True
    elif command == "scheduler":
        print("scheduler running; Ctrl+C to stop")
        try:
            scheduler.run_forever()
        except KeyboardInterrupt:
            pass
        return 0
    else:
        from app.routers.system import data_status
        report, ok = data_status(), True
    print(json.dumps(report, indent=2, default=str)[:20000])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
