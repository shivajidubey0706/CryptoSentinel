import type { CSSProperties, HTMLAttributes } from "react";
import { cn } from "./cn";

/** Loading placeholder with a soft shimmer. Pass width/height/shape via className. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div aria-hidden className={cn("skel rounded-2xl", className)} {...props} />;
}

function Bar({ className, style }: { className?: string; style?: CSSProperties }) {
  return <span aria-hidden className={cn("skel block", className)} style={style} />;
}

/** Same footprint as a price card: icon + symbol, price, change. */
export function CoinCardSkeleton() {
  return (
    <div aria-hidden className="panel p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2"><Bar className="h-5 w-5 rounded-full" /><Bar className="h-3.5 w-10" /></span>
        <Bar className="h-4 w-14 rounded-full" />
      </div>
      <Bar className="mt-3 h-4 w-24" />
      <Bar className="mt-2 h-3 w-14" />
    </div>
  );
}

/** Axis lines and faint candles where the chart will be. */
export function ChartSkeleton({ height = 380, label = "Loading chart" }: { height?: number; label?: string }) {
  const bars = [42, 55, 48, 62, 58, 70, 64, 52, 60, 72, 68, 80, 74, 66, 78, 85, 79, 70, 76, 88, 82, 90, 84, 77];
  return (
    <div role="status" aria-label={label} className="panel relative overflow-hidden p-4" style={{ height }}>
      <div className="flex items-center justify-between"><Bar className="h-4 w-40" /><Bar className="h-7 w-44 rounded-xl" /></div>
      <div className="absolute inset-x-4 bottom-8 top-16 flex items-end gap-[3%]">
        {bars.map((h, i) => <Bar key={i} className="flex-1 rounded-sm opacity-70" style={{ height: `${h}%` }} />)}
      </div>
      <div className="absolute inset-x-4 bottom-4 flex justify-between">{Array.from({ length: 5 }, (_, i) => <Bar key={i} className="h-2.5 w-10" />)}</div>
    </div>
  );
}

/** Header row plus n rows of cells, matching the coin tables. */
export function TableSkeleton({ rows = 8, cols = 6, label = "Loading table" }: { rows?: number; cols?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="panel overflow-hidden">
      <div className="flex gap-4 border-b border-[color:var(--line)] px-4 py-3">{Array.from({ length: cols }, (_, i) => <Bar key={i} className="h-2.5 flex-1" />)}</div>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex items-center gap-4 border-b border-[rgb(var(--fg-rgb)/0.05)] px-4 py-3.5">
          <span className="flex flex-1 items-center gap-2"><Bar className="h-6 w-6 shrink-0 rounded-full" /><Bar className="h-3.5 w-20" /></span>
          {Array.from({ length: cols - 1 }, (_, c) => <Bar key={c} className="h-3.5 flex-1" style={{ opacity: 1 - c * 0.08 }} />)}
        </div>
      ))}
    </div>
  );
}

/** A row of stat tiles. */
export function StatTilesSkeleton({ n = 4 }: { n?: number }) {
  return (
    <div aria-hidden className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="panel p-4"><Bar className="h-2.5 w-20" /><Bar className="mt-3 h-5 w-28" /><Bar className="mt-2 h-2.5 w-24" /></div>
      ))}
    </div>
  );
}
