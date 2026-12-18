'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Logo } from '@/components/brand/Logo';
import { FOOTER_LINKS, NAV, isActive } from '@/components/layout/nav';
import { useAuthModal } from '@/components/auth/AuthModal';
import { MarketTicker } from '@/components/layout/MarketTicker';
import { ScrollEffects } from '@/components/layout/ScrollEffects';
import { SiteBackdrop } from '@/components/layout/SiteBackdrop';
import { usePresence } from '@/components/motion/usePresence';
import { SiteMenu } from '@/components/SiteMenu';
import { ThemeToggle } from '@/components/ThemeToggle';
import { useSession } from '@/lib/session';

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <>
      <SiteBackdrop />
      <ScrollEffects />
      <MarketTicker />
      <header className="site-header print:hidden">
        <div className="mx-auto flex h-16 w-full max-w-[1280px] items-center gap-3 px-4 sm:px-6">
          <Link href="/" aria-label="CryptoSentinel home" className="shrink-0">
            <Logo />
          </Link>
          <nav aria-label="Main" className="ml-6 hidden items-center gap-1 lg:flex">
            {NAV.map(item => (
              <Link key={item.href} href={item.href} className="nav-link" aria-current={isActive(pathname, item.href) ? 'page' : undefined}>
                {item.label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle className="hdr-icon hidden lg:grid" />
            <AccountMenu />
            <SiteMenu className="lg:hidden" />
          </div>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1280px] flex-1 px-4 pb-16 pt-6 outline-none sm:px-6">
        {children}
      </main>
      <SiteFooter />
    </>
  );
}

function AccountMenu() {
  const { user, loading, logout } = useSession();
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 160);
  const ref = useRef<HTMLDivElement>(null);
  const router = useRouter();
  const pathname = usePathname();
  const authModal = useAuthModal();

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('pointerdown', onPointer);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onPointer);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (loading) return <span className="hidden h-[38px] w-[84px] sm:block" aria-hidden />;
  if (!user) {
    return (
      <Link href={`/login${pathname && pathname !== '/' && !pathname.startsWith('/login') ? `?next=${encodeURIComponent(pathname)}` : ''}`}
        onClick={e => { e.preventDefault(); authModal.open(); }}
        className="hidden h-[38px] items-center rounded-[10px] border border-[color:var(--line)] px-3.5 text-[13.5px] font-semibold text-[color:var(--fg)] transition hover:bg-[rgb(var(--fg-rgb)/0.06)] sm:inline-flex">
        Sign in
      </Link>
    );
  }
  const initial = (user.display_name || user.email).slice(0, 1).toUpperCase();
  return (
    <div ref={ref} className="relative hidden sm:block">
      <button type="button" className="hdr-icon font-semibold" aria-label="Account menu" aria-expanded={open} onClick={() => setOpen(v => !v)}>{initial}</button>
      {presence.mounted && (
        <div data-state={presence.state} className="anim-pop menu-sheet absolute right-0 top-full z-50 mt-2 w-[240px] rounded-2xl p-1.5">
          <div className="truncate px-3 py-2 text-[12.5px] text-[color:var(--ink-3)]">{user.email}</div>
          {[{ href: '/watchlist', label: 'Watchlist' }, { href: '/account', label: 'Account & preferences' }].map(i => (
            <Link key={i.href} href={i.href} onClick={() => setOpen(false)} className="block rounded-xl px-3 py-2 text-[14px] text-[color:var(--ink-2)] hover:bg-white/[0.06]">{i.label}</Link>
          ))}
          <button type="button" className="block w-full rounded-xl px-3 py-2 text-left text-[14px] text-[color:var(--ink-2)] hover:bg-white/[0.06]"
            onClick={async () => { setOpen(false); await logout(); router.push('/'); }}>Sign out</button>
        </div>
      )}
    </div>
  );
}

function SiteFooter() {
  return (
    <footer className="border-t border-[color:var(--line)] print:hidden">
      <div className="mx-auto flex w-full max-w-[1280px] flex-wrap items-start justify-between gap-6 px-4 py-8 text-[12.5px] text-[color:var(--ink-3)] sm:px-6">
        <div className="max-w-[64ch] space-y-2">
          <Logo size={22} />
          <p>Research and education tool. Forecasts are statistical estimates with large errors. Not investment advice.</p>
          <p>
            Data: exchange candles and tickers from Binance (fallback: Coinbase); market cap, supply and aggregated volume from{' '}
            <a className="underline hover:text-[color:var(--fg)]" href="https://www.coingecko.com" target="_blank" rel="noreferrer">CoinGecko</a>.
            Sentiment study: <a className="underline hover:text-[color:var(--fg)]" href="https://coinmetrics.io/community-network-data/" target="_blank" rel="noreferrer">Coin Metrics</a> (CC BY-NC 4.0) and the{' '}
            <a className="underline hover:text-[color:var(--fg)]" href="https://github.com/soheilrahsaz/cryptoNewsDataset" target="_blank" rel="noreferrer">CryptoPanic news dataset</a> (CC0), publisher RSS feeds and the{' '}
            <a className="underline hover:text-[color:var(--fg)]" href="https://www.gdeltproject.org/" target="_blank" rel="noreferrer">GDELT Project</a>.
          </p>
        </div>
        <nav aria-label="Footer" className="flex flex-wrap gap-x-5 gap-y-2">
          {FOOTER_LINKS.map(l => <Link key={l.href} href={l.href} className="hover:text-[color:var(--fg)]">{l.label}</Link>)}
        </nav>
      </div>
    </footer>
  );
}
