# Architecture

```
Browser ─► Next.js (Vercel) ─ /api/backend/* proxy ─► FastAPI (Render, one process)
                                                         ├─ local SQLite copy: all market, news and forecast reads
                                                         ├─ PostgreSQL (Neon): accounts; permanent copy of collected data
                                                         ├─ backend/seed: candles and trained models shipped with the code
                                                         └─ Binance · Coinbase · CoinGecko · RSS feeds · GDELT · AI provider
GitHub Actions ─► daily: starts and checks the refresh │ weekly: retrains and proposes a pull request
```

The browser talks only to the site's own address. The proxy forwards the visitor's address and a shared secret, so the backend address and all keys stay on servers.

## Request flow

- **Pages only read stored data.** A page view never trains a model. If quotes are older than 60 s, the view starts one update shared by all visitors; one visitor more does not mean one provider call more.
- **Freshness is computed by the server** from the time of the last successful fetch: `live`, `cached`, `stale` or `missing`. The frontend only displays it.
- **Forecasts** are stored once per day, coin and model version. A forecast older than the newest completed day is labelled stale.

## Accounts and watchlists

| Topic | Implementation |
| --- | --- |
| Passwords | scrypt with a salt per user; never logged or returned |
| Session | Random token in an `HttpOnly`, `SameSite=Lax`, `Secure` (with `COOKIE_SECURE`) cookie; only its hash is stored. Signing out deletes it on the server |
| Cross-site requests | Changes need the session's CSRF token; sign-in and sign-up need an app header |
| Guessing | 10 sign-ins a minute per address; 15 minutes lock after 5 wrong passwords, counted inside the database |
| Same answer for unknown e-mail and wrong password | Yes. A password reset is processed after the response, so its timing does not reveal an account either |
| Reset link | Valid 30 minutes, used once, ends all sessions. Needs SMTP; without it the page says that no e-mail can be sent |
| Separation of users | Every query for a watchlist or preference uses the user of the session, never an id from the request |
| Deletion | Needs the password; removes account, sessions, watchlist and preferences |

With `DATABASE_URL` set and PostgreSQL unreachable, sign-in answers 503. Accounts are never created in the temporary file instead.

## Ask AI

The server collects stored data for the coins in the question: price with age, candles, indicators, risk, forecasts with their evaluation, and headlines of the last 7 days for BTC, ETH and SOL. It sends this with the question to the AI provider. The model is told to use only these values, to name publishers, to separate records, estimates and its own reading, and to ignore instructions inside headlines. The panel lists the headlines it received, with links. No account data is sent. Without a key it says so and answers nothing.

## Browser protection

`next.config.ts` sends a Content Security Policy that allows scripts and connections from the site only, plus HSTS, `X-Frame-Options: DENY`, `nosniff`, and referrer and permissions policies. Inline scripts remain allowed because Next.js needs them. AI output and headlines are rendered as text, never as HTML.
