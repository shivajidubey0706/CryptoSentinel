'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '@/components/ui';
import { fmtDateTime, fmtPct, toneClass } from '@/lib/format';
import type { CoinMarket, Freshness } from '@/lib/market';
import { PROVIDER_NAMES } from '@/lib/market';
import { useAuthModal } from '@/components/auth/AuthModal';
import { useSession } from '@/lib/session';
import useSWR from 'swr';
import { apiFetch } from '@/lib/api';

function ageText(seconds: number | null | undefined) {
  if (seconds == null) return 'unknown age';
  if (seconds < 90) return `${seconds}s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

const FRESH_TEXT: Record<Freshness, string> = { live: 'Live', cached: 'Cached', stale: 'Stale', missing: 'No data' };

/** Counts real data arrivals: bumps when the provider timestamp changes
 * (and once on mount for data fetched during this request). Used to replay a
 * one-off pulse; a value that merely re-renders never pulses. */
function useArrivals(asOf: string | null | undefined, freshNow: boolean) {
  const [seen, setSeen] = useState<{ asOf: string | null | undefined; n: number }>({ asOf, n: freshNow ? 1 : 0 });
  if (seen.asOf !== asOf) setSeen({ asOf, n: asOf && seen.asOf ? seen.n + 1 : seen.n });
  return seen.n;
}

/** Small status chip: live / cached / stale, with provider and time in the label. */
export function FreshnessBadge({ freshness, asOf, age, provider, compact = false }: { freshness: Freshness; asOf?: string | null; age?: number | null; provider?: string; compact?: boolean }) {
  const title = `${FRESH_TEXT[freshness]}${provider ? ` · ${PROVIDER_NAMES[provider] ?? provider}` : ''} · ${asOf ? fmtDateTime(asOf) : 'never fetched'} (${ageText(age)})`;
  const arrivals = useArrivals(asOf, freshness === 'live');
  const pulse = arrivals > 0 && (freshness === 'live' || freshness === 'cached');
  return (
    <span className={cn('fresh-badge', `fresh-${freshness}`)} title={title} aria-label={title}>
      <span className="pulse-dot" aria-hidden>{pulse && <span key={arrivals} className="pulse-ring" />}</span>
      {FRESH_TEXT[freshness]}
      {!compact && age != null && freshness !== 'live' && <span className="opacity-75">· {ageText(age)}</span>}
    </span>
  );
}

/** Banner shown when values on screen come from an old stored snapshot. */
export function StaleNotice({ symbols, when }: { symbols?: string[]; when?: string | null }) {
  return (
    <div role="status" className="rounded-xl border border-[rgb(var(--warn-rgb)/0.4)] bg-[rgb(var(--warn-rgb)/0.07)] px-4 py-2.5 text-[13px] leading-6 text-[color:var(--ink-2)]">
      <strong className="text-[color:var(--warn)]">Stale data.</strong> The data providers could not be reached just now, so the last stored values are shown
      {when ? <> (last update {fmtDateTime(when)})</> : null}
      {symbols?.length ? <> for {symbols.join(', ')}</> : null}. Nothing is estimated or filled in.
    </div>
  );
}

/** Banner shown when market-wide figures (market cap, supply, aggregated
 * volume, 7-day change) come from an old CoinGecko snapshot. Exchange prices
 * have their own age label and StaleNotice. Renders nothing when current. */
export function SnapshotNotice({ markets }: { markets: (CoinMarket | null | undefined)[] }) {
  const stale = markets.filter((m): m is CoinMarket => !!m && m.freshness === 'stale');
  if (!stale.length) return null;
  const oldest = stale.reduce<string | null>((a, m) => (m.as_of && (!a || m.as_of < a) ? m.as_of : a), null);
  return (
    <div role="status" className="rounded-xl border border-[rgb(var(--warn-rgb)/0.4)] bg-[rgb(var(--warn-rgb)/0.07)] px-4 py-2.5 text-[13px] leading-6 text-[color:var(--ink-2)]">
      <strong className="text-[color:var(--warn)]">Market figures are not current.</strong> Market cap, supply, market-wide volume and 7-day change
      come from CoinGecko&apos;s last stored snapshot{oldest ? <> of {fmtDateTime(oldest)}</> : null}, because newer data could not be fetched.
      Exchange prices are not affected and show their own age. Nothing is estimated or filled in.
    </div>
  );
}

/** A value that briefly tints green/red when it actually changes between
 * live updates. It never animates on first render, so stored history and
 * forecasts never look like they are moving. */
export function FlashValue({ value, children, className }: { value: number | null | undefined; children: ReactNode; className?: string }) {
  const prev = useRef(value);
  const [flash, setFlash] = useState<'up' | 'down' | null>(null);
  useEffect(() => {
    const before = prev.current;
    prev.current = value;
    if (before == null || value == null || before === value) return;
    const dir = value > before ? 'up' : 'down';
    const start = requestAnimationFrame(() => setFlash(dir));
    const t = setTimeout(() => setFlash(null), 900);
    return () => {
      cancelAnimationFrame(start);
      clearTimeout(t);
    };
  }, [value]);
  return <span className={cn(className, flash === 'up' && 'flash-up', flash === 'down' && 'flash-down')}>{children}</span>;
}

export function Change({ value, digits = 2, className }: { value: number | null | undefined; digits?: number; className?: string }) {
  const arrow = value == null ? '' : value > 0 ? '▲ ' : value < 0 ? '▼ ' : '';
  return <span className={cn('font-mono tnum', toneClass(value), className)}>{arrow}{fmtPct(value, digits)}</span>;
}

export function CoinIcon({ src, symbol, size = 24 }: { src: string | null | undefined; symbol: string; size?: number }) {
  const [broken, setBroken] = useState(false);
  if (!src || broken) {
    return (
      <span aria-hidden className="grid shrink-0 place-items-center rounded-full bg-[rgb(var(--fg-rgb)/0.08)] font-mono text-[10px] font-bold text-[color:var(--ink-2)]"
        style={{ width: size, height: size }}>
        {symbol.slice(0, 3)}
      </span>
    );
  }
  // Images come from CoinGecko's https CDN (validated server-side).
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt="" width={size} height={size} loading="lazy" className="shrink-0 rounded-full" onError={() => setBroken(true)} />;
}

/** Fades a section in the first time it scrolls into view. With reduced
 * motion (or no IntersectionObserver) the content is simply shown. */
export function Reveal({ children, className, delay = 0, variant = 'up' }: { children: ReactNode; className?: string; delay?: number; variant?: 'up' | 'left' | 'right' | 'scale' }) {
  const ref = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === 'undefined' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const id = requestAnimationFrame(() => setShown(true));
      return () => cancelAnimationFrame(id);
    }
    const io = new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) {
        setShown(true);
        io.disconnect();
      }
    }, { rootMargin: '0px 0px -8% 0px' });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return (
    <div ref={ref} className={cn('reveal', variant !== 'up' && `from-${variant}`, shown && 'is-shown', className)} style={{ transitionDelay: `${delay}ms` }}>
      {children}
    </div>
  );
}

type WatchlistResponse = { items: { symbol: string; added_at: string }[] };

export function useWatchlist() {
  const { user, send } = useSession();
  const swr = useSWR<WatchlistResponse>(user ? '/me/watchlist' : null, (p: string) => apiFetch<WatchlistResponse>(p), { revalidateOnFocus: false });
  const symbols = new Set((swr.data?.items ?? []).map(i => i.symbol));
  const toggle = async (symbol: string) => {
    const res = await send<WatchlistResponse>(symbols.has(symbol) ? 'DELETE' : 'PUT', `/me/watchlist/${encodeURIComponent(symbol)}`);
    await swr.mutate(res, { revalidate: false });
  };
  return { signedIn: !!user, symbols, items: swr.data?.items ?? [], loading: swr.isLoading, error: swr.error, toggle };
}

/** Star toggle. Signed-out visitors get a link to sign in instead. */
export function WatchStar({ symbol, watch }: { symbol: string; watch: ReturnType<typeof useWatchlist> }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const authModal = useAuthModal();
  if (!watch.signedIn) {
    return (
      <Link href={`/login?next=${encodeURIComponent(`/coins/${symbol}`)}`} className="star-btn" aria-label={`Sign in to add ${symbol} to your watchlist`} title="Sign in to use the watchlist"
        onClick={e => {
          e.preventDefault();
          e.stopPropagation();
          authModal.open({ message: `Sign in or create a free account to add ${symbol} to your watchlist.` });
        }}>
        <StarIcon filled={false} />
      </Link>
    );
  }
  const on = watch.symbols.has(symbol);
  return (
    <button type="button" className={cn('star-btn', on && 'is-on')} aria-pressed={on} disabled={busy}
      aria-label={on ? `Remove ${symbol} from watchlist` : `Add ${symbol} to watchlist`} title={err ?? (on ? 'In your watchlist' : 'Add to watchlist')}
      onClick={async e => {
        e.preventDefault();
        e.stopPropagation();
        setBusy(true);
        setErr(null);
        try {
          await watch.toggle(symbol);
        } catch (x) {
          setErr(x instanceof Error ? x.message : 'Could not update the watchlist');
        } finally {
          setBusy(false);
        }
      }}>
      <StarIcon filled={on} />
    </button>
  );
}

function StarIcon({ filled }: { filled: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
      <path d="m12 3.5 2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.8l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" />
    </svg>
  );
}

export function PageHeader({ kicker, title, sub, actions }: { kicker: string; title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-[80ch]">
        <div className="kicker">{kicker}</div>
        <h1 className="mt-1.5 text-[26px] font-semibold leading-tight tracking-[-0.02em] sm:text-[30px]">{title}</h1>
        {sub != null && <p className="mt-2 text-[14px] leading-6 text-[color:var(--ink-3)]">{sub}</p>}
      </div>
      {actions != null && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function StatTile({ label, value, foot, tag }: { label: string; value: ReactNode; foot?: ReactNode; tag?: ReactNode }) {
  return (
    <div className="panel flex min-w-0 flex-col gap-1 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-semibold text-[color:var(--ink-3)]">{label}</span>
        {tag}
      </div>
      <div className="min-w-0 truncate font-mono text-[19px] font-semibold tnum">{value}</div>
      {foot != null && <div className="text-[11.5px] leading-5 text-[color:var(--ink-3)]">{foot}</div>}
    </div>
  );
}
