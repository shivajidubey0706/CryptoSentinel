'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { ErrorBox, Loading, Panel } from '@/components/dashboard/Panel';
import { CoinTable } from '@/components/market/MarketsView';
import { PageHeader, useWatchlist } from '@/components/market/bits';
import { Button } from '@/components/ui';
import { useApi } from '@/lib/api';
import { fmtDate } from '@/lib/format';
import type { CoinsResponse } from '@/lib/market';
import { useSession } from '@/lib/session';
import { setTheme } from '@/lib/theme';

/** Renders children only for signed-in users; sends others to /login. */
export function RequireAuth({ next, children }: { next: string; children: ReactNode }) {
  const { user, loading, error } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (!loading && !user && !error) router.replace(`/login?next=${encodeURIComponent(next)}`);
  }, [loading, user, error, next, router]);
  if (error) return <ErrorBox error={error} />;
  if (!user) return <Loading height={240} />;
  return <>{children}</>;
}

export function WatchlistView() {
  return (
    <RequireAuth next="/watchlist">
      <WatchlistInner />
    </RequireAuth>
  );
}

function WatchlistInner() {
  const watch = useWatchlist();
  const coins = useApi<CoinsResponse>('/market/coins?limit=200', { refreshInterval: 60_000 });
  const rows = (coins.data?.coins ?? []).filter(c => watch.symbols.has(c.symbol));
  return (
    <div className="space-y-5">
      <PageHeader kicker="Watchlist" title="Your watchlist" sub="Coins you starred, with the same live data as the markets table. Saved to your account." />
      {coins.error ? <ErrorBox error={coins.error} onRetry={() => coins.mutate()} /> : !coins.data || watch.loading ? <Loading height={260} /> : (
        watch.items.length === 0 ? (
          <Panel title="Nothing here yet">
            <p className="text-[14px] text-[color:var(--ink-2)]">Open the <Link href="/markets" className="text-[color:var(--accent-text)] hover:underline">markets table</Link> and click the star next to a coin.</p>
          </Panel>
        ) : <CoinTable rows={rows} />
      )}
    </div>
  );
}

type Prefs = { default_coin: string; default_horizon: number; chart_range: string; theme: 'system' | 'light' | 'dark'; show_indicators: boolean };
type PrefsResponse = { preferences: Prefs; options: { coins: string[]; horizons: number[] } };

export function AccountView() {
  return (
    <RequireAuth next="/account">
      <AccountInner />
    </RequireAuth>
  );
}

function Msg({ ok, text }: { ok: boolean; text: string | null }) {
  if (!text) return null;
  return <p role={ok ? 'status' : 'alert'} className={`text-[13px] ${ok ? 'text-[color:var(--up)]' : 'text-[color:var(--down)]'}`}>{text}</p>;
}

