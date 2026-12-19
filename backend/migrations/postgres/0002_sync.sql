-- Support for saving from and restoring to the server's local copy.
-- synced_at: set when the running site saved the row. NULL = the row also
-- exists in the bundle or came from the one-time copy, so a start-up never
-- downloads it.
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['ohlcv_daily', 'market_snapshots', 'exchange_tickers', 'provider_status', 'job_runs',
        'ingestion_log', 'app_state', 'text_records', 'text_assets', 'sentiment_scores', 'daily_sentiment', 'text_coverage',
        'forecasts', 'pm_predictions', 'pm_models', 'model_runs', 'model_evaluations', 'sentiment_engine_evaluations']
    LOOP
        EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS synced_at TEXT', t);
    END LOOP;
END $$;

-- Row ids differ between databases, so these three need a natural key.
CREATE UNIQUE INDEX IF NOT EXISTS ux_job_runs_natural ON job_runs(job, trigger, started_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ingestion_log_natural ON ingestion_log(kind, source, started_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_snapshots_natural ON market_snapshots(symbol, provider, fetched_at);

CREATE INDEX IF NOT EXISTS ix_text_synced ON text_records(published_date) WHERE synced_at IS NOT NULL;

-- How much each month's start-ups downloaded (the free plan allows 5 GB).
CREATE TABLE IF NOT EXISTS sync_transfer (
    month TEXT PRIMARY KEY,
    restores BIGINT NOT NULL,
    bytes_read BIGINT NOT NULL
);
