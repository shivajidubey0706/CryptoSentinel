'use client';

import { useRouter } from 'next/navigation';
import { useMemo, useState } from 'react';
import { ErrorBox } from '@/components/dashboard/Panel';
import { StatTilesSkeleton, TableSkeleton } from '@/components/ui';
import { Change, CoinIcon, FlashValue, FreshnessBadge, PageHeader, SnapshotNotice, StaleNotice, StatTile, WatchStar, useWatchlist } from '@/components/market/bits';
import { useApi } from '@/lib/api';
import { fmtInt, fmtPct, fmtUsd } from '@/lib/format';
import type { CoinRow, OverviewResponse } from '@/lib/market';

type SortKey = 'rank' | 'name' | 'price' | 'change_24h' | 'change_7d' | 'market_cap' | 'volume' | 'trades';
const VALUE: Record<SortKey, (r: CoinRow) => number | string | null | undefined> = {
  rank: r => r.market?.market_cap_rank,
  name: r => r.name.toLowerCase(),
  price: r => r.price?.value,
  change_24h: r => r.price?.change_pct_24h,
  change_7d: r => r.market?.change_pct_7d,
  market_cap: r => r.market?.market_cap_usd,
  volume: r => r.market?.volume_24h_usd,
  trades: r => r.exchange_volume?.trade_count_24h,
};

export function MarketsView() {
  const overview = useApi<OverviewResponse>('/market/overview', { refreshInterval: 60_000 });
  const d = overview.data;
  return (
    <div className="space-y-5">
      <PageHeader kicker="Markets" title="Cryptocurrency market overview"
        sub="Exchange prices refresh about every minute; market-wide figures (market cap, supply, aggregated volume) every few minutes while CoinGecko answers. A notice appears when either is out of date." />
      {overview.error && !d ? (
        <ErrorBox error={overview.error} onRetry={() => overview.mutate()} />
      ) : !d ? (
        <><StatTilesSkeleton /><TableSkeleton rows={10} cols={7} label="Loading coins" /></>
      ) : (
        <>
          {d.stale_symbols.length > 0 && <StaleNotice symbols={d.stale_symbols} />}
          <SnapshotNotice markets={d.coins.map(c => c.market)} />
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatTile label="Tracked market cap" value={fmtUsd(d.tracked_market_cap_usd, { compact: true })}
              foot={`${d.tracked_coins} coins tracked here · CoinGecko`} />
            <StatTile label="Tracked 24 h volume" value={fmtUsd(d.tracked_volume_24h_usd, { compact: true })}
              foot="Reported across exchanges · CoinGecko" />
            <StatTile label="BTC share of tracked cap" value={fmtPct(d.btc_dominance_of_tracked, 1, false)}
              foot="Of these coins only, not the whole market" />
            <StatTile label="24 h breadth" value={<><span className="text-[color:var(--up)]">{d.advancers}↑</span> <span className="text-[color:var(--down)]">{d.decliners}↓</span></>}
              foot="Coins up vs down over 24 h" />
          </div>
          <CoinTable rows={d.coins} />
          <p className="text-[12px] leading-5 text-[color:var(--ink-3)]">
            {Object.values(d.attribution).join(' · ')}. {d.notes.aggregates}
          </p>
        </>
      )}
    </div>
  );
}

