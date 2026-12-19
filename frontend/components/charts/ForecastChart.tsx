'use client';

// Observed closes followed by the model's forecast for one horizon. History
// is a solid line that draws itself in; the forecast is a dashed line in a
// second colour inside a shaded 80% range that fades in after it, starting
// at the last completed close, so the two can never be confused. Hover or
// arrow keys read out each day.

import { useMemo, useState } from 'react';
import { useApi } from '@/lib/api';
import { fmtDate, fmtPct, fmtUsd } from '@/lib/format';
import { PROVIDER_NAMES, type HistoryResponse, type HorizonPrediction } from '@/lib/market';

const DAY = 86_400_000;
const LOOKBACK = 60;
const toDay = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY);
const fromDay = (d: number) => new Date(d * DAY).toISOString().slice(0, 10);

type Point = { day: number; date: string; close: number };

export function ForecastChart({ symbol, horizons }: { symbol: string; horizons: Record<string, HorizonPrediction> }) {
  const options = Object.values(horizons).filter(h => h.available && h.forecast);
  const [picked, setPicked] = useState<number | null>(null);
  const h = options.find(o => o.horizon === picked) ?? options[options.length - 1];
  const f = h?.forecast ?? null;
  const start = f ? fromDay(toDay(f.feature_date) - LOOKBACK) : null;
  const hist = useApi<HistoryResponse>(f ? `/market/coins/${symbol}/history?indicators=false&start=${start}&end=${f.feature_date}` : null);

  if (!h || !f) return <p className="text-[13px] text-[color:var(--ink-3)]">No stored forecast to draw for {symbol}.</p>;
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[12.5px] text-[color:var(--ink-3)]">
          {LOOKBACK} days of completed UTC closes, then the {h.horizon}-day range and forecast made from the {fmtDate(f.feature_date)} close.
        </p>
        {options.length > 1 && (
          <div className="seg" role="group" aria-label="Forecast horizon">
            {options.map(o => <button key={o.horizon} type="button" aria-pressed={o.horizon === h.horizon} onClick={() => setPicked(o.horizon)}>{o.horizon}-day</button>)}
          </div>
        )}
      </div>
      {hist.error ? <p role="alert" className="text-[13px] text-[color:var(--ink-3)]">Price history unavailable: {hist.error.message}</p>
        : !hist.data ? <div className="skel h-[260px] rounded-xl" aria-label="Loading chart" role="status" />
          : <Plot key={`${symbol}-${h.horizon}`} rows={hist.data.rows} h={h} />}
    </div>
  );
}

