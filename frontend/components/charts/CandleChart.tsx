'use client';

// Daily candles with exchange volume underneath and optional moving-average
// overlays. The chart is built once per data set; the range buttons only
// move the visible window, so switching ranges is instant and smooth and the
// data itself never changes on screen. Gaps stay gaps (whitespace points).

import { useEffect, useRef, useState } from 'react';
import { fmtInt, fmtUsd } from '@/lib/format';
import type { HistoryRow } from '@/lib/market';
import { canvasColors, useTheme } from '@/lib/theme';

export const RANGES = [
  { id: '1M', days: 30 },
  { id: '3M', days: 91 },
  { id: '6M', days: 182 },
  { id: '1Y', days: 365 },
  { id: '3Y', days: 1095 },
  { id: 'ALL', days: null },
] as const;
export type RangeId = (typeof RANGES)[number]['id'];

type Overlay = { key: 'sma_20' | 'sma_50' | 'sma_200' | 'bb_upper' | 'bb_lower'; label: string; color: string; dashed?: boolean };
const OVERLAYS: Overlay[] = [
  { key: 'sma_50', label: 'SMA 50', color: 'var(--series-2)' },
  { key: 'sma_200', label: 'SMA 200', color: 'var(--accent-text)' },
];

function shift(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

export function CandleChart({ rows, range, showOverlays, height = 380, quote }: {
  rows: HistoryRow[]; range: RangeId; showOverlays: boolean; height?: number; quote: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const theme = useTheme();
  const apiRef = useRef<{ setRange: (r: RangeId) => void } | null>(null);
  const rangeRef = useRef(range);
  const [hover, setHover] = useState<HistoryRow | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || !rows.length) return;
    let disposed = false;
    let cleanup = () => {};
    import('lightweight-charts').then(({ createChart, CandlestickSeries, HistogramSeries, LineSeries, LineStyle }) => {
      if (disposed) return;
      el.innerHTML = '';
      const chart = createChart(el, canvasColors({
        width: el.clientWidth || 600,
        height,
        layout: { background: { color: 'transparent' }, textColor: 'var(--ink-3)', fontSize: 11, attributionLogo: false },
        grid: { vertLines: { visible: false }, horzLines: { color: 'rgb(var(--fg-rgb)/0.06)' } },
        rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.06, bottom: 0.26 } },
        timeScale: { borderVisible: false, rightOffset: 2 },
        crosshair: {
          vertLine: { color: 'rgb(var(--fg-rgb)/0.35)', labelBackgroundColor: 'var(--surface-2)' },
          horzLine: { color: 'rgb(var(--fg-rgb)/0.25)', labelBackgroundColor: 'var(--surface-2)' },
        },
        localization: { locale: 'en-US', priceFormatter: (v: number) => fmtUsd(v).replace('$', '') },
      }));
      const up = canvasColors('var(--up)');
      const down = canvasColors('var(--down)');
      const candles = chart.addSeries(CandlestickSeries, {
        upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false, priceLineVisible: false,
      });
      candles.setData(rows.map(r => (r.open != null && r.high != null && r.low != null && r.close != null
        ? { time: r.date, open: r.open, high: r.high, low: r.low, close: r.close }
        : { time: r.date })) as never);
      const vol = chart.addSeries(HistogramSeries, { priceScaleId: 'vol', priceLineVisible: false, lastValueVisible: false, priceFormat: { type: 'volume' } });
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      const upA = canvasColors('rgb(var(--up-rgb)/0.35)');
      const downA = canvasColors('rgb(var(--down-rgb)/0.35)');
      vol.setData(rows.map(r => (r.quote_volume != null
        ? { time: r.date, value: r.quote_volume, color: (r.close ?? 0) >= (r.open ?? 0) ? upA : downA }
        : { time: r.date })) as never);
      if (showOverlays) {
        for (const o of OVERLAYS) {
          const s = chart.addSeries(LineSeries, {
            color: canvasColors(o.color), lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
            lineStyle: o.dashed ? LineStyle.Dashed : LineStyle.Solid,
          });
          s.setData(rows.map(r => (r[o.key] != null ? { time: r.date, value: r[o.key] as number } : { time: r.date })) as never);
        }
      }
      const byDate = new Map(rows.map(r => [r.date, r]));
      chart.subscribeCrosshairMove(p => setHover(p.time ? byDate.get(String(p.time)) ?? null : null));
      const last = rows[rows.length - 1].date;
      const setRange = (id: RangeId) => {
        const days = RANGES.find(x => x.id === id)?.days;
        if (days == null) chart.timeScale().fitContent();
        else chart.timeScale().setVisibleRange({ from: shift(last, days) as never, to: last as never });
      };
      setRange(rangeRef.current);
      apiRef.current = { setRange };
      const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
      ro.observe(el);
      cleanup = () => {
        ro.disconnect();
        apiRef.current = null;
        chart.remove();
      };
    });
    return () => {
      disposed = true;
      cleanup();
    };
  }, [rows, height, theme, showOverlays]);

  useEffect(() => {
    rangeRef.current = range;
    apiRef.current?.setRange(range);
  }, [range]);

  const shown = hover ?? rows[rows.length - 1];
  return (
    <figure className="chart-enter m-0" aria-label={`Daily candlestick chart with exchange volume, quoted in ${quote}`}>
      <figcaption className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11.5px] text-[color:var(--ink-3)] tnum">
        <span className="text-[color:var(--ink-2)]">{shown?.date ?? '–'} UTC</span>
        <span>O {fmtUsd(shown?.open)}</span><span>H {fmtUsd(shown?.high)}</span><span>L {fmtUsd(shown?.low)}</span>
        <span className="text-[color:var(--fg)]">C {fmtUsd(shown?.close)}</span>
        <span>Vol {fmtUsd(shown?.quote_volume, { compact: true })} {quote}</span>
        {shown?.trade_count != null && <span>{fmtInt(shown.trade_count)} trades</span>}
        {showOverlays && OVERLAYS.map(o => (
          <span key={o.key} className="inline-flex items-center gap-1.5 font-sans">
            <span className="legend-swatch" style={{ background: o.color }} />{o.label}
          </span>
        ))}
      </figcaption>
      <div ref={ref} style={{ height }} className="w-full" />
    </figure>
  );
}
