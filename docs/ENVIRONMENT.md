# Environment variables

Set real values only in the platform's settings or in the ignored files `backend/.env` and `frontend/.env.local`. Every optional backend setting and its default is in [`backend/.env.example`](../backend/.env.example).

## Render (backend)

| Name | Needed | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Yes on Render Free | Neon's pooled connection string. Without it accounts are lost at each restart |
| `JOB_TOKEN` | Yes | 32+ random characters; protects the job endpoints. Missing or short: all job requests are refused |
| `PROXY_SHARED_SECRET` | Yes | Same value as in Vercel; lets the backend trust the visitor address sent by the proxy |
| `COOKIE_SECURE` | Yes, `true` | Session cookie over HTTPS only |
| `CORS_ORIGINS`, `PUBLIC_SITE_URL` | Yes | Address of the site |
| `COINGECKO_API_KEY` | In practice yes | Free **Demo** key. Without it Render's shared addresses get HTTP 429 |
| `ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with `AI_MODEL` | Optional, paid service | Enables Ask AI |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional | Password-reset e-mails |
| `SCHEDULER_ENABLED` | `false` on Render Free | `true` only on a host that never sleeps |

## Vercel (frontend)

| Name | Purpose |
| --- | --- |
| `BACKEND_URL` | Address of the Render service |
| `PROXY_SHARED_SECRET` | Same value as in Render |
| `NEXT_PUBLIC_SITE_URL` | Public address of the site. The only public variable |

Never add `DATABASE_URL`, `JOB_TOKEN` or any API key to Vercel.

## GitHub Actions (secrets)

`API_BASE_URL` (address of the Render service) and `JOB_TOKEN` (same value as in Render), for the daily refresh.

## Tests

`TEST_DATABASE_URL`: a PostgreSQL server where databases may be created. `E2E_BASE_URL`: the site for the browser tests. Never point either at production.
