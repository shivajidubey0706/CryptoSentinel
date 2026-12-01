'use client';

// A live preview of the analytics in the hero, built only from stored data:
// BTC's last 90 completed daily closes, its current exchange price with
// freshness, and the latest stored 7-day forecast with its 80% range and how
// the model compared with the no-change baseline on the test year.

import Link from 'next/link';
import { useMemo } from 'react';
import { CoinIcon, FlashValue, FreshnessBadge } from '@/components/market/bits';
import { useApi } from '@/lib/api';
import { fmtDate, fmtPct, fmtUsd } from '@/lib/format';
import type { CoinRow, HistoryResponse, PredictionDetail } from '@/lib/market';

const DAYS = 90;
const W = 420, H = 120;

function shift(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

export function HeroPreview({ coin }: { coin: CoinRow | undefined }) {
  const last = coin?.last_candle?.date;
  const hist = useApi<HistoryResponse>(last ? `/market/coins/${coin!.symbol}/history?indicators=false&start=${shift(last, DAYS - 1)}&end=${last}` : null);
  const pred = useApi<PredictionDetail>(coin ? `/predictions/${coin.symbol}` : null);

  const line = useMemo(() => {
    const pts = (hist.data?.rows ?? []).filter(r => r.close != null).map(r => r.close as number);
    if (pts.length < 2) return null;
    const lo = Math.min(...pts), hi = Math.max(...pts);
    const x = (i: number) => (i / (pts.length - 1)) * W;
    const y = (v: number) => 8 + (1 - (v - lo) / (hi - lo || 1)) * (H - 16);
    const d = pts.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
    return { d, area: `${d}L${W},${H}L0,${H}Z`, change: pts[pts.length - 1] / pts[0] - 1, n: pts.length };
  }, [hist.data]);

  const h7 = pred.data?.horizons?.['7'];
  const f = h7?.forecast;
  const test = h7?.evaluation?.selected_regressor?.test?.rmse, base = h7?.evaluation?.no_change_baseline?.test?.rmse;
  const vsBase = test != null && base ? test / base - 1 : null;
  const p = coin?.price;

  return (
    <div className="glass hero-in relative overflow-hidden rounded-[22px] p-5" style={{ animationDelay: '260ms' }}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          {coin ? <CoinIcon src={coin.image_url} symbol={coin.symbol} size={30} /> : <span className="skel h-[30px] w-[30px] rounded-full" />}
          <div>
            <div className="text-[14px] font-semibold">{coin?.name ?? 'Bitcoin'} <span className="font-mono text-[11.5px] text-[color:var(--ink-3)]">{coin?.symbol ?? 'BTC'}</span></div>
            <div className="text-[11.5px] text-[color:var(--ink-3)]">Live analytics preview</div>
          </div>
        </div>
        {p && <FreshnessBadge compact freshness={p.freshness} asOf={p.as_of} age={p.age_seconds} provider={p.provider} />}
      </div>

      <div className="mt-4 flex items-end justify-between gap-3">
        <div className="font-mono text-[26px] font-semibold tnum leading-none">
          {p ? <FlashValue value={p.value}>{fmtUsd(p.value)}</FlashValue> : <span className="skel inline-block h-6 w-36" />}
        </div>
        {p?.change_pct_24h != null && (
          <span className={`font-mono text-[12.5px] tnum ${p.change_pct_24h >= 0 ? 'text-[color:var(--up)]' : 'text-[color:var(--down)]'}`}>
            {p.change_pct_24h >= 0 ? '▲' : '▼'} {fmtPct(p.change_pct_24h)} <span className="text-[color:var(--ink-3)]">24 h</span>
          </span>
        )}
      </div>

      <figure className="m-0 mt-3">
        {line ? (
          <svg viewBox={`0 0 ${W} ${H}`} className="block h-[120px] w-full" role="img"
            aria-label={`${coin?.symbol} daily closes over the last ${line.n} completed UTC days: ${fmtPct(line.change)}`} preserveAspectRatio="none">
            <defs>
              <linearGradient id="hp-fill" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stopColor="var(--cyan)" stopOpacity="0.25" />
                <stop offset="1" stopColor="var(--cyan)" stopOpacity="0" />
              </linearGradient>
              <linearGradient id="hp-stroke" x1="0" x2="1">
                <stop offset="0" stopColor="var(--accent)" />
                <stop offset="1" stopColor="var(--cyan)" />
              </linearGradient>
            </defs>
            <path d={line.area} fill="url(#hp-fill)" className="view-fade" />
            <path d={line.d} pathLength={1} fill="none" stroke="url(#hp-stroke)" strokeWidth="2" className="draw-line" />
          </svg>
        ) : hist.error ? (
          <p className="grid h-[120px] place-items-center text-[12px] text-[color:var(--ink-3)]">Price history unavailable</p>
        ) : <div className="skel h-[120px] rounded-xl" />}
        <figcaption className="mt-1.5 flex justify-between text-[11px] text-[color:var(--ink-3)]">
          <span>{line ? `${line.n} daily closes (UTC) · ${fmtPct(line.change)}` : ' '}</span>
          <span>{last ? `to ${fmtDate(last)}` : ''}</span>
        </figcaption>
      </figure>

      <div className="mt-4 grid grid-cols-2 gap-2.5 text-[12px]">
        <div className="rounded-xl border border-[color:var(--line)] bg-[rgb(var(--bg-rgb)/0.35)] p-3">
          <div className="text-[color:var(--ink-3)]">7-day model forecast</div>
          {f ? (
            <>
              <div className="mt-1 font-mono text-[15px] font-semibold tnum">{fmtPct(f.predicted_return)}</div>
              <div className="font-mono text-[10.5px] text-[color:var(--ink-3)] tnum">80%: {fmtPct(f.lower_return, 1)} … {fmtPct(f.upper_return, 1)}</div>
            </>
          ) : <div className="mt-1 text-[color:var(--ink-3)]">{pred.error ? 'Unavailable' : h7 && !h7.available ? 'No model' : '…'}</div>}
        </div>
        <div className="rounded-xl border border-[color:var(--line)] bg-[rgb(var(--bg-rgb)/0.35)] p-3">
          <div className="text-[color:var(--ink-3)]">Test-year error vs no-change</div>
          {vsBase != null ? (
            <>
              <div className={`mt-1 font-mono text-[15px] font-semibold tnum ${vsBase > 0.001 ? 'text-[color:var(--warn)]' : ''}`}>{vsBase > 0 ? '+' : ''}{(vsBase * 100).toFixed(1)}%</div>
              <div className="text-[10.5px] text-[color:var(--ink-3)]">{vsBase > 0.001 ? 'worse than predicting 0%' : vsBase < -0.001 ? 'better than predicting 0%' : 'same as predicting 0%'}</div>
            </>
          ) : <div className="mt-1 text-[color:var(--ink-3)]">{pred.error ? 'Unavailable' : '…'}</div>}
        </div>
      </div>
      <Link href={`/coins/${coin?.symbol ?? 'BTC'}`} className="mt-4 inline-flex text-[12.5px] font-semibold text-[color:var(--accent-text)] hover:underline">
        Open full {coin?.symbol ?? 'BTC'} analytics →
      </Link>
    </div>
  );
}
