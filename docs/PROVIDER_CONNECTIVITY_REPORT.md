# Provider connectivity report

Date: 25 Oct 2026, around 23:30–00:10 UTC. Machine: Windows 11 laptop, Python 3.14.8, httpx 0.28.1, OpenSSL 3.5.9. Backend running locally on :8000.

## 1. What the status page showed

| Provider | Stored error | When (UTC) | Failures since |
| --- | --- | --- | --- |
| Binance | `request to data-api.binance.vision failed: ConnectError` | 24 Oct 21:31:29 | 0. Many successful fetches afterwards. |
| CoinGecko | `request to api.coingecko.com failed: ConnectError` | 21:31:43 | 0. Successful afterwards. |
| Coinbase | `request to api.exchange.coinbase.com failed: ConnectError` | 21:31:42 | Its only attempt ever, so the failure was never superseded |

All three failures fall inside the same **16 seconds**, which points at the local network rather than three providers failing at once.

## 2. Root cause (verified)

The Windows System event log for that minute shows:

| Local time (IST) | UTC | Event |
| --- | --- | --- |
| 02:56:54 | 21:26:54 | Kernel-Power 42: *The system is entering sleep* |
| 03:00:09 | 21:30:09 | Power-Troubleshooter 1: *The system has returned from a low power state* |
| 03:00:53 | 21:30:53 | DNS-Client 1014: *Name resolution … timed out after none of the configured DNS servers responded* |
| — | 21:31:29–45 | The three provider `ConnectError`s |

**The laptop woke from sleep and the network (and DNS) wasn't back yet** when the first page refresh after waking called the providers.

This was **not** caused by any of the following:
- DNS misconfiguration
- TLS or certificate problems
- a proxy (no proxy variables are set)
- firewall rules
- region blocking
- rate limiting
- wrong endpoint URLs

All of these were checked directly (§3).

Coinbase kept showing the error for a different reason: it's only called as a fallback when Binance fails, so after the outage nothing ever contacted it again. **That was an application defect:** a stale result was presented as the current state. It's fixed in §4.

## 3. Connectivity diagnostics (actual results)

`python scripts/diagnose_providers.py` (new) checks DNS, TCP 443, the TLS handshake (normal certificate verification) and one real HTTPS request to each documented public endpoint, timing every step:

| Run | Binance (`/api/v3/ping`) | Coinbase (`/products/BTC-USD/stats`) | CoinGecko (`/api/v3/ping`) |
| --- | --- | --- | --- |
| Before the fixes, run 1 | DNS 113 · TCP 253 · TLS 1.2 411 · HTTP **200** 920 ms | DNS 176 · TCP 65 · TLS 1.3 76 · HTTP **200** 298 ms | DNS 307 · TCP 111 · TLS 1.3 95 · HTTP **200** 503 ms |
| Runs 2–4 (immediately after) | 200 (637–653 ms) | 200 (102–343 ms) | 200 (366–406 ms) |
| **After the fixes** | DNS 93 · TCP 283 · TLS 1.2 498 · HTTP **200** 923 ms | DNS 202 · TCP 104 · TLS 1.3 103 · HTTP **200** 511 ms | DNS 306 · TCP 102 · TLS 1.3 208 · HTTP **200** 511 ms |

- **Proxy and certificate environment:** `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`, `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` are all unset.
- **Probes from inside the backend** (`probe_providers(force=True)`): Binance 953 ms ok, Coinbase 494 ms ok, CoinGecko 802 ms ok.
- **Live data check:** the newest stored BTC candle equals Binance's newest completed daily candle (2026-10-23) exactly.

**Conclusion:** all providers are reachable from this machine. The stored errors were a real but temporary local network loss after resuming from sleep.

## 4. Reliability fixes

| Problem | Fix | File |
| --- | --- | --- |
| A new HTTP client (and TCP/TLS handshake) for every request | One pooled, thread-safe `httpx.Client` (12 connections, 6 kept alive), reused | `app/services/http.py` |
| One 15 s timeout for both connect and read: an unreachable host held a request for 15 s | Separate timeouts: 5 s connect, 15 s read | same |
| Fixed back-off (1, 2, 4 s) | Exponential back-off with full jitter: `uniform(0, min(8, 2^attempt))`. Transient errors (network, timeout, 5xx) are retried; other 4xx are not; 429 honours `Retry-After` up to `max_wait`; no sleep after the final attempt | same |
| No limit on parallel requests to one provider | At most 3 requests in flight per provider host | same |
| Error text such as "ConnectError" said nothing about the likely cause | Short, safe categories: *ConnectError (could not connect: DNS, network or TLS)*, *ConnectTimeout*, *ReadTimeout*, *HTTP 451 (region blocked)* … Never URLs with keys, headers or bodies | same |
| A fallback provider's old failure shown as current | **Reachability probes:** any provider not contacted for 30 min gets one ping to its documented health endpoint. The probe runs in a background thread (never blocking a page), at most one sweep every 5 min. Results are stored in new columns, separate from data fetches. | `app/services/market_store.py`, `app/db.py` (migration 3, additive) |
| "Health" was just the raw last result | **Health labels** from the latest real observation, never from cached data: *Healthy*, *Degraded*, *Unavailable*, *Not checked* (no contact for over 2 h). Each comes with its reason and the provider's role. | `app/services/jobs.py` |

Unchanged and verified behaviour:
- If the primary provider (Binance) fails, Coinbase supplies compatible data: its USD pairs, with the provider recorded per row.
- If every provider fails, the last real values are served with their timestamp and a *Stale data* label.
- With no data at all, the UI shows *unavailable*.
- Page views refresh prices at most once per TTL (60 s, or 5 min for the snapshot), with a 30 s minimum between retries of a failing provider. Browsers never call providers directly (0 such requests measured).

## 5. Status after the fixes (observed on the running backend)

| Provider | Health | Reason shown |
| --- | --- | --- |
| Binance | Healthy | latest fetch succeeded |
| Coinbase | Healthy | reachable now; its last data fetch, 2 h ago, had failed (the failure stays listed with its time) |
| CoinGecko | Healthy | latest fetch succeeded |

## 6. Tests

`tests/test_reliability.py`:
- retry with jittered back-off on ConnectError and 5xx;
- no retry on 451 or other 4xx;
- region-block message, with no secrets in messages;
- `Retry-After` beyond `max_wait` is not slept;
- shared client with a separate connect timeout;
- 8 health-label cases;
- probes recorded separately from fetches, and not repeated within 30 min.

All pass. Full suite: **107 passed**.

## 7. If it happens again

Run `python scripts/diagnose_providers.py` from `backend/`. Each step's result points at the cause:

| Result | Likely cause |
| --- | --- |
| DNS fails | Network or DNS |
| TCP fails | Firewall or network |
| TLS fails | Certificate interception or proxy |
| HTTP 451/403 | The provider blocks the region (some US cloud regions for Binance; the Coinbase fallback covers every coin except TRX) |
| HTTP 429 | Rate limit |

TLS verification must never be disabled to work around a failure.
