# Operations

## What the status labels mean

| Label | Meaning |
| --- | --- |
| Live | Fetched for this request |
| Cached | Stored value, at most 15 minutes old |
| Stale | Older than that, because the provider does not answer. The value keeps its time |
| Provider **healthy / degraded / unavailable** | Result of the latest real contact, independent of stored data |

**When CoinGecko answers "too many requests" (HTTP 429)** it is left alone for 5, 10, 20 and then 30 minutes, or longer if it asks for that. `/status` shows until when. The daily refresh still tries once. Prices come from Binance and are not affected; market cap and supply keep their last value and age. This limits the calls, but a shared address such as Render's can be refused whatever this site does: only a Demo key solves that.

**GDELT** is a second news source with its own strict limit. A connection that fails is repeated up to twice, because it never reached the service. A refusal is not repeated. The RSS feeds are the main source.

## Limits of Render Free

- The service sleeps after 15 minutes without visitors. The next visit waits for the start, typically about a minute.
- Its disk is erased at every restart. Accounts and collected data survive only with `DATABASE_URL`.
- Nothing runs while it sleeps, so the daily refresh is started by GitHub Actions (three attempts a day; GitHub often starts them late) or by a visit.
- It is too small for training. Models are trained on GitHub and arrive as a pull request.

An always-on paid instance removes the sleep and allows `SCHEDULER_ENABLED=true`.

## Is the daily refresh working?

A workflow file proves nothing. Check that the latest *Daily market refresh* run is green. It is green only if every coin had its newest candle and forecast and news was collected in that run. `/status` shows the same from the server: latest closed day, last success and last failure of each job. A failed run is red on GitHub, and GitHub notifies the owner by e-mail if that is enabled.

## Backup

Commands are in [DATABASE_MIGRATION.md](DATABASE_MIGRATION.md#backup). Take a dump before every release and at least once a week: Neon Free keeps only 6 hours of history. Check each copy:

```bash
python -c "import sqlite3; print(sqlite3.connect('backup.db').execute('PRAGMA integrity_check').fetchone())"   # ('ok',)
pg_restore --list neon-backup.dump     # must list the tables
```

Backups contain e-mail addresses and password hashes: keep them private and out of Git.

## Rollback

| Problem | Action | Effect |
| --- | --- | --- |
| New backend version | Render → Events → *Rollback* to the previous deploy | PostgreSQL is untouched. Versions from before `DATABASE_URL` support show no accounts until you return |
| New frontend version | Vercel → Deployments → previous one → *Instant Rollback* | |
| New models | Revert the pull request that changed `backend/seed/` and deploy | Forecasts already stored stay in the history |
| Database content | Restore a dump into a **new** Neon project, then change `DATABASE_URL` | The old database remains available |

Database changes are additive, so an older version can run on a newer schema.

## Known limitations

- **Forecasts:** no machine-learning model beats "no change" significantly, for any coin or horizon. The site therefore shows a 0% forecast with an 80% range. The range describes usual price movement; it is not a direction.
- **Test year:** its results were known when the rules of pm-1.2.0 were chosen. Only new live forecasts are an independent check.
- **Sentiment** is scored from headlines, not from articles, and only for BTC, ETH and SOL. Scores miss irony and context.
- **News times** from GDELT are when GDELT first saw the article.
- **TRX** has no fallback exchange: if Binance fails, its price comes from CoinGecko or goes stale.
- **Accounts** created on the live site before PostgreSQL was connected cannot be recovered.
- **One backend process** only: rate limits, job locks and the local copy belong to one process.
- **E-mail addresses are not verified** at sign-up.
