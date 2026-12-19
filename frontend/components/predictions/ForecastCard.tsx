'use client';

import { Tag } from '@/components/dashboard/Panel';
import { fmtDate, fmtDateTime, fmtPct, fmtUsd, toneClass } from '@/lib/format';
import type { HorizonPrediction } from '@/lib/market';
import { MODEL_NAMES } from '@/lib/market';

const CHECK_LABELS: Record<string, string> = {
  beats_no_change_on_validation: 'Significantly more accurate than no-change on validation data (DM test, p < 0.05)',
  significant_on_test: 'Significantly more accurate than no-change on the test year (DM test, p < 0.05)',
  backtest_beats_buy_and_hold_on_test: 'Cost-aware backtest beats buy-and-hold on the test year',
  backtest_beats_cash_on_test: 'Cost-aware backtest earns more than holding cash on the test year',
};

export function SignalBox({ h }: { h: HorizonPrediction }) {
  const s = h.signal;
  if (!s) return null;
  const supported = s.status === 'research_signal';
  return (
    <div className={`rounded-xl border px-3.5 py-3 text-[13px] leading-6 ${supported ? 'border-[rgb(var(--accent-rgb)/0.4)] bg-[rgb(var(--accent-rgb)/0.06)]' : 'border-[color:var(--line)] bg-[rgb(var(--fg-rgb)/0.02)]'}`}>
      <div className="flex items-center gap-2 font-semibold text-[color:var(--fg)]">
        Research signal: {supported ? (s.stance === 'model_favours_holding' ? 'model favours holding' : 'model favours cash') : 'none'}
      </div>
      <p className="text-[color:var(--ink-2)]">{s.message}</p>
      <ul className="mt-2 space-y-1">
        {Object.entries(s.checks).map(([k, ok]) => (
          <li key={k} className="flex gap-2 text-[12.5px]">
            <span aria-hidden className={ok ? 'text-[color:var(--up)]' : 'text-[color:var(--down)]'}>{ok ? '✓' : '✗'}</span>
            <span className="text-[color:var(--ink-2)]">{CHECK_LABELS[k] ?? k}<span className="sr-only">: {ok ? 'passed' : 'failed'}</span></span>
          </li>
        ))}
      </ul>
      {s.dm_test?.stat != null && (
        <p className="mt-1.5 text-[11.5px] text-[color:var(--ink-3)]">
          Diebold–Mariano on test: statistic {s.dm_test.stat.toFixed(2)} ({s.dm_test.stat < 0 ? 'model more accurate' : 'model less accurate'}), p = {s.dm_test.p_value?.toFixed(3)}. Round-trip cost assumed {fmtPct(s.round_trip_cost, 2, false)}.
        </p>
      )}
    </div>
  );
}

/** Shown whenever a forecast was not made from the newest completed candle. */
export function StaleForecast({ h }: { h: HorizonPrediction }) {
  const f = h.forecast;
  if (!f || (f.status !== 'stale' && !h.problem)) return null;
  return (
    <p role="status" className="rounded-lg bg-[rgb(var(--warn-rgb)/0.1)] px-3 py-2 text-[12.5px] leading-5 text-[color:var(--ink-2)]">
      <strong className="text-[color:var(--warn)]">Stale forecast.</strong>{' '}
      It was made from the {fmtDate(f.feature_date)} close{f.days_behind > 0 && <>, {f.days_behind} day{f.days_behind === 1 ? '' : 's'} behind the latest completed day ({fmtDate(f.expected_feature_date)})</>}. Do not read it as a view of today&apos;s price.
      {h.problem && <> {h.problem}</>}
    </p>
  );
}

export function ForecastCard({ h, compact = false }: { h: HorizonPrediction; compact?: boolean }) {
  const title = h.horizon === 1 ? 'Next 1 day' : `Next ${h.horizon} days`;
  if (!h.available || !h.forecast || !h.model) {
    return (
      <div className="panel p-4">
        <div className="flex items-center justify-between"><span className="text-[13px] font-semibold">{title}</span><Tag tone="warn">{h.available ? 'Unavailable' : 'No model'}</Tag></div>
        <p className="mt-2 text-[13px] text-[color:var(--ink-3)]">{h.reason ?? h.problem ?? 'No forecast available.'}</p>
      </div>
    );
  }
  const f = h.forecast;
  const ev = h.evaluation;
  const ratio = ev?.selected_regressor.test && ev.no_change_baseline.test ? ev.selected_regressor.test.rmse / ev.no_change_baseline.test.rmse : null;
  return (
    <div className="panel flex flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-semibold">{title}</span>
        {f.status === 'stale' ? <Tag tone="warn">Stale</Tag> : <Tag tone="model">Model estimate</Tag>}
      </div>
      <StaleForecast h={h} />
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <span className={`font-mono text-[26px] font-semibold tnum ${toneClass(f.predicted_return)}`}>{fmtPct(f.predicted_return, 2)}</span>
        <span className="font-mono text-[14px] text-[color:var(--ink-2)] tnum">≈ {fmtUsd(f.predicted_price)}</span>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[12.5px] leading-5 [&>dd]:text-right [&>dd]:text-[color:var(--ink-2)] [&>dt]:text-[color:var(--ink-3)]">
        <dt>Reference price</dt><dd><span className="font-mono tnum">{fmtUsd(f.reference_price)}</span> · close of {fmtDate(f.feature_date)}</dd>
        <dt>Forecast for</dt><dd>close of {fmtDate(f.target_date)}, UTC</dd>
        <dt>80% range</dt><dd><span className="font-mono tnum">{fmtUsd(f.lower_price)} – {fmtUsd(f.upper_price)}</span> ({fmtPct(f.lower_return, 1)} to {fmtPct(f.upper_return, 1)})</dd>
        <dt>Model trained</dt><dd>{fmtDateTime(h.model.created_at)}{h.model.trained_through && <> on data to {fmtDate(h.model.trained_through)}</>}</dd>
      </dl>
      <div className="text-[12.5px] text-[color:var(--ink-2)]">
        Probability of a rise: <span className="font-mono">{fmtPct(f.p_up, 0, false)}</span>
        {f.classifier_is_baseline && <span className="text-[color:var(--ink-3)]"> (historical base rate: no direction model beat it)</span>}
      </div>
      {f.baseline_selected && (
        <p className="rounded-lg bg-[rgb(var(--warn-rgb)/0.08)] px-3 py-2 text-[12.5px] leading-5 text-[color:var(--ink-2)]">
          <strong>{MODEL_NAMES[f.regressor]} selected.</strong> No machine-learning model beat it by a statistically significant margin on validation data, so this forecast is the baseline itself.
          {f.constant_forecast && <> The predicted change stays the same until the next retraining; only the reference price follows the market.</>}
        </p>
      )}
      {!compact && <SignalBox h={h} />}
      <p className="mt-auto text-[11.5px] leading-5 text-[color:var(--ink-3)]">
        {MODEL_NAMES[f.regressor]} · model {h.model.version}
        {ratio != null && <> · test-year error {Math.abs(ratio - 1) < 0.001 ? 'about the same as' : ratio < 1 ? `${fmtPct(1 - ratio, 1, false)} lower than` : `${fmtPct(ratio - 1, 1, false)} higher than`} predicting no change</>}
      </p>
    </div>
  );
}