export function CoinTable({ rows, compact = false, emptyText = 'No coins match your search.' }: { rows: CoinRow[]; compact?: boolean; emptyText?: string }) {
  const router = useRouter();
  const watch = useWatchlist();
  const [q, setQ] = useState('');
  const [sort, setSort] = useState<SortKey>('rank');
  const [desc, setDesc] = useState(false);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const filtered = needle ? rows.filter(r => r.symbol.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle)) : rows;
    const get = VALUE[sort];
    const known = filtered.filter(r => get(r) != null);
    const unknown = filtered.filter(r => get(r) == null);
    known.sort((a, b) => {
      const x = get(a) as number | string, y = get(b) as number | string;
      const c = x < y ? -1 : x > y ? 1 : 0;
      return desc ? -c : c;
    });
    return [...known, ...unknown];
  }, [rows, q, sort, desc]);

  const header = (key: SortKey, label: string, num = true, cls = '') => (
    <th className={`${num ? 'num' : ''} ${cls}`} aria-sort={sort === key ? (desc ? 'descending' : 'ascending') : undefined}>
      <button type="button" data-active={sort === key || undefined} onClick={() => {
        if (sort === key) setDesc(v => !v);
        else { setSort(key); setDesc(key !== 'rank' && key !== 'name'); }
      }}>
        {label}<span aria-hidden className="text-[9px]">{sort === key ? (desc ? '▼' : '▲') : ''}</span>
      </button>
    </th>
  );

  return (
    <section className="panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[color:var(--line)] p-3 sm:px-4">
        <label className="relative w-full max-w-[320px]">
          <span className="sr-only">Search coins</span>
          <input className="text-input h-9 pl-9" placeholder="Search by name or symbol" value={q} onChange={e => setQ(e.target.value)} type="search" />
          <svg viewBox="0 0 24 24" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[color:var(--ink-4)]" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
        </label>
        <span className="text-[12px] text-[color:var(--ink-3)]">{shown.length} of {rows.length} coins · click a row for details</span>
      </div>
      <div className="max-h-[70vh] overflow-auto">
        <table className="coin-table">
          <thead>
            <tr>
              <th className="w-[40px]"><span className="sr-only">Watchlist</span></th>
              {header('rank', '#', true, 'w-[48px]')}
              {header('name', 'Coin', false)}
              {header('price', 'Price')}
              {header('change_24h', '24 h')}
              {!compact && header('change_7d', '7 d', true, 'hidden md:table-cell')}
              {header('market_cap', 'Market cap', true, 'hidden sm:table-cell')}
              {!compact && header('volume', 'Volume 24 h (all exch.)', true, 'hidden lg:table-cell')}
              {!compact && header('trades', 'Trades 24 h (Binance)', true, 'hidden xl:table-cell')}
              <th className="hidden md:table-cell">Data</th>
            </tr>
          </thead>
          <tbody>
            {shown.map(r => (
              <tr key={r.symbol} onClick={() => router.push(`/coins/${r.symbol}`)}>
                <td><WatchStar symbol={r.symbol} watch={watch} /></td>
                <td className="num text-[color:var(--ink-3)]">{r.market?.market_cap_rank ?? '–'}</td>
                <td>
                  <a href={`/coins/${r.symbol}`} onClick={e => { e.preventDefault(); router.push(`/coins/${r.symbol}`); }} className="flex items-center gap-2.5 text-[color:var(--fg)] hover:underline">
                    <CoinIcon src={r.image_url} symbol={r.symbol} />
                    <span className="font-semibold">{r.name}</span>
                    <span className="font-mono text-[11.5px] text-[color:var(--ink-3)]">{r.symbol}</span>
                  </a>
                </td>
                <td className="num text-[color:var(--fg)]">
                  {r.price ? (
                    <FlashValue value={r.price.value} className="px-1">{fmtUsd(r.price.value)}</FlashValue>
                  ) : '–'}
                  {r.price && <span className="ml-1 text-[10px] text-[color:var(--ink-4)]">{r.price.quote_currency}</span>}
                </td>
                <td className="num"><Change value={r.price?.change_pct_24h} /></td>
                {!compact && <td className="num hidden md:table-cell"><Change value={r.market?.change_pct_7d} /></td>}
                <td className="num hidden sm:table-cell">{fmtUsd(r.market?.market_cap_usd, { compact: true })}</td>
                {!compact && <td className="num hidden lg:table-cell">{fmtUsd(r.market?.volume_24h_usd, { compact: true })}</td>}
                {!compact && <td className="num hidden xl:table-cell">{fmtInt(r.exchange_volume?.trade_count_24h)}</td>}
                <td className="hidden md:table-cell">
                  {r.price ? <FreshnessBadge freshness={r.price.freshness} asOf={r.price.as_of} age={r.price.age_seconds} provider={r.price.provider} />
                    : <FreshnessBadge freshness="missing" />}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr><td colSpan={10} className="py-10 text-center text-[color:var(--ink-3)]">{emptyText}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