function Plot({ rows, h }: { rows: HistoryResponse['rows']; h: HorizonPrediction }) {
  const f = h.forecast!;
  const [active, setActive] = useState<number | null>(null);
  const W = 800, H = 260, padL = 64, padR = 18, padT = 14, padB = 28;

  const pts = useMemo<Point[]>(() => rows.filter(r => r.close != null).map(r => ({ day: toDay(r.date), date: r.date, close: r.close as number })), [rows]);
  const d0 = pts[0]?.day ?? toDay(f.feature_date) - LOOKBACK;
  const dRef = toDay(f.feature_date), dTgt = toDay(f.target_date);
  const lo = Math.min(...pts.map(p => p.close), f.lower_price), hi = Math.max(...pts.map(p => p.close), f.upper_price);
  const pad = (hi - lo) * 0.1 || hi * 0.02;
  const y0 = lo - pad, y1 = hi + pad;
  const x = (d: number) => padL + ((d - d0) / Math.max(1, dTgt - d0)) * (W - padL - padR);
  const y = (v: number) => padT + (1 - (v - y0) / (y1 - y0)) * (H - padT - padB);

  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.day).toFixed(1)},${y(p.close).toFixed(1)}`).join('');
  const area = pts.length ? `${line}L${x(pts[pts.length - 1].day).toFixed(1)},${H - padB}L${x(pts[0].day).toFixed(1)},${H - padB}Z` : '';
  const sources = [...new Set(rows.map(r => r.provider).filter((p): p is string => !!p))].map(p => PROVIDER_NAMES[p] ?? p).join(' and ');
  const ticks = [y0 + pad, (y0 + y1) / 2, y1 - pad];
  const slots = [...pts.map(p => p.day), dTgt];
  const summary = `${pts.length} daily closes up to ${fmtDate(f.feature_date)} (last close ${fmtUsd(f.reference_price)}). ` +
    `${h.horizon}-day forecast for ${fmtDate(f.target_date)}: ${fmtPct(f.predicted_return)} (${fmtUsd(f.predicted_price)}), 80% range ${fmtUsd(f.lower_price)} to ${fmtUsd(f.upper_price)}.`;

  const read = (i: number | null) => {
    if (i == null) return null;
    if (i >= pts.length) return { x: x(dTgt), y: y(f.predicted_price), lines: [`${fmtDate(f.target_date)} · forecast`, `80% range: ${fmtUsd(f.lower_price)} – ${fmtUsd(f.upper_price)}`, `Forecast: ${fmtUsd(f.predicted_price)} (${fmtPct(f.predicted_return)})`] };
    const p = pts[i];
    const prev = pts[i - 1];
    return { x: x(p.day), y: y(p.close), lines: [`${fmtDate(p.date)} · observed close`, fmtUsd(p.close), ...(prev ? [`Day change ${fmtPct(p.close / prev.close - 1)}`] : [])] };
  };
  const tip = read(active);

  return (
    <figure className="m-0">
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className={`chart-focus block h-auto w-full`} role="img" tabIndex={0}
          aria-label={`${summary} Use the arrow keys to read each day.`}
          onMouseMove={e => {
            const box = e.currentTarget.getBoundingClientRect();
            const sx = ((e.clientX - box.left) / box.width) * W;
            let best = 0;
            slots.forEach((d, i) => { if (Math.abs(x(d) - sx) < Math.abs(x(slots[best]) - sx)) best = i; });
            setActive(best);
          }}
          onMouseLeave={() => setActive(null)} onBlur={() => setActive(null)}
          onKeyDown={e => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
            e.preventDefault();
            const last = slots.length - 1;
            setActive(a => e.key === 'Home' ? 0 : e.key === 'End' ? last : a == null ? (e.key === 'ArrowRight' ? 0 : last)
              : Math.max(0, Math.min(last, a + (e.key === 'ArrowRight' ? 1 : -1))));
          }}>
          <defs>
            <linearGradient id="fc-area" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="var(--series-1)" stopOpacity="0.22" />
              <stop offset="1" stopColor="var(--series-1)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {ticks.map((t, i) => (
            <g key={i}>
              <line x1={padL} x2={W - padR} y1={y(t)} y2={y(t)} stroke="rgb(var(--fg-rgb)/0.07)" />
              <text x={padL - 8} y={y(t) + 3} textAnchor="end" fontSize="10.5" fill="var(--ink-3)">{fmtUsd(t, { compact: true })}</text>
            </g>
          ))}
          <path d={area} fill="url(#fc-area)" className="view-fade" />
          <path d={line} pathLength={1} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" className="draw-line" />

          {/* forecast region starts at the last observed close */}
          <line x1={x(dRef)} x2={x(dRef)} y1={padT} y2={H - padB} stroke="rgb(var(--fg-rgb)/0.25)" strokeDasharray="3 4" />
          <g className="forecast-in">
            <rect x={x(dRef)} y={padT} width={Math.max(0, x(dTgt) - x(dRef))} height={H - padT - padB} fill="rgb(var(--series-2-rgb)/0.05)" />
            <polygon points={`${x(dRef)},${y(f.reference_price)} ${x(dTgt)},${y(f.upper_price)} ${x(dTgt)},${y(f.lower_price)}`} fill="rgb(var(--series-2-rgb)/0.38)" stroke="var(--series-2)" strokeWidth={1.5} />
            <line x1={x(dRef)} y1={y(f.reference_price)} x2={x(dTgt)} y2={y(f.predicted_price)} stroke="var(--series-2)" strokeWidth={2} strokeDasharray="6 4" />
            <circle cx={x(dTgt)} cy={y(f.predicted_price)} r={4.5} fill="var(--surface)" stroke="var(--series-2)" strokeWidth={2} />
            {/* halo keeps the labels readable over the price line */}
            <g fontSize="12" fontWeight="600" textAnchor="end" fill="var(--fg)" stroke="var(--surface)" strokeWidth={3} paintOrder="stroke">
              <text x={W - padR} y={Math.max(padT + 8, y(f.upper_price) - 7)}>{fmtUsd(f.upper_price)}</text>
              <text x={W - padR} y={Math.min(H - padB - 3, y(f.lower_price) + 15)}>{fmtUsd(f.lower_price)}</text>
            </g>
          </g>
          <circle cx={x(dRef)} cy={y(f.reference_price)} r={3.5} fill="var(--series-1)" />

          <text x={x(d0)} y={H - 8} fontSize="10.5" fill="var(--ink-3)">{fmtDate(fromDay(d0), false)}</text>
          <text x={x(dRef)} y={H - 8} fontSize="10.5" textAnchor="end" fill="var(--ink-3)">{fmtDate(f.feature_date, false)} · last close</text>
          <text x={W - padR} y={H - 8} fontSize="10.5" textAnchor="end" fill="var(--series-2)">{fmtDate(f.target_date, false)}</text>

          {tip && (
            <g pointerEvents="none">
              <line x1={tip.x} x2={tip.x} y1={padT} y2={H - padB} stroke="rgb(var(--fg-rgb)/0.35)" />
              <circle cx={tip.x} cy={tip.y} r={5} fill="none" stroke="var(--fg)" strokeWidth={1.5} />
            </g>
          )}
        </svg>
        {tip && (
          <div className="chart-tip" style={{ left: `${(tip.x / W) * 100}%`, top: 0, transform: `translate(${tip.x > W * 0.7 ? 'calc(-100% - 12px)' : '12px'}, 8px)` }}>
            {tip.lines.map((l, i) => <div key={i} className={i === 0 ? 'mb-1 text-[color:var(--fg)]' : 'font-mono tnum'}>{l}</div>)}
          </div>
        )}
      </div>
      <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-[color:var(--ink-3)]">
        <span className="inline-flex items-center gap-1.5"><span className="legend-swatch" style={{ background: 'var(--series-1)' }} />Observed close ({sources || 'exchange'}, UTC days)</span>
        <span className="inline-flex items-center gap-1.5"><span className="legend-swatch" style={{ background: 'var(--series-2)' }} />Forecast ({h.model?.regressor_label})</span>
        <span className="inline-flex items-center gap-1.5"><span className="legend-dot" style={{ background: 'rgb(var(--series-2-rgb)/0.55)' }} />80% range (from recent errors, not a guarantee)</span>
      </figcaption>
      <p className="sr-only">{summary}</p>
    </figure>
  );
}
