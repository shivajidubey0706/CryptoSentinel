'use client';

import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useMemo, useState } from 'react';
import { ForecastChart } from '@/components/charts/ForecastChart';
import { TimeSeriesChart, type SeriesSpec } from '@/components/charts/TimeSeriesChart';
import { Empty, ErrorBox, Loading, Panel } from '@/components/dashboard/Panel';
import { PageHeader } from '@/components/market/bits';
import { ForecastCard } from '@/components/predictions/ForecastCard';
import { rangeRecord } from '@/components/predictions/PredictionRange';
import { useApi } from '@/lib/api';
import { fmtDate, fmtNum, fmtPct, fmtUsd, toneClass } from '@/lib/format';
import type { ClfMetrics, HorizonPrediction, ModelsResponse, OosResponse, PredictionDetail, PredictionsOverview, RegMetrics } from '@/lib/market';
import { MODEL_NAMES } from '@/lib/market';

/** Viewing this page starts an overdue refresh on the server, so check again
 * soon while any forecast is stale; stop once everything is current. */
const refreshWhileStale = (d?: PredictionsOverview) =>
  d?.coins.some(c => Object.values(c.horizons).some(x => x.forecast?.status === 'stale')) ? 30_000 : 0;

export function PredictionsView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const overview = useApi<PredictionsOverview>('/predictions', { refreshInterval: refreshWhileStale });
  const coin = (params.get('coin') || 'BTC').toUpperCase();
  const detail = useApi<PredictionDetail>(`/predictions/${coin}`, { refreshInterval: d => (d && Object.values(d.horizons).some(h => h.forecast?.status === 'stale') ? 30_000 : 0) });
  const select = (s: string) => router.replace(`${pathname}?coin=${s}`, { scroll: false });
  const models = useApi<ModelsResponse>('/price-models');
  const all = models.data?.models ?? [];
  const stale = (overview.data?.coins ?? []).filter(c => Object.values(c.horizons).some(x => x.forecast?.status === 'stale')).map(c => c.symbol);
  const sigBetter = all.filter(m => m.dm_p_test != null && m.dm_p_test < 0.05 && (m.dm_stat_test ?? 0) < 0).length;

  return (
    <div className="space-y-5">
      <PageHeader kicker="Predictions" title="Price-model forecasts"
        sub={<>How far each coin&apos;s price could move over the next 1 and 7 days, based on the size of recent forecast errors, with the forecast itself and how both performed out of sample. <Link href="/help#methodology" className="text-[color:var(--accent-text)] hover:underline">How they are made →</Link></>} />

      <div className="rounded-xl border border-[rgb(var(--warn-rgb)/0.35)] bg-[rgb(var(--warn-rgb)/0.06)] px-4 py-3 text-[13px] leading-6 text-[color:var(--ink-2)]">
        <strong>Read this first.</strong>{' '}
        {models.data && (sigBetter === 0
          ? <>On the held-out test year, none of the {all.length} models was significantly more accurate than simply predicting “no change”. </>
          : <>On the held-out test year, only {sigBetter} of {all.length} models were significantly more accurate than predicting “no change”. </>)}
        These forecasts cannot reliably tell you where the price is going. The useful part is the 80% range: it shows how large moves of that length have recently been. It is not a guarantee, and about 1 time in 5 the price is expected to end outside it.{' '}
        For research and education, not trading advice. <Link href="/risk" className="underline">Risk disclosure</Link>
      </div>

      {stale.length > 0 && (
        <div role="status" className="rounded-xl border border-[rgb(var(--warn-rgb)/0.4)] bg-[rgb(var(--warn-rgb)/0.07)] px-4 py-2.5 text-[13px] leading-6 text-[color:var(--ink-2)]">
          <strong className="text-[color:var(--warn)]">Stale forecasts</strong> for {stale.length === overview.data?.coins.length ? 'all coins' : stale.join(', ')}: the newest daily candles have not been processed yet. This page checks again every 30 seconds.
        </div>
      )}

      {overview.error ? <ErrorBox error={overview.error} onRetry={() => overview.mutate()} /> : !overview.data ? <Loading height={300} /> : (
        <section className="panel overflow-hidden">
          <div className="max-h-[440px] overflow-auto">
            <table className="coin-table">
              <thead>
                <tr>
                  <th>Coin</th>
                  {overview.data.horizons.map(h => <th key={h} className="num">{h}-day 80% range</th>)}
                  {overview.data.horizons.map(h => <th key={`r${h}`} className="num hidden lg:table-cell">{h}-day error vs no-change</th>)}
                  <th className="hidden lg:table-cell">Signal</th>
                </tr>
              </thead>
              <tbody>
                {overview.data.coins.map(c => (
                  <tr key={c.symbol} onClick={() => select(c.symbol)} aria-selected={c.symbol === coin}
                    className={c.symbol === coin ? '[&>td]:bg-[rgb(var(--accent-rgb)/0.07)]' : ''}>
                    <td><button type="button" className="font-semibold text-[color:var(--fg)] hover:underline" onClick={() => select(c.symbol)}>{c.name}</button> <span className="font-mono text-[11.5px] text-[color:var(--ink-3)]">{c.symbol}</span></td>
                    {overview.data!.horizons.map(h => {
                      const x = c.horizons[String(h)];
                      const f = x?.forecast;
                      const held = all.find(a => a.symbol === c.symbol && a.horizon === h)?.live_interval_coverage_test;
                      return (
                        <td key={h} className="num">
                          {f ? <>
                            <span className="block font-semibold text-[color:var(--fg)]">{fmtPct(f.lower_return, 1)} to {fmtPct(f.upper_return, 1)}</span>
                            <span className="hidden text-[11.5px] text-[color:var(--ink-2)] sm:block">{fmtUsd(f.lower_price)} – {fmtUsd(f.upper_price)}</span>
                            <span className="block text-[11.5px] text-[color:var(--ink-2)]">forecast {fmtPct(f.predicted_return, 2)}</span>
                            {held != null && <span className="block text-[11.5px] text-[color:var(--ink-3)]">range held {fmtPct(held, 0, false)}</span>}
                          </> : '–'}
                        </td>
                      );
                    })}
                    {overview.data!.horizons.map(h => {
                      const x = c.horizons[String(h)];
                      const r = x?.test_rmse && x.test_rmse_no_change ? x.test_rmse / x.test_rmse_no_change - 1 : null;
                      return <td key={`r${h}`} className="num hidden lg:table-cell">{r == null ? '–' : `${r > 0 ? '+' : ''}${(r * 100).toFixed(1)}%`}</td>;
                    })}
                    <td className="hidden lg:table-cell text-[12px]">{Object.values(c.horizons).some(x => x.signal_status === 'research_signal') ? 'Research signal' : 'None supported'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="border-t border-[color:var(--line)] px-4 py-2.5 text-[11.5px] text-[color:var(--ink-3)]">
            “Range held”: share of test-year days on which a range made this way contained the actual close; the aim is 80%. “Error vs no-change”: RMSE of the selected model on the held-out final year relative to always predicting 0%. Positive = worse than no-change; 0% = the model <em>is</em> the no-change baseline.
          </p>
        </section>
      )}

      {detail.error ? <ErrorBox error={detail.error} onRetry={() => detail.mutate()} /> : !detail.data ? <Loading height={420} /> : (
        <div key={coin} className="view-fade space-y-5">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em]">{detail.data.name} <span className="font-mono text-[14px] text-[color:var(--ink-3)]">{coin}</span>
            <Link href={`/coins/${coin}`} className="ml-3 text-[12.5px] font-normal text-[color:var(--accent-text)] hover:underline">Market data →</Link></h2>
          <Panel title="Recent closes and the 80% range" sub="Solid line: what happened. Shaded area: the 80% range, sized so that it would have held 80% of the model's last 365 out-of-sample errors. Dashed line: the forecast. The range does not react to today's news or to a sudden change in volatility.">
            <ForecastChart symbol={coin} horizons={detail.data.horizons} />
          </Panel>
          <div className="grid gap-4 lg:grid-cols-2">
            {Object.values(detail.data.horizons).map(h => <ForecastCard key={h.horizon} h={h} />)}
          </div>
          {Object.values(detail.data.horizons).map(h => <HorizonEvaluation key={h.horizon} symbol={coin} h={h} />)}
          <p className="text-[12px] text-[color:var(--ink-3)]">{detail.data.disclaimer}</p>
        </div>
      )}
    </div>
  );
}

function HorizonEvaluation({ symbol, h }: { symbol: string; h: HorizonPrediction }) {
  const [seg, setSeg] = useState<'test' | 'validation'>('test');
  const oos = useApi<OosResponse>(h.available ? `/price-models/${symbol}/oos?horizon=${h.horizon}&segment=${seg}` : null);
  const reg = h.model?.regressor ?? 'zero';
  const ml = h.model?.best_ml_regressor ?? 'ridge';
  const series = useMemo<SeriesSpec[]>(() => {
    const rows = oos.data?.rows ?? [];
    return [
      { id: 'actual', label: 'Actual return', kind: 'histogram', color: 'var(--ink-3)', colorFor: v => (v >= 0 ? 'rgb(var(--up-rgb)/0.45)' : 'rgb(var(--down-rgb)/0.45)'), data: rows.map(r => ({ time: r.date, value: r.actual })) },
      { id: 'ml', label: `${MODEL_NAMES[ml]} forecast`, kind: 'line', color: 'var(--series-1)', lineWidth: 2, data: rows.map(r => ({ time: r.date, value: r[ml] as number })) },
    ];
  }, [oos.data, ml]);
  if (!h.available || !h.evaluation) return null;
  const ev = h.evaluation;
  const row = (label: string, m: RegMetrics | null | undefined) => (
    <tr key={label}><td>{label}</td><td className="num">{fmtNum(m?.rmse, 4)}</td><td className="num">{fmtNum(m?.mae, 4)}</td>
      <td className="num">{m?.direction_acc != null ? fmtPct(m.direction_acc, 1, false) : '–'}</td><td className="num">{fmtPct(m?.price_mape, 2, false)}</td>
      <td className="num">{fmtNum(m?.rmse_vs_zero, 3)}</td><td className="num">{m ? m.n : '–'}</td></tr>
  );
  const crow = (label: string, m: ClfMetrics | null | undefined) => (
    <tr key={label}><td>{label}</td><td className="num">{fmtPct(m?.accuracy, 1, false)}</td><td className="num">{fmtPct(m?.up_share, 1, false)}</td>
      <td className="num">{m?.precision_up != null ? fmtPct(m.precision_up, 1, false) : '–'}</td><td className="num">{m?.recall_up != null ? fmtPct(m.recall_up, 1, false) : '–'}</td>
      <td className="num">{m?.f1_up != null ? fmtPct(m.f1_up, 1, false) : '–'}</td><td className="num">{fmtNum(m?.roc_auc, 3)}</td><td className="num">{fmtNum(m?.brier, 4)}</td><td className="num">{fmtNum(m?.ece, 3)}</td></tr>
  );
  return (
    <Panel title={`${h.horizon}-day horizon: out-of-sample evaluation`}
      sub={<>Validation {fmtDate(h.model?.validation_range[0])} – {fmtDate(h.model?.validation_range[1])} (used to choose the model) · test {fmtDate(h.model?.test_range[0])} – {fmtDate(h.model?.test_range[1])} (not used to choose the model). Every prediction below came from a model trained only on earlier data.</>}
      actions={<div className="seg" role="group" aria-label="Period">{(['test', 'validation'] as const).map(s => <button key={s} type="button" aria-pressed={seg === s} onClick={() => setSeg(s)}>{s === 'test' ? 'Test year' : 'Validation'}</button>)}</div>}>
      <div className="grid gap-5">
        <div>
          {oos.error ? <ErrorBox error={oos.error} /> : !oos.data ? <Loading height={240} /> : oos.data.rows.length === 0 ? <Empty title="No out-of-sample rows" /> : (
            <TimeSeriesChart ariaLabel={`Actual vs predicted ${h.horizon}-day returns`} series={series} format={v => fmtPct(v, 1)} height={240} zeroLine />
          )}
          <p className="mt-2 text-[11.5px] leading-5 text-[color:var(--ink-3)]">Bars: what actually happened over the next {h.horizon} day(s). Line: the best machine-learning model&apos;s forecast made beforehand. Forecasts hugging zero mean the model found little to predict.</p>
        </div>
        <div className="min-w-0 space-y-4 overflow-x-auto">
          <table className="data-table">
            <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Return forecast ({seg})</caption>
            <thead><tr><th>Model</th><th className="num">RMSE</th><th className="num">MAE</th><th className="num">Direction</th><th className="num" title="Mean absolute percentage error of the implied price">Price MAPE</th><th className="num" title="RMSE relative to always predicting no change; below 1 is better">vs no-change</th><th className="num">n</th></tr></thead>
            <tbody>
              {row(`${MODEL_NAMES[reg]} (selected)`, ev.selected_regressor[seg])}
              {reg !== 'zero' && row('No-change baseline', ev.no_change_baseline[seg])}
              {ml !== reg && row(`${MODEL_NAMES[ml]} (best ML)`, ev.best_ml[seg])}
            </tbody>
          </table>
          <table className="data-table">
            <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Direction (up / down), {seg}</caption>
            <thead><tr><th>Model</th><th className="num">Accuracy</th><th className="num">Up days</th><th className="num">Precision</th><th className="num">Recall</th><th className="num">F1</th><th className="num">AUC</th><th className="num">Brier</th><th className="num" title="Expected calibration error: average gap between predicted and observed frequency">Cal. error</th></tr></thead>
            <tbody>{crow(MODEL_NAMES[h.model?.classifier ?? 'base_rate'], ev.direction[seg])}</tbody>
          </table>
          {ev.interval && (
            <p className="text-[12.5px] leading-5 text-[color:var(--ink-2)]">
              {rangeRecord(ev)
                ? <>80% range coverage on the test year: <span className="font-mono">{fmtPct(ev.interval.live_test_coverage, 1, false)}</span>
                  <span className="text-[color:var(--ink-3)]"> (aim 80%; higher means wider than needed, lower means too narrow).</span></>
                : <>80% range coverage on the test year: not measured for this model version.</>}
            </p>
          )}
          {h.live_track_record && (
            <p className="text-[12.5px] text-[color:var(--ink-2)]">Live track record: {h.live_track_record.n} realised forecasts, MAE {fmtPct(h.live_track_record.mae, 2, false)}, {fmtPct(h.live_track_record.inside_interval, 0, false)} inside their range.</p>
          )}
        </div>
      </div>
      {h.history && h.history.length > 0 && (
        <div className="mt-5 max-h-[260px] overflow-auto">
          <table className="data-table">
            <caption className="mb-1 text-left text-[12px] font-semibold text-[color:var(--ink-2)]">Recent live predictions (stored when made, never edited)</caption>
            <thead><tr><th>Data up to</th><th>Target day</th><th className="num">Predicted</th><th className="num">80% range</th><th className="num">Actual</th><th>Model (version)</th></tr></thead>
            <tbody>
              {h.history.map(p => (
                <tr key={`${p.version}-${p.feature_date}`}>
                  <td className="font-mono">{p.feature_date}</td><td className="font-mono">{p.target_date}</td>
                  <td className={`num ${toneClass(p.predicted_return)}`}>{fmtPct(p.predicted_return, 2)}</td>
                  <td className="num">{fmtPct(p.lower_return, 1)} … {fmtPct(p.upper_return, 1)}</td>
                  <td className={`num ${toneClass(p.realized_return)}`}>{p.realized_return == null ? 'pending' : fmtPct(p.realized_return, 2)}{p.made_before_outcome === false && <span className="text-[color:var(--ink-3)]" title="Stored after the target day had closed, so it is not counted in the track record"> (late)</span>}</td>
                  <td className="text-[12px]">{MODEL_NAMES[p.regressor]} <span className="font-mono text-[10.5px] text-[color:var(--ink-4)]">{p.version.replace(/^pm-/, '').slice(0, 15)}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
