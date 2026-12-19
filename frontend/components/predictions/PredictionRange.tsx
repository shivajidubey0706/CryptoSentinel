'use client';

import { fmtDate, fmtPct, fmtUsd } from '@/lib/format';
import type { HorizonPrediction } from '@/lib/market';

type Evaluation = HorizonPrediction['evaluation'];

/** Test-year results of ranges built exactly like the one shown. Models
 * trained before this was measured have none; another range's coverage is
 * never shown in its place. */
export function rangeRecord(ev: Evaluation) {
  const share = ev?.interval?.live_test_coverage;
  const days = ev?.selected_regressor.test?.n;
  if (share == null || !days) return null;
  return { share, days, hits: Math.round(share * days) };
}

export const coverageWords = (share: number) =>
  share < 0.77 ? 'below the 80% aim, so the range was too narrow' : share > 0.83 ? 'above the 80% aim, so the range was wider than needed' : 'close to the 80% aim';

/** The headline of a forecast: where the close landed 80% of the time in the
 * recent past, with the single-number forecast marked inside it. */
export function PredictionRange({ h }: { h: HorizonPrediction }) {
  const f = h.forecast!;
  const rec = rangeRecord(h.evaluation);
  const test = h.model!.test_range;
  const span = Math.max(Math.abs(f.lower_return), Math.abs(f.upper_return), Math.abs(f.predicted_return)) * 1.2 || 0.01;
  const at = (r: number) => `${((r + span) / (2 * span)) * 100}%`;
  const none = f.predicted_return === 0;
  return (
    <section aria-label={`80% range for ${fmtDate(f.target_date)}`} className="rounded-xl border border-[rgb(var(--series-2-rgb)/0.4)] bg-[rgb(var(--series-2-rgb)/0.07)] px-4 py-3.5">
      <div className="text-[12.5px] font-semibold text-[color:var(--ink-2)]">80% range for the close of {fmtDate(f.target_date)}</div>
      <div className="mt-1 font-mono text-[24px] font-semibold leading-8 text-[color:var(--fg)] tnum sm:text-[28px] sm:leading-9">{fmtUsd(f.lower_price)} – {fmtUsd(f.upper_price)}</div>
      <div className="font-mono text-[13px] text-[color:var(--ink-2)] tnum">{fmtPct(f.lower_return, 1)} to {fmtPct(f.upper_return, 1)} from the last close</div>

      <div aria-hidden className="relative mb-1 mt-4 h-3 rounded-full bg-[rgb(var(--fg-rgb)/0.08)]">
        <div className="absolute inset-y-0 rounded-full bg-[rgb(var(--series-2-rgb)/0.55)]" style={{ left: at(f.lower_return), right: `calc(100% - ${at(f.upper_return)})` }} />
        <div className="absolute -inset-y-1 w-[3px] -translate-x-1/2 rounded bg-[color:var(--fg)]" style={{ left: at(f.predicted_return) }} />
      </div>
      <div aria-hidden className="relative h-5 text-[11.5px] text-[color:var(--ink-2)]">
        <span className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: at(f.predicted_return) }}>forecast</span>
      </div>

      <div className="mt-2 flex flex-wrap items-baseline gap-x-2 border-t border-[rgb(var(--series-2-rgb)/0.25)] pt-2.5 text-[13.5px]">
        <span className="text-[color:var(--ink-2)]">Forecast:</span>
        <strong className="font-mono text-[17px] tnum">{fmtPct(f.predicted_return, 2)}</strong>
        <span className="font-mono text-[color:var(--ink-2)] tnum">≈ {fmtUsd(f.predicted_price)}</span>
        {none && <span className="text-[color:var(--ink-2)]">(no change)</span>}
      </div>
      {none && <p className="mt-1 text-[12.5px] leading-5 text-[color:var(--ink-2)]">0% does not mean the price will stay still. It means no model has shown it can tell which way the price will move.</p>}

      <p className="mt-2.5 text-[12.5px] leading-5 text-[color:var(--ink-2)]">
        <strong>Track record:</strong>{' '}
        {rec
          ? <>between {fmtDate(test[0])} and {fmtDate(test[1])}, ranges made this way contained the actual close on {rec.hits} of {rec.days} days ({fmtPct(rec.share, 1, false)}), {coverageWords(rec.share)}. The price ended outside on the other {rec.days - rec.hits} days.
            {h.horizon > 1 && <> Because {h.horizon}-day periods overlap, this is worth only about {Math.floor(rec.days / h.horizon)} independent results.</>}</>
          : <>not measured for this model version. It will appear after the next training run.</>}
      </p>
    </section>
  );
}
