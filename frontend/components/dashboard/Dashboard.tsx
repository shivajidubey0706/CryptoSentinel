'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { useSWRConfig } from 'swr';
import { MarketSection } from '@/components/dashboard/MarketSection';
import { NewsPanel } from '@/components/dashboard/NewsPanel';
import { ErrorBox, Loading, StatusTag, Tag } from '@/components/dashboard/Panel';
import { PredictionSection } from '@/components/dashboard/PredictionSection';
import { SentimentSection } from '@/components/dashboard/SentimentSection';
import { Button } from '@/components/ui';
import {
  ENGINE_LABELS,
  useApi,
  type AssetSummary,
  type AssetsResponse,
  type ForecastResponse,
  type ResearchStatus,
  type SentimentDailyResponse,
  type StatusResponse,
} from '@/lib/api';
import { fmtDate, fmtDateTime, fmtInt, fmtPct, fmtSigned, fmtUsd, toneClass } from '@/lib/format';

const PRESETS = [
  { id: '3M', days: 91 },
  { id: '6M', days: 182 },
  { id: '1Y', days: 365 },
  { id: '2Y', days: 730 },
  { id: 'All', days: null },
] as const;
type PresetId = (typeof PRESETS)[number]['id'] | 'custom';

function shiftDate(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

export type Range = { start: string | null; end: string | null };

/** What the dashboard shows that only changes when the server stores new data. */
export function dataVersionOf(r: ResearchStatus): string {
  return Object.entries(r.assets).map(([sym, a]) => `${sym}:${a.prices?.last_day ?? '-'}:${a.forecast?.data_day ?? '-'}`).sort().join('|');
}

export function Dashboard() {
  const assets = useApi<AssetsResponse>('/assets');
  const status = useApi<StatusResponse>('/status', { refreshInterval: 30000 });
  const research = useApi<ResearchStatus>('/research/status', { refreshInterval: d => (d?.updating ? 10000 : 60000) });
  const [symbol, setSymbol] = useState('BTC');
  const [preset, setPreset] = useState<PresetId>('1Y');
  const [custom, setCustom] = useState<Range>({ start: null, end: null });

  const asset: AssetSummary | undefined = assets.data?.assets.find(a => a.symbol === symbol);
  const lastDate = asset?.last_date;
  const presetDays = PRESETS.find(x => x.id === preset)?.days ?? null;
  const range: Range =
    preset === 'custom' ? custom : !lastDate || presetDays === null ? { start: null, end: null } : { start: shiftDate(lastDate, presetDays), end: null };
  const customInvalid = preset === 'custom' && !!custom.start && !!custom.end && custom.start > custom.end;

  const fresh = research.data?.assets[symbol];
  // When a background update finishes, show its results without a reload.
  const updating = research.data?.updating ?? false;
  const { mutate } = useSWRConfig();
  const wasUpdating = useRef(false);
  useEffect(() => {
    if (wasUpdating.current && !updating) mutate(key => typeof key === 'string' && key !== '/research/status');
    wasUpdating.current = updating;
  }, [updating, mutate]);
  // Newer stored data can also arrive without this page seeing "updating" (an
  // update between two polls, or one another tab started): reload as soon as
  // the server reports a newer candle day or forecast for any asset.
  const dataVersion = research.data ? dataVersionOf(research.data) : null;
  const lastVersion = useRef<string | null>(null);
  useEffect(() => {
    if (dataVersion === null) return;
    if (lastVersion.current !== null && lastVersion.current !== dataVersion) mutate(key => typeof key === 'string' && key !== '/research/status');
    lastVersion.current = dataVersion;
  }, [dataVersion, mutate]);

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-[80ch]">
          <div className="kicker">Research dashboard</div>
          <h1 className="mt-1.5 text-[26px] font-semibold leading-tight tracking-[-0.02em] sm:text-[30px]">
            Does aggregated daily sentiment predict 1–3 day crypto returns?
          </h1>
          <p className="mt-2 text-[14px] leading-6 text-[color:var(--ink-3)]">
            Crypto news headlines are collected and scored, aggregated per asset and UTC day, and tested against momentum and
            volatility in walk-forward forecasts. <Link href="/methodology" className="text-[color:var(--accent-text)] hover:underline">How it works →</Link>
          </p>
        </div>
        <div className="flex items-center gap-2">
          {updating && <Tag tone="observed">Updating…</Tag>}
          {fresh && <StatusTag status={fresh.status} />}
        </div>
      </header>

      {/* Controls: asset + date range, in one row above everything they filter */}
      <div className="panel flex flex-wrap items-center gap-x-5 gap-y-3 p-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="text-[12px] font-semibold text-[color:var(--ink-3)]">Asset</span>
          <div className="seg" role="group" aria-label="Asset">
            {(assets.data?.assets ?? [{ symbol: 'BTC' }, { symbol: 'ETH' }, { symbol: 'SOL' }]).map(a => (
              <button key={a.symbol} type="button" aria-pressed={symbol === a.symbol} onClick={() => setSymbol(a.symbol)}>
                {a.symbol}
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[12px] font-semibold text-[color:var(--ink-3)]">Range</span>
          <div className="seg" role="group" aria-label="Date range">
            {PRESETS.map(p => (
              <button key={p.id} type="button" aria-pressed={preset === p.id} onClick={() => setPreset(p.id)}>
                {p.id}
              </button>
            ))}
            <button type="button" aria-pressed={preset === 'custom'} onClick={() => { setCustom(range); setPreset('custom'); }}>
              Custom
            </button>
          </div>
          {preset === 'custom' && (
            <span className="flex flex-wrap items-center gap-2">
              <input type="date" aria-label="Start date" className="field" value={custom.start ?? ''} min={asset?.first_date} max={research.data?.now.slice(0, 10)}
                onChange={e => setCustom(c => ({ ...c, start: e.target.value || null }))} />
              <span className="text-[color:var(--ink-3)]">to</span>
              <input type="date" aria-label="End date" className="field" value={custom.end ?? ''} min={asset?.first_date} max={research.data?.now.slice(0, 10)}
                onChange={e => setCustom(c => ({ ...c, end: e.target.value || null }))} />
            </span>
          )}
        </div>
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => mutate(key => typeof key === 'string')}>
            Reload data
          </Button>
        </div>
      </div>
      {customInvalid && <ErrorBox error={new Error('Start date must be on or before the end date.')} />}

      {assets.error ? (
        <ErrorBox error={assets.error} onRetry={() => assets.mutate()} />
      ) : !assets.data ? (
        <Loading height={130} />
      ) : (
        <>
          <Overview asset={asset} status={status.data} research={research.data} />
          <Freshness symbol={symbol} data={research.data} error={research.error} retry={() => research.mutate()} />
          <NewsPanel symbol={symbol} status={fresh?.news.status} />
        </>
      )}

      {!customInvalid && (
        <>
          <MarketSection symbol={symbol} range={range} assets={assets.data?.assets ?? []} onSelect={setSymbol} />
          <SentimentSection symbol={symbol} range={range} />
          <PredictionSection symbol={symbol} />
        </>
      )}
    </div>
  );
}

function Card({ label, tag, children, foot }: { label: string; tag?: React.ReactNode; children: React.ReactNode; foot?: React.ReactNode }) {
  return (
    <div className="panel flex min-w-0 flex-col gap-1.5 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-semibold text-[color:var(--ink-3)]">{label}</span>
        {tag}
      </div>
      <div className="min-w-0">{children}</div>
      {foot != null && <div className="mt-auto text-[11.5px] leading-5 text-[color:var(--ink-3)]">{foot}</div>}
    </div>
  );
}

const ROWS = [
  ['prices', 'Daily closes'],
  ['news', 'News headlines'],
  ['forecast', 'Forecasts'],
] as const;

/** What is current, from the stored data itself. */
function Freshness({ symbol, data, error, retry }: { symbol: string; data: ResearchStatus | undefined; error?: Error; retry: () => void }) {
  if (error) return <ErrorBox error={error} onRetry={retry} />;
  const a = data?.assets[symbol];
  if (!data || !a) return <Loading height={120} />;
  const detail = {
    prices: a.prices.last_day ? <>UTC close of {fmtDate(a.prices.last_day)} from {a.prices.source}{a.prices.updated_at && <>, received {fmtDateTime(a.prices.updated_at)}</>}</> : 'No prices stored',
    news: a.news.newest_at ? <>Newest headline {fmtDateTime(a.news.newest_at)}. Sources last answered {data.news_last_success_at ? fmtDateTime(data.news_last_success_at) : 'never'}. {fmtInt(a.news.last_7_days.total)} analysed in the last 7 days, {fmtInt(a.news.total)} in total</> : 'No headlines stored',
    forecast: a.forecast.data_day ? <>Made from the close of {fmtDate(a.forecast.data_day)}. Models trained {fmtDateTime(data.model?.trained_at)}</> : 'No forecast yet',
  };
  const failed = data.news_sources.filter(s => s.status === 'error');
  return (
    <section className="panel p-4" aria-label="Data status">
      <dl className="grid gap-x-6 gap-y-2.5 lg:grid-cols-3">
        {ROWS.map(([key, label]) => (
          <div key={key} className="min-w-0">
            <dt className="flex items-center gap-2 text-[12.5px] font-semibold">{label} <StatusTag status={a[key].status} /></dt>
            <dd className="mt-1 text-[12px] leading-5 text-[color:var(--ink-3)]">{detail[key]}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-[11.5px] leading-5 text-[color:var(--ink-3)]">
        Live: newest completed UTC day, or news confirmed by a source within 6 hours. Cached: recent but not confirmed. Stale: older than that. Historical: over 30 days old.
        {failed.length > 0 && <> Not answering at the last attempt: {failed.map(s => s.source.replace('rss:', '')).join(', ')}.</>}
        {!data.collecting && <> Automatic updates are switched off on this server.</>}
      </p>
    </section>
  );
}

function Overview({ asset, status, research }: { asset: AssetSummary | undefined; status: StatusResponse | undefined; research: ResearchStatus | undefined }) {
  const symbol = asset?.symbol ?? 'BTC';
  const forecast = useApi<ForecastResponse>(asset?.has_data ? `/forecasts/${symbol}/latest` : null);
  const lastDay = asset?.last_date;
  const sent = useApi<SentimentDailyResponse>(lastDay ? `/sentiment/${symbol}/daily?start=${shiftDate(lastDay, 6)}` : null);
  const latestSent = sent.data?.rows.filter(r => r.n_records > 0).at(-1);
  const h1 = forecast.data?.horizons['1']?.primary;
  const h3 = forecast.data?.horizons['3']?.primary;
  const run = status?.latest_model_run;
  const fresh = research?.assets[symbol];
  const today = research?.now.slice(0, 10);

  if (asset && !asset.has_data) {
    return (
      <div className="panel p-5 text-[14px] text-[color:var(--ink-2)]">
        <strong>{asset.name} ({asset.symbol})</strong> has no stored prices yet. They appear after the next successful update (see <Link className="text-[color:var(--accent-text)] hover:underline" href="/status">Data & model status</Link>).
      </div>
    );
  }

  const fc = (f: typeof h1, h: number) =>
    f ? (
      <Card label={`Predicted ${h}-day return`} tag={forecast.data?.status === 'live' ? <Tag tone="model">Model forecast</Tag> : <StatusTag status={forecast.data?.status ?? 'unavailable'} />}
        foot={<>{f.label} · made {fmtDate(f.feature_date)} for close of {fmtDate(f.target_date)}{f.is_primary && (f.model_name === 'zero' || f.model_name === 'hist_mean') ? ' · no trained model beat this baseline' : ''}</>}>
        <div className={`font-mono text-[22px] font-semibold tnum ${toneClass(f.predicted_return)}`}>{fmtPct(f.predicted_return, 2)}</div>
        <div className="text-[12px] text-[color:var(--ink-3)]">
          Scenario {fmtUsd(f.predicted_price)}
          {f.lower_return != null && f.upper_return != null && <> · 80% range {fmtPct(f.lower_return, 1)} to {fmtPct(f.upper_return, 1)}</>}
        </div>
      </Card>
    ) : (
      <Card label={`Predicted ${h}-day return`} tag={<Tag tone="model">Model forecast</Tag>}>
        <div className="text-[13px] text-[color:var(--ink-3)]">{forecast.error ? forecast.error.message : forecast.isLoading ? 'Loading…' : 'No forecast yet'}</div>
      </Card>
    );

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
      <Card label="Selected asset" foot={<>Daily close data {fmtDate(asset?.first_date)} – {fmtDate(asset?.last_date)} ({fmtInt(asset?.n_days)} days)</>}>
        <div className="text-[20px] font-semibold">{asset?.name}</div>
        <div className="font-mono text-[12px] text-[color:var(--ink-3)]">{symbol} / USD</div>
      </Card>
      <Card label="Latest daily close" tag={fresh && <StatusTag status={fresh.prices.status} />}
        foot={<>UTC close of {fmtDate(asset?.last_date)} · source {asset?.source}</>}>
        <div className="font-mono text-[22px] font-semibold tnum">{fmtUsd(asset?.last_close)}</div>
        <div className={`font-mono text-[12.5px] tnum ${toneClass(asset?.change_1d)}`}>{fmtPct(asset?.change_1d)} vs previous close</div>
      </Card>
      <Card label="Latest news sentiment" tag={fresh && <StatusTag status={fresh.news.status} />}
        foot={latestSent ? <>{fmtDate(latestSent.date)}{latestSent.date === today ? ' (day not finished)' : ''} · {fmtInt(latestSent.n_records)} headlines · {ENGINE_LABELS[sent.data?.engine ?? ''] ?? sent.data?.engine}</> : 'No headlines in the last 7 days'}>
        <div className={`font-mono text-[22px] font-semibold tnum ${toneClass(latestSent?.sent_mean)}`}>{fmtSigned(latestSent?.sent_mean)}</div>
        <div className="text-[12px] text-[color:var(--ink-3)]">scale −1 (negative) to +1 (positive)</div>
      </Card>
      {fc(h1, 1)}
      {fc(h3, 3)}
      <Card label="Model status" tag={status?.training_in_progress || status?.pipeline.running ? <Tag tone="warn">Running</Tag> : run?.status === 'completed' ? <Tag tone="live">Trained</Tag> : <Tag tone="warn">Not trained</Tag>}
        foot={<>Retrained weekly · <Link href="/status" className="hover:underline">details</Link></>}>
        <div className="text-[13px] leading-5 text-[color:var(--ink-2)]">Trained {fmtDateTime(run?.created_at)}</div>
        <div className="text-[12px] text-[color:var(--ink-3)]">Data updated {fmtDateTime(fresh?.prices.updated_at)}</div>
      </Card>
    </div>
  );
}
