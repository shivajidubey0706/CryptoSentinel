'use client';

import Link from 'next/link';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { CoinCardSkeleton, Skeleton } from '@/components/ui';
import { HeroBackdrop } from '@/components/landing/HeroBackdrop';
import { HeroPreview } from '@/components/landing/HeroPreview';
import { Change, CoinIcon, FlashValue, FreshnessBadge, Reveal } from '@/components/market/bits';
import { useApi } from '@/lib/api';
import { fmtDate, fmtUsd } from '@/lib/format';
import type { ModelsResponse, OverviewResponse } from '@/lib/market';
import { BASELINES, PROVIDER_NAMES } from '@/lib/market';

const FEATURES = [
  { title: 'Verifiable market data', body: 'Daily candles from Binance (Coinbase as fallback), market cap and supply from CoinGecko. Every value carries its source and timestamp; stale data is flagged, never filled in.', href: '/markets' },
  { title: 'Charts and indicators', body: 'Candlesticks with exchange volume and trade counts back to each coin’s listing, moving averages, RSI and MACD on UTC-day closes.', href: '/coins/BTC' },
  { title: 'Risk analytics', body: 'Realised volatility, maximum and current drawdown, historical VaR and CVaR, beta to Bitcoin and historical stress scenarios.', href: '/coins/ETH' },
  { title: 'Forecasts with a track record', body: '1-day and 7-day return forecasts compared with naive baselines on an untouched test year, with intervals whose coverage is measured.', href: '/predictions' },
  { title: 'Watchlist and preferences', body: 'A free account keeps your starred coins and settings. Passwords are salted and hashed; sessions are HttpOnly cookies.', href: '/signup' },
  { title: 'Open methodology', body: 'Walk-forward validation, leakage tests, cost-aware backtests and a sentiment research study, all documented.', href: '/help' },
];

const STEPS = [
  ['Ingest', 'Completed daily candles, 24 h tickers and market snapshots are fetched, validated and stored with UTC timestamps.'],
  ['Engineer', 'Returns, volatility, candle range, moving-average gaps, RSI, MACD, volume and BTC context, using only data known at each close.'],
  ['Evaluate', 'Expanding walk-forward with an embargo; models are chosen on validation data and judged on a final year they never saw.'],
  ['Publish', 'Forecasts are stored when made and later compared with what happened. Nothing is retrained when you load a page.'],
];

/** Moves the soft spotlight of the panel under the pointer (CSS vars only). */
function spotlight(e: ReactPointerEvent<HTMLElement>) {
  const card = (e.target as HTMLElement).closest<HTMLElement>('.spotlight');
  if (!card) return;
  const r = card.getBoundingClientRect();
  card.style.setProperty('--mx', `${e.clientX - r.left}px`);
  card.style.setProperty('--my', `${e.clientY - r.top}px`);
}

