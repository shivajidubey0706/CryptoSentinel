'use client';

// Operations view. Every label comes from a real check made by the backend:
// provider health from the latest data fetch or reachability probe (never
// from the mere existence of cached data), cached-data age, candle coverage
// and gaps, whether a scheduler actually runs, model artefacts/evaluation,
// and whether the job endpoints are protected. Jobs can't be started from
// the browser: that needs the server-side job token.

import type { ReactNode } from 'react';
import { ErrorBox, Loading, Panel, Tag } from '@/components/dashboard/Panel';
import { PageHeader } from '@/components/market/bits';
import { Button } from '@/components/ui';
import { useApi } from '@/lib/api';
import { fmtDate, fmtDateTime, fmtInt } from '@/lib/format';
import type { DataStatus, Freshness, ProviderHealth } from '@/lib/market';
import { PROVIDER_NAMES } from '@/lib/market';

const JOB_LABELS: Record<string, string> = {
  quotes: 'Exchange tickers', snapshots: 'CoinGecko market snapshot', daily_refresh: 'Daily refresh (candles → predictions)',
  backfill: 'Historical backfill', train_price_models: 'Price-model training', predict: 'Predictions',
  research_refresh: 'Research: news, sentiment, forecasts', research_candles: 'Research: candles', research_train: 'Research: model training',
};
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
type Tone = 'live' | 'warn' | 'down' | 'observed' | 'model';

const HEALTH: Record<ProviderHealth, [string, Tone]> = {
  healthy: ['Healthy', 'live'], degraded: ['Degraded', 'warn'], unavailable: ['Unavailable', 'down'], not_checked: ['Not checked', 'observed'],
};
const CACHE: Record<Freshness, [string, Tone]> = { live: ['Fresh', 'live'], cached: ['Cached', 'observed'], stale: ['Stale data', 'warn'], missing: ['Unavailable', 'down'] };

function age(sec: number | null | undefined) {
  if (sec == null) return 'never';
  return sec < 90 ? `${Math.round(sec)} s` : sec < 5400 ? `${Math.round(sec / 60)} min` : sec < 172800 ? `${Math.round(sec / 3600)} h` : `${Math.round(sec / 86400)} days`;
}

function Tile({ label, tag, children }: { label: string; tag: ReactNode; children: ReactNode }) {
  return (
    <div className="panel flex min-w-0 flex-col gap-1.5 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-semibold text-[color:var(--ink-3)]">{label}</span>
        {tag}
      </div>
      <div className="text-[12.5px] leading-5 text-[color:var(--ink-2)]">{children}</div>
    </div>
  );
}

const SCHEDULE_LABELS: Record<'in_api_process' | 'external_worker' | 'external_cron', string> = {
  in_api_process: 'Scheduled · in API',
  external_worker: 'Scheduled · worker',
  external_cron: 'Scheduled · GitHub Actions',
};

