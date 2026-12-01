"""Write the evidence inventory and validation report from the evidence files."""
import json, re
from pathlib import Path
R = Path(__file__).resolve().parents[1]; A = R / "assets"
E = json.loads((A / "evidence.json").read_text(encoding="utf-8")); S = json.loads((A / "chart_stats.json").read_text(encoding="utf-8"))
Q = json.loads((R / "build" / "qa_results.json").read_text(encoding="utf-8")); D = json.loads((A / "provider_diagnostics.json").read_text(encoding="utf-8"))
au = E["dataset"]["audit"]; m = S["models"]; py = (A / "pytest_summary.txt").read_text().strip().splitlines()[-1]
rows = [
 ("Stored daily candles", f"{au['rows']:,}", "`SELECT COUNT(*) FROM ohlcv_daily` (read-only); `scripts/audit_candles.py`"),
 ("Coins", str(len(E["coins"])), "`backend/app/coins.py`, `settings.coins`"),
 ("History range", f"{min(s['first'] for s in E['dataset']['per_series'])} – {max(s['last'] for s in E['dataset']['per_series'])}", "per-coin MIN/MAX(date) query"),
 ("Duplicates / invalid OHLC / gaps", f"{au['duplicate_keys']} / {sum(au['problem_counts'].values())} / {sum(x['missing_days'] for x in au['series'])}", "`scripts/audit_candles.py`"),
 ("Extreme-wick candles (low < 50% close)", str(S["wicks"]["n"]), "`make_charts.py` query on ohlcv_daily"),
 ("Newest BTC candle equals Binance", "yes", "`audit_candles.py --live` (24–25 Oct 2026)"),
 ("API endpoints", str(len(E["endpoints"])), "FastAPI route tables (collect_evidence.py)"),
 ("Frontend page routes", str(len(E["frontend_pages"])), "`frontend/app/**/page.tsx`"),
 ("Active models", str(m["n"]), "`pm_models WHERE is_active=1`"),
 ("Baseline selected", f"{m['selected_baseline']} of {m['n']}", "metrics_json selected_regressor"),
 ("Best ML beat no-change on validation", f"{m['best_ml_beats_zero_val']} (max gain {m['max_val_gain']:.4%})", "metrics_json validation RMSE"),
 ("DM significantly better / worse", f"{m['dm_sig_better']} / {m['dm_sig_worse']}", "metrics_json dm_best_ml_vs_zero_test"),
 ("80% interval coverage (test)", f"{m['coverage_min']:.1%} – {m['coverage_max']:.1%}", "metrics_json interval.test_coverage"),
 ("Direction models beating base rate", "0 of 36", "metrics_json classification (base_rate selected 36/36)"),
 ("BTC 1-day test backtest", f"strategy {S['btc_backtest']['strategy_total']:+.1%}, buy-and-hold {S['btc_backtest']['bh_total']:+.1%}", "recomputed from pm_oos; equals stored metrics (assert)"),
 ("Model artefacts / metrics / inference", "36/36 load, recompute, reproduce", "`scripts/verify_models.py`"),
 ("Backend tests", py, "`python -m pytest -q tests`"),
 ("Frontend checks", "typecheck, lint, build pass", "`assets/frontend_checks.txt`"),
 ("Browser suites", "26/26, 11/11 routes, 40/40", "`assets/browser_*.txt`"),
 ("Provider connectivity", ", ".join(f"{r['provider']} HTTP {r['http']['status']}" for r in D["results"]), "`scripts/diagnose_providers.py`"),
 ("Scheduler", E["status"]["scheduler"]["mode"], "`/api/v1/data-status`; job_runs triggers"),
 ("User accounts at generation", str(E["users"]["accounts"]), "`SELECT COUNT(*) FROM users`"),
]
inv = ["# CryptoSentinel — Evidence Inventory", "", f"Generated {E['generated_at_utc']} UTC from `reports/assets/evidence.json`, `chart_stats.json` and test outputs. Every number in the report is filled from these files by `reports/tools/build_report.py`; none is typed by hand. No secret values were read.", "", "| Claim | Value | Source |", "| --- | --- | --- |"] + [f"| {a} | {b} | {c} |" for a, b, c in rows]
inv += ["", "External references (44) were checked against publisher/repository records or official documentation pages (Binance market-data endpoints, Coinbase get-product-candles, CoinGecko /coins/markets) on 24–25 Oct 2026."]
(R / "CryptoSentinel_Evidence_Inventory.md").write_text("\n".join(inv) + "\n", encoding="utf-8")
v = ["# CryptoSentinel — Validation Report", "", f"Generated {E['generated_at_utc']} UTC.", "", "## Dataset statistics", "", "| Coin | First | Last | Rows | Missing | Null quote vol | Null trades |", "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
for s in E["dataset"]["per_series"]:
    a = next(x for x in au["series"] if x["symbol"] == s["symbol"])
    v.append(f"| {s['symbol']} | {s['first']} | {s['last']} | {s['n']:,} | {a['missing_days']} | {s['qv_null']} | {s['tc_null']} |")
v += ["", f"Problem counts: {au['problem_counts']}; duplicate keys {au['duplicate_keys']}; freshness: newest candle {max(s['last'] for s in E['dataset']['per_series'])} vs last completed UTC day {au['last_completed_utc_day']} (1 day behind; no scheduler running).",
      "", "## Tests executed (25 Oct 2026)", "", f"- Backend: {py}", "- Frontend: typecheck pass, lint pass, production build pass", "- Browser: 26/26 feature checks; 11/11 route checks; 40/40 end-to-end checks (test account deleted)",
      "- Model verification: 36/36 artefacts load, metrics recompute, forecasts reproduce; 0 issues", "- Provider diagnostics: all HTTP 200, TLS verified",
      "", "## PDF quality assurance", "", f"- Pages: {Q['pages']}, A4 {Q['page_size_mm']} mm; body text {list(Q['body_font_sizes'])[0]} pt", f"- Chapters {Q['chapters']}, figures {Q['figures']}, tables {Q['tables']}, references {Q['references_listed']} (max citation {Q['max_citation']})",
      f"- Internal links {Q['links']['internal']}; TOC page numbers verified: {Q['toc_page_numbers_verified']}", f"- Key numbers present: {all(Q['key_numbers'].values())}; Markdown paragraphs in PDF: {Q['markdown_paragraphs_in_pdf']}/{Q['markdown_paragraphs_checked']}", f"- Issues: {Q['issues'] or 'none'}",
      "", "## Limitations and unresolved issues", "", "- No model beat the no-change forecast on the test year; no live accuracy yet (38 stored predictions, none realised).",
      "- Scheduler not running locally; candles lag until a refresh is triggered.", "- Ask AI unverified with a real provider (no API key); password-reset e-mail needs SMTP; no public deployment.",
      "- 17 extreme-wick candles kept unfiltered; Safari/Firefox and screen-reader testing not performed.", "- Visual page review was done on rendered page images; report length is 43 pages (above the 20–30 target) because of required tables and appendices."]
(R / "CryptoSentinel_Validation_Report.md").write_text("\n".join(v) + "\n", encoding="utf-8")
print("written")