function AccountInner() {
  const { user, send, logout, refresh } = useSession();
  const router = useRouter();
  const prefs = useApi<PrefsResponse>('/me/preferences');
  const [prefMsg, setPrefMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pwMsg, setPwMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [delMsg, setDelMsg] = useState<string | null>(null);

  const savePrefs = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = {
      default_coin: String(f.get('default_coin')), default_horizon: Number(f.get('default_horizon')),
      chart_range: String(f.get('chart_range')), theme: String(f.get('theme')) as Prefs['theme'], show_indicators: f.get('show_indicators') === 'on',
    };
    try {
      const r = await send<PrefsResponse>('PUT', '/me/preferences', body);
      await prefs.mutate({ ...prefs.data!, preferences: r.preferences }, { revalidate: false });
      if (body.theme !== 'system') setTheme(body.theme);
      setPrefMsg({ ok: true, text: 'Preferences saved.' });
    } catch (x) {
      setPrefMsg({ ok: false, text: x instanceof Error ? x.message : 'Could not save' });
    }
  };

  const changePw = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    if (f.get('new_password') !== f.get('confirm')) {
      setPwMsg({ ok: false, text: 'The new passwords do not match.' });
      return;
    }
    try {
      await send('POST', '/me/password', { current_password: String(f.get('current_password')), new_password: String(f.get('new_password')) });
      await refresh();
      form.reset();
      setPwMsg({ ok: true, text: 'Password changed. Other devices were signed out.' });
    } catch (x) {
      setPwMsg({ ok: false, text: x instanceof Error ? x.message : 'Could not change the password' });
    }
  };

  const deleteAccount = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!window.confirm('Delete your account, watchlist and preferences permanently?')) return;
    try {
      await send('POST', '/me/delete', { password: String(new FormData(e.currentTarget).get('password')) });
      await refresh();
      router.replace('/');
    } catch (x) {
      setDelMsg(x instanceof Error ? x.message : 'Could not delete the account');
    }
  };

  const p = prefs.data?.preferences;
  return (
    <div className="space-y-5">
      <PageHeader kicker="Account" title={user?.display_name || user?.email || 'Account'} sub={<>Signed in as {user?.email} · member since {fmtDate(user?.created_at)}</>}
        actions={<Button variant="secondary" size="sm" onClick={async () => { await logout(); router.replace('/'); }}>Sign out</Button>} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Preferences" sub="Saved to your account and used across the site.">
          {prefs.error ? <ErrorBox error={prefs.error} /> : !p ? <Loading height={200} /> : (
            <form onSubmit={savePrefs} className="grid gap-4 sm:grid-cols-2">
              <label><span className="label">Default coin</span>
                <select name="default_coin" defaultValue={p.default_coin} className="text-input">{prefs.data!.options.coins.map(c => <option key={c}>{c}</option>)}</select></label>
              <label><span className="label">Default forecast horizon</span>
                <select name="default_horizon" defaultValue={p.default_horizon} className="text-input">{prefs.data!.options.horizons.map(h => <option key={h} value={h}>{h} day{h > 1 ? 's' : ''}</option>)}</select></label>
              <label><span className="label">Default chart range</span>
                <select name="chart_range" defaultValue={p.chart_range} className="text-input">{['1M', '3M', '6M', '1Y', '3Y', 'ALL'].map(r => <option key={r}>{r}</option>)}</select></label>
              <label><span className="label">Theme</span>
                <select name="theme" defaultValue={p.theme} className="text-input"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
              <label className="flex items-center gap-2 text-[13px] text-[color:var(--ink-2)] sm:col-span-2"><input type="checkbox" name="show_indicators" defaultChecked={p.show_indicators} /> Show moving averages on charts</label>
              <div className="flex items-center gap-3 sm:col-span-2"><Button type="submit" size="sm">Save preferences</Button><Msg ok={!!prefMsg?.ok} text={prefMsg?.text ?? null} /></div>
            </form>
          )}
        </Panel>
        <Panel title="Change password" sub="Changing it signs out every other session.">
          <form onSubmit={changePw} className="space-y-3">
            <label className="block"><span className="label">Current password</span><input name="current_password" type="password" autoComplete="current-password" className="text-input" required maxLength={128} /></label>
            <label className="block"><span className="label">New password</span><input name="new_password" type="password" autoComplete="new-password" className="text-input" required minLength={10} maxLength={128} /></label>
            <label className="block"><span className="label">Repeat new password</span><input name="confirm" type="password" autoComplete="new-password" className="text-input" required maxLength={128} /></label>
            <div className="flex items-center gap-3"><Button type="submit" size="sm">Change password</Button><Msg ok={!!pwMsg?.ok} text={pwMsg?.text ?? null} /></div>
          </form>
        </Panel>
      </div>
      <Panel title="Delete account" sub="Removes your account, sessions, watchlist and preferences. This cannot be undone.">
        <form onSubmit={deleteAccount} className="flex flex-wrap items-end gap-3">
          <label className="min-w-[240px] flex-1"><span className="label">Confirm with your password</span><input name="password" type="password" autoComplete="current-password" className="text-input" required maxLength={128} /></label>
          <Button type="submit" variant="danger" size="sm">Delete my account</Button>
          <Msg ok={false} text={delMsg} />
        </form>
      </Panel>
    </div>
  );
}