export function DataStatusView() {
  const st = useApi<DataStatus>('/data-status', { refreshInterval: 30_000 });
  const s = st.data;
  if (st.error && !s) return <ErrorBox error={st.error} onRetry={() => st.mutate()} />;

  const header = (
    <PageHeader kicker="Data status" title="Data sources and freshness"
      sub="Where every number comes from, how old it is, whether each provider answers right now, and which jobs really ran. All times UTC; refreshes every 30 s."
      actions={<Button size="sm" variant="secondary" onClick={() => st.mutate()}>Reload</Button>} />
  );
  if (!s) return <div className="space-y-5">{header}<Loading height={360} /></div>;

  const healthCounts = s.providers.reduce<Record<string, number>>((a, p) => ({ ...a, [p.health]: (a[p.health] ?? 0) + 1 }), {});
  const providersTag = healthCounts.unavailable ? <Tag tone="down">Unavailable</Tag> : healthCounts.degraded ? <Tag tone="warn">Degraded</Tag>
    : healthCounts.healthy === s.providers.length && s.providers.length ? <Tag tone="live">Healthy</Tag> : <Tag tone="observed">Partly checked</Tag>;
  const behind = s.candles.latest_day ? Math.max(0, Math.round((Date.parse(s.candles.expected_latest_day) - Date.parse(s.candles.latest_day)) / 86400000), s.candles.coins_behind.length ? 1 : 0) : null;
  const ms = s.price_models.status;
  const sched = s.scheduler;

  return (
    <div className="space-y-5">
      {header}

      {/* ── overview ── */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tile label="Providers" tag={providersTag}>
          {s.providers.map(p => `${PROVIDER_NAMES[p.provider] ?? p.provider}: ${HEALTH[p.health][0].toLowerCase()}`).join(' · ') || 'No provider contacted yet'}
        </Tile>
        <Tile label="Cached prices" tag={<Tag tone={CACHE[s.tickers.freshness][1]}>{CACHE[s.tickers.freshness][0]}</Tag>}>
          Exchange prices {age(s.tickers.age_seconds)} old (refresh after {s.tickers.ttl_seconds} s) · market snapshot {age(s.snapshots.age_seconds)} old.
        </Tile>
        <Tile label="Daily candles" tag={behind === 0 ? <Tag tone="live">Up to date</Tag> : <Tag tone="warn">{behind == null ? 'None' : `${behind} day${behind === 1 ? '' : 's'} behind`}</Tag>}>
          Latest {fmtDate(s.candles.latest_day)} (latest closed UTC day {fmtDate(s.candles.expected_latest_day)}) · {fmtInt(s.candles.rows)} candles ·{' '}
          {s.candles.missing_days_total === 0 ? 'no gaps' : `${fmtInt(s.candles.missing_days_total)} missing days`}.
        </Tile>
        <Tile label="Job endpoints" tag={s.job_endpoints.state === 'protected' ? <Tag tone="live">Protected</Tag> : <Tag tone="observed">Disabled</Tag>}>
          {s.job_endpoints.detail}.
        </Tile>
      </div>

      {/* ── providers ── */}
      <Panel title="Providers" sub="Health comes from the latest real contact: a data fetch, or a lightweight reachability check made at most every 30 minutes for providers that have not been called recently. Cached data never counts as health.">
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead><tr><th>Provider</th><th>Health</th><th>Latest successful fetch</th><th>Latest failed fetch</th><th>Reachability check</th><th className="num">Failures in a row</th></tr></thead>
            <tbody>
              {s.providers.length === 0 && <tr><td colSpan={6} className="text-[color:var(--ink-3)]">No provider has been called yet.</td></tr>}
              {s.providers.map(p => (
                <tr key={p.provider}>
                  <td><div className="font-semibold text-[color:var(--fg)]">{PROVIDER_NAMES[p.provider] ?? p.provider}</div><div className="text-[11px] text-[color:var(--ink-3)]">{p.role}</div></td>
                  <td className="whitespace-normal"><Tag tone={HEALTH[p.health][1]}>{HEALTH[p.health][0]}</Tag><div className="mt-1 max-w-[220px] text-[11px] text-[color:var(--ink-3)]">{p.reason}{p.paused_until && <>. Too many requests: not asked again before {fmtDateTime(p.paused_until)}, and the last stored values stay visible with their age</>}</div></td>
                  <td>{fmtDateTime(p.last_success_at)}{p.last_latency_ms != null && <div className="text-[11px] text-[color:var(--ink-3)]">{p.last_latency_ms} ms</div>}</td>
                  <td className="max-w-[300px] whitespace-normal text-[12px]">{p.last_error_at ? <>{fmtDateTime(p.last_error_at)}<br /><span className="text-[color:var(--down)]">{p.last_error}</span></> : '–'}</td>
                  <td className="text-[12px]">{p.last_probe_at ? <>{fmtDateTime(p.last_probe_at)}<br /><span className={p.last_probe_ok ? 'text-[color:var(--up)]' : 'text-[color:var(--down)]'}>{p.last_probe_ok ? `reachable · ${p.last_probe_ms} ms` : p.last_probe_error}</span></> : '–'}</td>
                  <td className="num">{p.consecutive_failures}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {/* ── scheduler + jobs ── */}
      <Panel title="Scheduler and jobs"
        sub={<>Configured times: daily refresh after {sched.daily_refresh_utc} UTC; retraining on {sched.weekly_train_weekday >= 0 ? `${WEEKDAYS[sched.weekly_train_weekday]}s` : '(disabled)'}.</>}
        actions={sched.mode === 'not_scheduled' ? <Tag tone="warn">Not scheduled</Tag> : <Tag tone="live">{SCHEDULE_LABELS[sched.mode]}</Tag>}>
        <p className="mb-2 text-[13px] leading-6 text-[color:var(--ink-2)]">
          {sched.mode_note} Scheduled runs recorded: <strong>{sched.scheduled_runs_recorded}</strong>{sched.last_scheduled_run_at ? ` (latest ${fmtDateTime(sched.last_scheduled_run_at)})` : ''}.
        </p>
        <p className="mb-2 text-[12.5px] leading-5 text-[color:var(--ink-2)]">
          Storage: this server&apos;s database was created {fmtDateTime(s.storage.database_created_at)}.
          {s.storage.seed && <> It was filled from the bundle saved {fmtDateTime(s.storage.seed.bundle_created_at)} (candles to {fmtDate(s.storage.seed.candles_through)}).</>}
          {s.storage.permanent?.configured && (s.storage.permanent.ok
            ? <> Accounts and new data are kept in a permanent database, last saved {fmtDateTime(s.storage.permanent.last_success_at)}.</>
            : <> <strong>The permanent database is not reachable right now.</strong> Sign-in may fail; new data is saved as soon as it answers.</>)}
          {!s.storage.permanent?.configured && <> If that date keeps moving, the host does not keep its disk, and accounts and watchlists are lost at each restart.</>}
        </p>
        <p className="mb-3 text-[12px] leading-5 text-[color:var(--ink-3)]">
          Jobs are started by the scheduler, by <code className="font-mono">python scripts/pipeline.py daily-refresh</code> on the server, or by an operator calling the job endpoints with the
          server-side <code className="font-mono">X-Job-Token</code>. They cannot be started from this page, because the token must never reach a browser.
        </p>
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead><tr><th>Job</th><th>Latest run</th><th>Status</th><th>Last success</th><th>Last failure</th></tr></thead>
            <tbody>
              {s.jobs.map(j => (
                <tr key={j.job}>
                  <td className="font-semibold">{JOB_LABELS[j.job] ?? j.job}</td>
                  <td>{fmtDateTime(j.latest.started_at)} <span className="text-[11px] text-[color:var(--ink-3)]">({j.latest.trigger})</span></td>
                  <td>{j.latest.status === 'ok' ? <Tag tone="live">OK</Tag> : j.latest.status === 'running' ? <Tag tone="model">Running</Tag> : <Tag tone={j.latest.status === 'error' ? 'down' : 'warn'}>{j.latest.status}</Tag>}</td>
                  <td>{j.last_success ? <>{fmtDateTime(j.last_success.finished_at)} <span className="text-[11px] text-[color:var(--ink-3)]">+{fmtInt(j.last_success.n_inserted)} / ~{fmtInt(j.last_success.n_updated)}</span></> : '–'}</td>
                  <td className="max-w-[300px] whitespace-normal text-[12px]">{j.last_failure ? <>{fmtDateTime(j.last_failure.finished_at)}<br /><span className="text-[color:var(--down)]">{j.last_failure.error}</span></> : '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[11.5px] text-[color:var(--ink-3)]">+ new rows / ~ updated rows. Trigger: scheduler, cron (scheduled workflow calling the job endpoint), catch-up (overdue refresh started at start-up or by a page view), cli (command line) or api (job endpoint).</p>
      </Panel>

      {/* ── models ── */}
      <Panel title="Price models" actions={ms.active === 0 ? <Tag tone="warn">Not trained</Tag> : ms.artefacts_present === ms.active && ms.evaluated === ms.active ? <Tag tone="live">Trained · evaluated</Tag> : <Tag tone="warn">Incomplete</Tag>}>
        <div className="grid gap-3 text-[13px] leading-6 text-[color:var(--ink-2)] sm:grid-cols-2">
          <p>
            <strong className="text-[color:var(--fg)]">Training:</strong> {fmtInt(ms.active)} active models, trained {fmtDateTime(ms.trained_at)}; model files present for {fmtInt(ms.artefacts_present)} of {fmtInt(ms.active)}.
            Version{s.price_models.active_versions.length === 1 ? '' : 's'} {s.price_models.active_versions.map(v => v.version).join(', ') || '–'}.
          </p>
          <p>
            <strong className="text-[color:var(--fg)]">Evaluation:</strong> {fmtInt(ms.evaluated)} of {fmtInt(ms.active)} have stored walk-forward metrics; a naive baseline was selected for {fmtInt(ms.baseline_selected)}.
            {' '}{fmtInt(ms.predictions_current)} of {fmtInt(ms.active)} forecasts use the newest completed candle; {fmtInt(s.price_models.predictions_stored)} predictions stored, latest {fmtDateTime(s.price_models.latest_prediction_at)}.
          </p>
        </div>
      </Panel>

      {/* ── coverage ── */}
      <Panel title="Candle coverage per coin" sub="Completed UTC days stored per provider. Missing days are counted, never filled.">
        <div className="max-h-[360px] overflow-auto">
          <table className="data-table">
            <thead><tr><th>Coin</th><th>Provider</th><th>First day</th><th>Last day</th><th className="num">Days</th><th className="num">Missing</th></tr></thead>
            <tbody>
              {s.candles.coverage.map(c => (
                <tr key={`${c.symbol}-${c.provider}`}><td className="font-semibold">{c.symbol}</td><td>{PROVIDER_NAMES[c.provider] ?? c.provider}</td>
                  <td className="font-mono">{c.first}</td><td className="font-mono">{c.last}</td><td className="num">{fmtInt(c.n)}</td>
                  <td className={`num ${c.missing_days ? 'text-[color:var(--warn)]' : ''}`}>{fmtInt(c.missing_days)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
