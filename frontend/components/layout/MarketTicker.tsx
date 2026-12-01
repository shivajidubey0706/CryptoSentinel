'use client';

// Slim market strip above the navigation. It reuses the same
// /market/overview request (and SWR cache entry) as the home and markets
// pages, so it adds no provider calls of its own. Every number is a stored
// provider value; the status chip on the left says where it came from and how
// old it is. Auto-scrolls on wide screens (pauses on hover/focus or with the
// pause button), is swipeable on phones, and is static with reduced motion.

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { FlashValue } from '@/components/market/bits';
import { useApi } from '@/lib/api';
import { fmtDateTime, fmtPct, fmtUsd } from '@/lib/format';
import type { CoinRow, Freshness, OverviewResponse } from '@/lib/market';
import { PROVIDER_NAMES } from '@/lib/market';

const COUNT = 8;
const RANK: Record<Freshness, number> = { live: 0, cached: 1, missing: 2, stale: 3 };

function ago(s: number) {
  return s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
}

function Item({ c, dup }: { c: CoinRow; dup?: boolean }) {
  const p = c.price!;
  const ch = p.change_pct_24h;
  const dir = ch == null ? null : ch > 0 ? 'up' : ch < 0 ? 'down' : 'flat';
  return (
    <Link href={`/coins/${c.symbol}`} className="ticker-item" tabIndex={dup ? -1 : undefined}
      aria-label={dup ? undefined : `${c.name}: ${fmtUsd(p.value)}, ${ch == null ? 'no 24 hour change' : `${dir === 'up' ? 'up' : dir === 'down' ? 'down' : 'unchanged'} ${fmtPct(Math.abs(ch), 2, false)} in 24 hours`}`}>
      <span className="ticker-sym">{c.symbol}</span>
      <span className="font-mono tnum"><FlashValue value={p.value}>{fmtUsd(p.value)}</FlashValue></span>
      <span className={`font-mono tnum ${dir === 'up' ? 'text-[color:var(--up)]' : dir === 'down' ? 'text-[color:var(--down)]' : 'text-[color:var(--ink-3)]'}`}>
        <span aria-hidden>{dir === 'up' ? '▲' : dir === 'down' ? '▼' : '•'}</span> {ch == null ? '–' : fmtPct(ch, 2)}
      </span>
    </Link>
  );
}

export function MarketTicker() {
  const ov = useApi<OverviewResponse>('/market/overview', { refreshInterval: 60_000 });
  const [paused, setPaused] = useState(false);
  // a clock that ticks every 15 s, so the age shown keeps growing honestly between refreshes
  const [now, setNow] = useState(0);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const t = window.setInterval(tick, 15_000);
    return () => window.clearInterval(t);
  }, []);

  const coins = (ov.data?.coins ?? []).filter(c => c.price && Number.isFinite(c.price.value)).slice(0, COUNT);
  const worst = coins.reduce<Freshness>((w, c) => (RANK[c.price!.freshness] > RANK[w] ? c.price!.freshness : w), 'live');
  // age of the oldest price shown: from the provider timestamps once the clock runs, the server's figure before that
  const age = !coins.length ? null : Math.max(...coins.map(c => {
    const p = c.price!;
    return now && p.as_of ? Math.max(0, (now - Date.parse(p.as_of)) / 1000) : p.age_seconds ?? 0;
  }));
  const providers = [...new Set(coins.map(c => PROVIDER_NAMES[c.price!.provider] ?? c.price!.provider))].join(', ');
  const offline = !!ov.error && !!ov.data;
  const label = offline ? 'Offline' : worst === 'stale' ? 'Stale' : worst === 'live' && (age ?? 0) < 60 ? 'Live' : 'Cached';
  const tone = label === 'Live' ? 'fresh-live' : label === 'Cached' ? 'fresh-cached' : 'fresh-stale';
  const newest = coins.map(c => c.price!.as_of).filter(Boolean).sort().at(-1) ?? null;

  return (
    <div className={`ticker print:hidden ${paused ? 'is-paused' : ''}`} role="region" aria-label="Market prices">
      <div className="ticker-status">
        {coins.length ? (
          <Link href="/status" className={`fresh-badge ${tone}`} title={`Prices from ${providers}; newest ${fmtDateTime(newest)}. ${label === 'Cached' ? 'Stored values within their refresh window.' : label === 'Stale' ? 'Provider not reachable; last stored values.' : label === 'Offline' ? 'Backend unreachable; last values received.' : 'Fetched just now.'}`}>
            <span className="pulse-dot" aria-hidden />{label}<span className="ticker-src opacity-75">· {providers} · {age != null ? ago(age) : ''}</span>
          </Link>
        ) : ov.error ? (
          <Link href="/status" className="fresh-badge fresh-stale">Prices unavailable</Link>
        ) : (
          <span className="text-[11.5px]">Loading prices…</span>
        )}
      </div>
      <div className="ticker-viewport">
        {coins.length ? (
          <div className="ticker-track" style={{ ['--ticker-dur' as string]: `${coins.length * 6}s` }}>
            <div className="flex">{coins.map(c => <Item key={c.symbol} c={c} />)}</div>
            <div className="ticker-dup flex" aria-hidden>{coins.map(c => <Item key={c.symbol} c={c} dup />)}</div>
          </div>
        ) : ov.error ? (
          <p className="flex h-full items-center px-4 text-[12px] text-[color:var(--ink-3)]">The market data service is not reachable right now. No prices are shown rather than old or estimated ones.</p>
        ) : (
          <div className="flex h-full items-center gap-6 px-4" aria-hidden>{Array.from({ length: 6 }, (_, i) => <span key={i} className="skel h-3 w-36" />)}</div>
        )}
      </div>
      {coins.length > 0 && (
        <button type="button" className="ticker-btn" aria-pressed={paused} aria-label={paused ? 'Resume price ticker' : 'Pause price ticker'} onClick={() => setPaused(v => !v)}>
          {paused
            ? <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden><path d="M7 5v14l12-7z" /></svg>
            : <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>}
        </button>
      )}
    </div>
  );
}
