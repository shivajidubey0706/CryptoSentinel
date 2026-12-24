'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { CandleChart, RANGES, type RangeId } from '@/components/charts/CandleChart';
import { TimeSeriesChart, type SeriesSpec } from '@/components/charts/TimeSeriesChart';
import { Empty, ErrorBox, Loading, Panel, Tag } from '@/components/dashboard/Panel';
import { ChartSkeleton, StatTilesSkeleton } from '@/components/ui';
import { Change, CoinIcon, FlashValue, FreshnessBadge, SnapshotNotice, StaleNotice, StatTile, WatchStar, useWatchlist } from '@/components/market/bits';
import { ForecastCard } from '@/components/predictions/ForecastCard';
import { useApi } from '@/lib/api';
import { fmtDate, fmtDateTime, fmtInt, fmtNum, fmtPct, fmtUsd } from '@/lib/format';
import type { CoinDetail, HistoryResponse, PredictionDetail } from '@/lib/market';
import { PROVIDER_NAMES } from '@/lib/market';

function shift(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}
const fmtSupply = (v: number | null | undefined) => (v == null ? '–' : new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(v));

export function CoinDetailView({ symbol }: { symbol: string }) {
  const detail = useApi<CoinDetail>(`/market/coins/${symbol}`, { refreshInterval: 60_000 });
  const history = useApi<HistoryResponse>(`/market/coins/${symbol}/history`);
  const preds = useApi<PredictionDetail>(`/predictions/${symbol}`);
  const watch = useWatchlist();
  const [range, setRange] = useState<RangeId>('1Y');
  const [overlays, setOverlays] = useState(true);

  const rows = history.data?.rows;
  const visible = useMemo(() => {
    if (!rows?.length) return [];
    const days = RANGES.find(r => r.id === range)?.days;
    if (days == null) return rows;
    const from = shift(rows[rows.length - 1].date, days);
    return rows.filter(r => r.date >= from);
  }, [rows, range]);
  const rsiSeries = useMemo<SeriesSpec[]>(() => [{ id: 'rsi', label: 'RSI 14', kind: 'line', color: 'var(--series-1)', data: visible.map(r => ({ time: r.date, value: r.rsi_14 })) }], [visible]);
  const macdSeries = useMemo<SeriesSpec[]>(() => [
    { id: 'hist', label: 'MACD histogram', kind: 'histogram', color: 'var(--ink-3)', colorFor: v => (v >= 0 ? 'rgb(var(--up-rgb)/0.6)' : 'rgb(var(--down-rgb)/0.6)'), data: visible.map(r => ({ time: r.date, value: r.macd_hist })) },
    { id: 'macd', label: 'MACD', kind: 'line', color: 'var(--series-1)', lineWidth: 1, data: visible.map(r => ({ time: r.date, value: r.macd })) },
    { id: 'sig', label: 'Signal', kind: 'line', color: 'var(--series-2)', lineWidth: 1, data: visible.map(r => ({ time: r.date, value: r.macd_signal })) },
  ], [visible]);
  const ddSeries = useMemo<SeriesSpec[]>(() => [{ id: 'dd', label: 'Drawdown from running peak', kind: 'area', color: 'var(--series-1)', data: visible.map(r => ({ time: r.date, value: r.drawdown })) }], [visible]);

  if (detail.error && !detail.data) return <ErrorBox error={detail.error} onRetry={() => detail.mutate()} />;
  const d = detail.data;
  if (!d) return <div className="space-y-4"><StatTilesSkeleton /><ChartSkeleton height={420} label="Loading coin data" /></div>;

  const p = d.price;
  const m = d.market;
  const ex = d.exchange_volume;
  const quote = d.last_candle?.quote_currency ?? 'USDT';

  return (
    <div className="space-y-5">
      <nav aria-label="Breadcrumb" className="text-[12.5px] text-[color:var(--ink-3)]">
        <Link href="/markets" className="hover:text-[color:var(--fg)]">Markets</Link> <span aria-hidden>/</span> {d.name}
      </nav>
      {p?.freshness === 'stale' && <StaleNotice when={p.as_of} />}
      <SnapshotNotice markets={[m]} />

      <header className="panel flex flex-wrap items-center justify-between gap-4 p-4 sm:p-5">
        <div className="flex min-w-0 items-center gap-3">
          <CoinIcon src={d.image_url} symbol={d.symbol} size={40} />
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-[24px] font-semibold tracking-[-0.02em]">
              {d.name} <span className="font-mono text-[14px] text-[color:var(--ink-3)]">{d.symbol}</span>
              {m?.market_cap_rank != null && <Tag tone="observed">Rank #{m.market_cap_rank}</Tag>}
            </h1>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-[color:var(--ink-3)]">
              {p ? <FreshnessBadge freshness={p.freshness} asOf={p.as_of} age={p.age_seconds} provider={p.provider} /> : <FreshnessBadge freshness="missing" />}
              {p && <span>{p.kind} · {p.pair ?? PROVIDER_NAMES[p.provider]}</span>}
            </div>
          </div>
          <WatchStar symbol={d.symbol} watch={watch} />
        </div>
        <div className="text-right">
          <div className="font-mono text-[28px] font-semibold tnum">
            {p ? <FlashValue value={p.value} className="px-1">{fmtUsd(p.value)}</FlashValue> : '–'}
            {p && <span className="ml-1 text-[12px] text-[color:var(--ink-3)]">{p.quote_currency}</span>}
          </div>
          <div className="text-[13px]"><Change value={p?.change_pct_24h} /> <span className="text-[color:var(--ink-3)]">24 h · range {fmtUsd(p?.low_24h)} – {fmtUsd(p?.high_24h)}</span></div>
        </div>
      </header>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatTile label="Market cap" value={fmtUsd(m?.market_cap_usd, { compact: true })} foot={`FDV ${fmtUsd(m?.fdv_usd, { compact: true })} · CoinGecko`} />
        <StatTile label="Volume 24 h, all exchanges" value={fmtUsd(m?.volume_24h_usd, { compact: true })} foot="Reported to CoinGecko" />
        <StatTile label={`Volume 24 h, ${ex ? PROVIDER_NAMES[ex.provider] : 'exchange'}`} value={ex ? `${fmtUsd(ex.quote_volume_24h, { compact: true })}` : '–'}
          foot={ex ? `${fmtSupply(ex.base_volume_24h)} ${d.symbol} traded on ${ex.pair}` : 'No exchange ticker'} />
        <StatTile label="Executed trades 24 h" value={fmtInt(ex?.trade_count_24h)} foot={ex?.trade_count_24h != null ? `${ex.pair} only` : 'Not reported by this source'} />
        <StatTile label="Circulating supply" value={fmtSupply(m?.circulating_supply)} foot={`Total ${fmtSupply(m?.total_supply)} · max ${m?.max_supply ? fmtSupply(m.max_supply) : 'none'}`} />
        <StatTile label="All-time high" value={fmtUsd(m?.ath)} foot={m?.ath_date ? `${fmtDate(m.ath_date)} · ${fmtPct(m.ath && p ? p.value / m.ath - 1 : null, 1)} from ATH` : '–'} />
      </div>

      <Panel title="Price history" sub={<>Completed UTC-day candles ({history.data ? `${fmtInt(history.data.total)} days` : '…'}) from {d.data_quality.providers ? Object.keys(d.data_quality.providers).map(x => PROVIDER_NAMES[x] ?? x).join(', ') : '–'}; the running day is not included. Volume is this exchange pair&apos;s volume in {quote}.</>}
        actions={
          <>
            <div className="seg" role="group" aria-label="Chart range">
              {RANGES.map(r => <button key={r.id} type="button" aria-pressed={range === r.id} onClick={() => setRange(r.id)}>{r.id}</button>)}
            </div>
            <label className="flex items-center gap-1.5 text-[12px] text-[color:var(--ink-2)]">
              <input type="checkbox" checked={overlays} onChange={e => setOverlays(e.target.checked)} /> Moving averages
            </label>
          </>
        }>
        {history.error ? <ErrorBox error={history.error} onRetry={() => history.mutate()} />
          : !rows ? <ChartSkeleton height={380} label="Loading price history" />
            : rows.length === 0 ? <Empty title="No candles stored yet" />
              : <CandleChart rows={rows} range={range} showOverlays={overlays} quote={quote} />}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Momentum indicators" sub="RSI(14) and MACD(12, 26, 9) on daily closes. Conventional readings (RSI above 70 'overbought', below 30 'oversold') are not reliable predictions.">
          {visible.length ? (
            <div className="space-y-4">
              <TimeSeriesChart ariaLabel={`${symbol} RSI`} series={rsiSeries} format={v => v.toFixed(0)} height={130} />
              <TimeSeriesChart ariaLabel={`${symbol} MACD`} series={macdSeries} format={v => fmtNum(v, 2)} height={130} zeroLine />
            </div>
          ) : <Loading height={280} />}
        </Panel>
        <Panel title="What the data shows" sub={d.summary.note ?? 'Descriptive summary of recent behaviour.'}>
          {d.summary.available ? (
            <ul className="space-y-2.5 text-[14px] leading-6 text-[color:var(--ink-2)]">
              {d.summary.facts?.map(f => <li key={f} className="flex gap-2"><span aria-hidden className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[color:var(--accent)]" />{f}</li>)}
              <li className="text-[12px] text-[color:var(--ink-3)]">As of the close of {fmtDate(d.summary.as_of)} (UTC).</li>
            </ul>
          ) : <Empty title="Not enough history for a summary" />}
        </Panel>
      </div>

      <RiskPanel d={d} ddSeries={ddSeries} />

      <Panel title="Model forecasts" sub="From the price models; see the full evaluation on the Predictions and Models pages."
        actions={<Link href={`/predictions?coin=${symbol}`} className="text-[12.5px] text-[color:var(--accent-text)] hover:underline">Full prediction view →</Link>}>
        {preds.error ? <ErrorBox error={preds.error} /> : !preds.data ? <Loading height={160} /> : (
          <div className="grid gap-4 md:grid-cols-2">
            {Object.values(preds.data.horizons).map(h => <ForecastCard key={h.horizon} h={h} compact />)}
          </div>
        )}
      </Panel>

      <p className="text-[12px] leading-5 text-[color:var(--ink-3)]">
        Data quality: {fmtInt(d.data_quality.days)} daily candles from {fmtDate(d.data_quality.first)} to {fmtDate(d.data_quality.last)}, {fmtInt(d.data_quality.missing_days)} missing days
        {d.data_quality.extreme_moves ? `, ${d.data_quality.extreme_moves} day(s) with a move larger than ±100% flagged for review` : ''}.
        Market snapshot {m ? fmtDateTime(m.as_of) : 'unavailable'}. {d.attribution ? Object.values(d.attribution).join(' · ') : ''}
      </p>
    </div>
  );
}

function RiskPanel({ d, ddSeries }: { d: CoinDetail; ddSeries: SeriesSpec[] }) {
  const r = d.risk;
  if (!r.available) return <Panel title="Risk"><Empty title="Not enough history" description={r.reason} /></Panel>;
  return (
    <Panel title="Risk analytics" sub={`Backward-looking measures from daily closes since ${fmtDate(r.history_start)}. They describe the past and do not predict future losses.`}>
      <div className="grid gap-5 lg:grid-cols-[1fr_1.1fr]">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px]">
          {[
            ['Volatility, 30 d (annualised)', fmtPct(r.vol_30d_ann, 1, false)],
            ['Volatility, 1 y (annualised)', fmtPct(r.vol_365d_ann, 1, false)],
            ['Maximum drawdown', `${fmtPct(r.max_drawdown, 1)} (${fmtDate(r.max_drawdown_peak)} → ${fmtDate(r.max_drawdown_trough)})`],
            ['Current drawdown from peak', fmtPct(r.current_drawdown, 1)],
            ['1-day VaR 95% (last year)', fmtPct(r.var_95_1d != null ? -r.var_95_1d : null, 2)],
            ['1-day CVaR 95%', fmtPct(r.cvar_95_1d != null ? -r.cvar_95_1d : null, 2)],
            ['Beta to BTC (1 y)', r.beta_to_btc != null ? fmtNum(r.beta_to_btc, 2) : d.symbol === 'BTC' ? '1 (is BTC)' : '–'],
            ['Correlation with BTC (1 y)', r.corr_to_btc != null ? fmtNum(r.corr_to_btc, 2) : '–'],
            ['Best day', `${fmtPct(r.best_day?.return, 1)} · ${fmtDate(r.best_day?.date)}`],
            ['Worst day', `${fmtPct(r.worst_day?.return, 1)} · ${fmtDate(r.worst_day?.date)}`],
          ].map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="text-[11.5px] text-[color:var(--ink-3)]">{k}</dt>
              <dd className="font-mono tnum text-[color:var(--fg)]">{v}</dd>
            </div>
          ))}
        </dl>
        <TimeSeriesChart ariaLabel={`${d.symbol} drawdown`} series={ddSeries} format={v => fmtPct(v, 0)} height={200} />
      </div>
      {r.scenarios && r.scenarios.length > 0 && (
        <div className="mt-5 overflow-x-auto">
          <table className="data-table">
            <caption className="mb-2 text-left text-[12px] text-[color:var(--ink-3)]">{r.scenario_note}</caption>
            <thead><tr><th>Window</th><th className="num">Worst move</th><th>Ended</th><th className="num">Price if repeated</th><th className="num">5th percentile move</th><th className="num">Price at 5th pct.</th></tr></thead>
            <tbody>
              {r.scenarios.map(s => (
                <tr key={s.horizon_days}>
                  <td>{s.horizon_days} day{s.horizon_days > 1 ? 's' : ''}</td>
                  <td className="num text-[color:var(--down)]">{fmtPct(s.worst_return, 1)}</td>
                  <td>{fmtDate(s.worst_window_end)}</td>
                  <td className="num">{fmtUsd(s.price_if_worst_repeats)}</td>
                  <td className="num">{fmtPct(s.p05_return, 1)}</td>
                  <td className="num">{fmtUsd(s.price_if_p05)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