export function Landing() {
  const overview = useApi<OverviewResponse>('/market/overview', { refreshInterval: 60_000 });
  const models = useApi<ModelsResponse>('/price-models');
  const coins = overview.data?.coins ?? [];
  const top = coins.slice(0, 6);
  const btc = coins.find(c => c.symbol === 'BTC');
  const m = models.data?.models ?? [];
  const nonBaseline = m.filter(x => !BASELINES.has(x.regressor));
  const testWins = nonBaseline.filter(x => (x.rmse.test[x.regressor] ?? 1) < (x.rmse.test.zero ?? 0)).length;
  const lastDay = coins.map(c => c.last_candle?.date).filter(Boolean).sort().at(-1);
  const providers = [...new Set(coins.map(c => c.price?.provider).filter(Boolean) as string[])].map(p => PROVIDER_NAMES[p] ?? p);

  return (
    <div className="-mt-6 pb-6">
      {/* ── Hero ── */}
      <section className="relative isolate pb-14 pt-12 sm:pt-16">
        {/* full-bleed: viewport width minus the scrollbar (--sbw, measured by ScrollEffects) */}
        <div className="absolute inset-y-0 left-1/2 -z-10 -translate-x-1/2" style={{ width: 'calc(100vw - var(--sbw, 0px))' }}><HeroBackdrop /></div>
        <div className="grid items-center gap-10 lg:grid-cols-[1.08fr_0.92fr] lg:gap-14">
          <div className="text-center lg:text-left">
            <div className="hero-in flex justify-center lg:justify-start">
              {btc?.price ? (
                <span className="hero-pill">
                  <FreshnessBadge compact freshness={btc.price.freshness} asOf={btc.price.as_of} age={btc.price.age_seconds} provider={btc.price.provider} />
                  <span>Prices from {providers.join(' & ') || 'exchanges'} · candles to {fmtDate(lastDay)}</span>
                </span>
              ) : overview.error ? (
                <span className="hero-pill"><span className="fresh-badge fresh-stale">Unavailable</span> Market data service not reachable</span>
              ) : <span className="skel h-7 w-72 rounded-full" />}
            </div>
            <div className="kicker hero-in mt-6" style={{ animationDelay: '60ms' }}>CryptoSentinel · crypto analytics, research grade</div>
            <h1 className="hero-in mt-3 text-balance text-[38px] font-semibold leading-[1.05] tracking-[-0.035em] sm:text-[54px] lg:text-[50px] xl:text-[56px]" style={{ animationDelay: '110ms' }}>
              Market data you can verify.<br /><span className="text-gradient">Forecasts that show their record.</span>
            </h1>
            <p className="hero-in mx-auto mt-5 max-w-[56ch] text-[16px] leading-7 text-[color:var(--ink-2)] lg:mx-0" style={{ animationDelay: '170ms' }}>
              Real exchange and market data for {coins.length || 'leading'} cryptocurrencies, with indicators, risk measures and machine-learning forecasts,
              each one shown next to how it really performed against a simple “no change” baseline.
            </p>
            <div className="hero-in mt-8 flex flex-wrap justify-center gap-3 lg:justify-start" style={{ animationDelay: '230ms' }}>
              <Link href="/markets" className="btn btn-primary">Explore markets <span aria-hidden>→</span></Link>
              <Link href="/models" className="btn btn-ghost">Model performance</Link>
              <button type="button" className="btn text-[color:var(--accent-text)] hover:underline" onClick={() => window.dispatchEvent(new Event('cs:open-ask-ai'))}>
                <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden><path d="M12 2.5l1.9 5.4 5.6 1.6-5.6 1.7L12 16.6l-1.9-5.4-5.6-1.7 5.6-1.6z" /></svg>
                Ask AI
              </button>
            </div>
          </div>
          <HeroPreview coin={btc} />
        </div>

        <Reveal className="mt-14">
          <div className="mb-3 flex items-end justify-between gap-3">
            <h2 className="text-[13px] font-semibold uppercase tracking-[0.14em] text-[color:var(--ink-3)]">Market overview</h2>
            <Link href="/markets" className="text-[12.5px] font-semibold text-[color:var(--accent-text)] hover:underline">All {coins.length || ''} coins →</Link>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6" aria-label="Current prices">
            {overview.error && !overview.data && <p className="col-span-full text-center text-[13px] text-[color:var(--ink-3)]">Prices are unavailable right now ({overview.error.message}).</p>}
            {!overview.data && !overview.error && Array.from({ length: 6 }, (_, i) => <CoinCardSkeleton key={i} />)}
            {top.map(c => (
              <Link key={c.symbol} href={`/coins/${c.symbol}`} className="coin-card panel p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-[13px] font-semibold"><CoinIcon src={c.image_url} symbol={c.symbol} size={20} />{c.symbol}</span>
                  {c.price && <FreshnessBadge compact freshness={c.price.freshness} asOf={c.price.as_of} age={c.price.age_seconds} provider={c.price.provider} />}
                </div>
                <div className="mt-2 font-mono text-[16px] font-semibold tnum"><FlashValue value={c.price?.value}>{fmtUsd(c.price?.value)}</FlashValue></div>
                <Change value={c.price?.change_pct_24h} className="text-[12px]" />
              </Link>
            ))}
          </div>
        </Reveal>
      </section>

      <div className="section-sep" />

      {/* ── Features ── */}
      <section className="mx-auto max-w-[1100px] py-16">
        <Reveal>
          <div className="kicker text-center">The platform</div>
          <h2 className="mt-2 text-center text-[28px] font-semibold tracking-[-0.02em]">Everything on one page, with its source</h2>
        </Reveal>
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" onPointerMove={spotlight}>
          {FEATURES.map((f, i) => (
            <Reveal key={f.title} delay={i * 60} variant={i % 3 === 0 ? 'left' : i % 3 === 2 ? 'right' : 'up'}>
              <Link href={f.href} className="coin-card spotlight panel block h-full p-5">
                <span aria-hidden className="mb-3 block h-1 w-8 rounded-full bg-gradient-to-r from-[color:var(--accent)] to-[color:var(--cyan)]" />
                <h3 className="text-[15.5px] font-semibold">{f.title}</h3>
                <p className="mt-2 text-[13.5px] leading-6 text-[color:var(--ink-3)]">{f.body}</p>
              </Link>
            </Reveal>
          ))}
        </div>
      </section>

      <div className="section-sep" />

      {/* ── Honest results ── */}
      <section className="mx-auto max-w-[1100px] py-16">
        <Reveal variant="scale">
          <div className="panel grid gap-6 p-6 sm:p-8 lg:grid-cols-[1fr_1.2fr]">
            <div>
              <div className="kicker">Honest results</div>
              <h2 className="mt-2 text-[24px] font-semibold tracking-[-0.02em]">What the models actually achieved</h2>
              <p className="mt-3 text-[14px] leading-7 text-[color:var(--ink-2)]">
                Short-term crypto returns are close to unpredictable from past prices. We report that plainly: each forecast is shown next to
                a “no change” baseline and a test year the model never saw during development.
              </p>
              <Link href="/models" className="mt-4 inline-block text-[13.5px] font-semibold text-[color:var(--accent-text)] hover:underline">Full evaluation →</Link>
            </div>
            <div className="grid grid-cols-2 gap-3 self-center">
              {models.error ? <p className="col-span-2 text-[13px] text-[color:var(--ink-3)]">Model results unavailable ({models.error.message}).</p> : !models.data ? (
                <><Skeleton className="h-[96px]" /><Skeleton className="h-[96px]" /><Skeleton className="h-[96px]" /><Skeleton className="h-[96px]" /></>
              ) : (
                <>
                  <Fact value={String(m.length)} label="coin × horizon models evaluated" />
                  <Fact value={`${m.filter(x => BASELINES.has(x.regressor)).length}`} label="where a naive baseline won on validation" />
                  <Fact value={`${testWins} / ${nonBaseline.length}`} label="ML picks that beat no-change on the test year" />
                  <Fact value={`${m.filter(x => !BASELINES.has(x.classifier)).length} / ${m.length}`} label="direction models that beat the base rate" note="(validation Brier score)" />
                </>
              )}
            </div>
          </div>
        </Reveal>
      </section>

      <div className="section-sep" />

      {/* ── How it works ── */}
      <section className="mx-auto max-w-[1100px] py-16">
        <Reveal><div className="kicker">Pipeline</div><h2 className="mt-2 text-[26px] font-semibold tracking-[-0.02em]">How it works</h2></Reveal>
        <ol className="mt-6 grid gap-4 md:grid-cols-4" onPointerMove={spotlight}>
          {STEPS.map(([t, b], i) => (
            <Reveal key={t} delay={i * 80}>
              <li className="spotlight panel h-full p-5">
                <span className="font-mono text-[12px] text-[color:var(--cyan)]">0{i + 1}</span>
                <h3 className="mt-1 text-[15px] font-semibold">{t}</h3>
                <p className="mt-2 text-[13px] leading-6 text-[color:var(--ink-3)]">{b}</p>
              </li>
            </Reveal>
          ))}
        </ol>
      </section>

      <Reveal>
        <p className="mx-auto max-w-[80ch] text-center text-[12.5px] leading-6 text-[color:var(--ink-3)]">
          CryptoSentinel is a research and education tool. It does not give investment advice, hold funds or place trades. Crypto assets are
          highly volatile and you can lose all of the money you put in. <Link href="/risk" className="underline">Read the risk disclosure</Link>.
        </p>
      </Reveal>
    </div>
  );
}

function Fact({ value, label, note }: { value: string; label: string; note?: string }) {
  return (
    <div className="rounded-xl border border-[color:var(--line)] bg-[rgb(var(--bg-rgb)/0.3)] p-4">
      <div className="font-mono text-[26px] font-semibold tnum">{value}</div>
      <div className="mt-1 text-[12.5px] leading-5 text-[color:var(--ink-3)]">{label} {note && <span className="opacity-80">{note}</span>}</div>
    </div>
  );
}
