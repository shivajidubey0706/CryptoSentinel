# Permanent storage on PostgreSQL (Neon Free)

Render's free plan has no persistent disk: everything written there disappears at each restart. With `DATABASE_URL` set, CryptoSentinel keeps its data in PostgreSQL. Without it, the app uses its SQLite file exactly as before.

## How it works

| Data | Read from | Written to |
| --- | --- | --- |
| Users, sessions, password resets, watchlists, preferences | PostgreSQL | PostgreSQL, immediately |
| Candles, predictions, news, sentiment, job history | Local SQLite copy | Local copy, then PostgreSQL about 20 seconds after a job ends and again at shutdown |
| Evaluation details of the models | Bundle in the image | PostgreSQL once, by the copy script; newer versions stay in the bundle (Git) |

- **Why a local copy:** one open coin page reads 1.35 MB per minute. Directly from Neon, about 60 hours of that would use up the free plan's 5 GB of transfer a month.
- **At start-up** the server restores the bundle, then downloads only rows the bundle lacks: headlines of the last 45 days and up to a year of daily sentiment, forecasts and predictions. The amount is added up per month in the table `sync_transfer`.
- **If PostgreSQL is unreachable:** sign-in answers 503, and market pages keep working. Accounts are never created on the temporary disk.
- **Nothing is deleted** in PostgreSQL by the data sync. Only users themselves delete things: sign-out, a watchlist entry, or their account.
- **Schema:** numbered files in `backend/migrations/postgres/`, applied automatically once, each in its own transaction.

## Set-up

1. Back up the SQLite file (below).
2. Create a free project at neon.com, in the region closest to your Render service. Copy the **pooled** connection string.
3. Copy your data from your own computer, in PowerShell, from `backend/`:
   ```powershell
   $env:DATABASE_URL = Read-Host "Connection string"     # typed here only, not saved in a file
   python scripts/migrate_to_postgres.py --include-accounts           # shows what would be copied
   python scripts/migrate_to_postgres.py --apply --include-accounts   # copies and compares every row
   Remove-Item Env:DATABASE_URL
   ```
4. Render → Environment: add `DATABASE_URL` with the same string and deploy. Do not add it to Vercel, GitHub or any file. The GitHub workflows do not need it.
5. Check: create a test account with a watchlist entry, restart the service in Render, sign in again. `/api/v1/data-status` shows `storage.permanent.ok: true`.

## Accounts

- Passwords are stored and copied only as salted scrypt hashes.
- The copy script matches accounts by e-mail. An account that already exists in PostgreSQL keeps its password, name and settings.
- Sessions are not copied; sign in once after the move.
- **Accounts created on the live site before `DATABASE_URL` was set cannot be moved.** They exist only on Render's temporary disk, which the free plan gives no access to, and disappear at the next restart. Those users have to register again.

## Limits of this set-up

- Neon Free: 1 GB storage, 5 GB transfer and 100 compute-hours per month ([plans](https://neon.com/docs/introduction/plans)). When a limit is reached, saving and sign-in stop until it is lifted; market pages continue.
- Data written in the seconds before a crash can be lost if it was not saved yet. Jobs fetch it again; accounts are not affected.
- CoinGecko snapshots are taken every few minutes, and only the newest one at each save is kept. Successful minute-by-minute price jobs are not kept in the job history.
- Only the API process saves to PostgreSQL. Jobs started from the command line change the local file only.
- The first request after a quiet period waits for both Render and Neon to wake up.

## Backup

```powershell
# SQLite: a consistent copy, also while the app runs
python -c "import sqlite3; s=sqlite3.connect('data/cryptosentinel.db'); d=sqlite3.connect('backup.db'); s.backup(d)"
# PostgreSQL: needs the PostgreSQL client tools; use Neon's direct (not pooled) address
pg_dump --format=custom --file=neon-backup.dump $env:DATABASE_URL
```

Neon Free keeps only 6 hours of history, so make your own dump regularly. Backups contain account data: keep them private and out of Git.

## Rollback

- **New version has a problem:** redeploy the previous commit in Render. It ignores `DATABASE_URL` and starts from the bundle; PostgreSQL is untouched. Accounts are unavailable until the new version is back.
- **PostgreSQL has a problem:** remove `DATABASE_URL` in Render. Same effect.
- **Data is wrong:** restore a dump with `pg_restore` into a *new* Neon project and point `DATABASE_URL` to it, so the old one stays available.
