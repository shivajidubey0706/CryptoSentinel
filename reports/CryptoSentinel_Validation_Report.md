# CryptoSentinel — Validation Report

Generated 2026-10-25 09:48:42 UTC.

## Dataset statistics

| Coin | First | Last | Rows | Missing | Null quote vol | Null trades |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| BTC | 2017-08-17 | 2026-10-23 | 3,355 | 0 | 0 | 0 |
| ETH | 2017-08-17 | 2026-10-23 | 3,355 | 0 | 0 | 0 |
| BNB | 2017-11-06 | 2026-10-23 | 3,274 | 0 | 0 | 0 |
| LTC | 2017-12-13 | 2026-10-23 | 3,237 | 0 | 0 | 0 |
| ADA | 2018-04-17 | 2026-10-23 | 3,112 | 0 | 0 | 0 |
| XRP | 2018-05-04 | 2026-10-23 | 3,095 | 0 | 0 | 0 |
| XLM | 2018-05-31 | 2026-10-23 | 3,068 | 0 | 0 | 0 |
| TRX | 2018-06-11 | 2026-10-23 | 3,057 | 0 | 0 | 0 |
| LINK | 2019-01-16 | 2026-10-23 | 2,838 | 0 | 0 | 0 |
| ATOM | 2019-04-29 | 2026-10-23 | 2,735 | 0 | 0 | 0 |
| DOGE | 2019-07-05 | 2026-10-23 | 2,668 | 0 | 0 | 0 |
| BCH | 2019-11-28 | 2026-10-23 | 2,522 | 0 | 0 | 0 |
| SOL | 2020-08-11 | 2026-10-23 | 2,265 | 0 | 0 | 0 |
| DOT | 2020-08-18 | 2026-10-23 | 2,258 | 0 | 0 | 0 |
| UNI | 2020-09-17 | 2026-10-23 | 2,228 | 0 | 0 | 0 |
| AVAX | 2020-09-22 | 2026-10-23 | 2,223 | 0 | 0 | 0 |
| NEAR | 2020-10-14 | 2026-10-23 | 2,201 | 0 | 0 | 0 |
| SUI | 2023-05-03 | 2026-10-23 | 1,270 | 0 | 0 | 0 |

Problem counts: {'bad_date': 0, 'future_or_open_day': 0, 'non_finite': 0, 'non_positive_price': 0, 'high_below_open_close': 0, 'low_above_open_close': 0, 'high_below_low': 0, 'negative_volume': 0}; duplicate keys 0; freshness: newest candle 2026-10-23 vs last completed UTC day 2026-10-24 (1 day behind; no scheduler running).

## Tests executed (25 Oct 2026)

- Backend: 107 passed in 55.70s
- Frontend: typecheck pass, lint pass, production build pass
- Browser: 26/26 feature checks; 11/11 route checks; 40/40 end-to-end checks (test account deleted)
- Model verification: 36/36 artefacts load, metrics recompute, forecasts reproduce; 0 issues
- Provider diagnostics: all HTTP 200, TLS verified

## PDF quality assurance

- Pages: 43, A4 [209.9, 297.0] mm; body text 10.0 pt
- Chapters 23, figures 26, tables 23, references 44 (max citation 44)
- Internal links 170; TOC page numbers verified: True
- Key numbers present: True; Markdown paragraphs in PDF: 139/139
- Issues: none

## Limitations and unresolved issues

- No model beat the no-change forecast on the test year; no live accuracy yet (38 stored predictions, none realised).
- Scheduler not running locally; candles lag until a refresh is triggered.
- Ask AI unverified with a real provider (no API key); password-reset e-mail needs SMTP; no public deployment.
- 17 extreme-wick candles kept unfiltered; Safari/Firefox and screen-reader testing not performed.
- Visual page review was done on rendered page images; report length is 43 pages (above the 20–30 target) because of required tables and appendices.
