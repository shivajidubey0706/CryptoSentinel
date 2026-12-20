'use client';

// Sign-in / sign-up dialog. It opens by itself once per browser for a
// visitor who is not signed in (first visit), and on demand from the header
// or a signed-out watchlist star. "Continue as guest" closes it for good;
// every public page works without an account.
//
// It uses the same backend session as the /login page: an HttpOnly cookie
// set by FastAPI. Nothing secret is kept in JavaScript or browser storage;
// the only thing stored locally is a "welcome already shown" flag.

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Field, FormError, PasswordField } from '@/components/auth/AuthForms';
import { Logo } from '@/components/brand/Logo';
import { CoinField } from '@/components/motion/CoinField';
import { usePresence } from '@/components/motion/usePresence';
import { Button } from '@/components/ui';
import { useSession } from '@/lib/session';

type Mode = 'login' | 'signup';
type OpenOptions = { mode?: Mode; message?: string };
type AuthModalValue = { open: (opts?: OpenOptions) => void };

const Ctx = createContext<AuthModalValue | null>(null);
const SEEN_KEY = 'cs.welcome-shown.v1';
const AUTH_PATHS = ['/login', '/signup', '/forgot-password', '/reset-password'];
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
let seenThisTab = false; // fallback when storage is blocked: once per tab

function welcomeSeen() {
  try {
    return seenThisTab || window.localStorage.getItem(SEEN_KEY) === '1';
  } catch {
    return seenThisTab;
  }
}
function markWelcomeSeen() {
  seenThisTab = true;
  try {
    window.localStorage.setItem(SEEN_KEY, '1');
  } catch {
    /* private mode: the in-memory flag still stops repeats in this tab */
  }
}

export function useAuthModal(): AuthModalValue {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error('useAuthModal must be used inside <AuthModalProvider>');
  return ctx;
}

export function AuthModalProvider({ children }: { children: ReactNode }) {
  const { user, loading, error } = useSession();
  const pathname = usePathname();
  const [state, setState] = useState<{ open: boolean; mode: Mode; message?: string; welcome: boolean; n: number }>({ open: false, mode: 'login', welcome: false, n: 0 });

  // First visit: wait until we know the visitor is signed out (and the
  // backend answered), then show the welcome dialog once.
  useEffect(() => {
    if (loading || user || error || welcomeSeen() || AUTH_PATHS.some(p => pathname?.startsWith(p))) return;
    const t = window.setTimeout(() => {
      if (welcomeSeen()) return;
      markWelcomeSeen();
      setState(s => ({ open: true, mode: 'login', welcome: true, n: s.n + 1 }));
    }, 900);
    return () => window.clearTimeout(t);
  }, [loading, user, error, pathname]);

  const open = useCallback((opts?: OpenOptions) => {
    markWelcomeSeen();
    setState(s => ({ open: true, mode: opts?.mode ?? 'login', message: opts?.message, welcome: false, n: s.n + 1 }));
  }, []);
  const close = useCallback(() => setState(s => ({ ...s, open: false })), []);
  const value = useMemo(() => ({ open }), [open]);

  return (
    <Ctx.Provider value={value}>
      {children}
      <AuthDialog open={state.open} openCount={state.n} initialMode={state.mode} message={state.message} welcome={state.welcome} onClose={close} />
    </Ctx.Provider>
  );
}

function AuthDialog({ open, openCount, initialMode, message, welcome, onClose }: { open: boolean; openCount: number; initialMode: Mode; message?: string; welcome: boolean; onClose: () => void }) {
  const presence = usePresence(open, 220);
  const panel = useRef<HTMLDivElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    returnFocus.current = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusFirst = window.setTimeout(() => (panel.current?.querySelector<HTMLElement>('input') ?? panel.current?.querySelector<HTMLElement>('button'))?.focus(), 30);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !panel.current) return;
      // keep keyboard focus inside the dialog
      const items = [...panel.current.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])')];
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      window.clearTimeout(focusFirst);
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      returnFocus.current?.focus?.();
    };
  }, [open, onClose]);

  if (!presence.mounted) return null;
  return (
    <>
      <div className="modal-backdrop" data-state={presence.state} aria-hidden onClick={onClose} />
      <div className="modal-wrap" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
        <div ref={panel} role="dialog" aria-modal="true" aria-labelledby="auth-title" aria-describedby="auth-desc" className="modal-panel" data-state={presence.state}>
          {/* key: each opening starts from a clean form in the requested mode */}
          <AuthPanel key={openCount} initialMode={initialMode} message={message} welcome={welcome} onClose={onClose} />
        </div>
      </div>
    </>
  );
}

type Errors = Partial<Record<'email' | 'password' | 'name', string>>;

function validate(mode: Mode, f: { email: string; password: string; name: string }): Errors {
  const e: Errors = {};
  if (!f.email.trim()) e.email = 'Enter your e-mail address.';
  else if (!EMAIL_RE.test(f.email.trim()) || f.email.length > 254) e.email = 'That does not look like a valid e-mail address.';
  if (!f.password) e.password = 'Enter your password.';
  else if (mode === 'signup' && f.password.length < 10) e.password = 'Use at least 10 characters.';
  else if (f.password.length > 128) e.password = 'Passwords are limited to 128 characters.';
  if (mode === 'signup' && f.name.length > 60) e.name = 'Keep the display name under 60 characters.';
  return e;
}

function AuthPanel({ initialMode, message, welcome, onClose }: { initialMode: Mode; message?: string; welcome: boolean; onClose: () => void }) {
  const { login, register } = useSession();
  const [mode, setMode] = useState<Mode>(initialMode);
  const [form, setForm] = useState({ email: '', password: '', name: '' });
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const errors = validate(mode, form);
  const show = (k: keyof Errors) => (submitted || touched[k] ? errors[k] : undefined);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm(f => ({ ...f, [k]: e.target.value }));
  // An error appearing while a button is being pressed would move the button
  // away from the pointer and the click would be lost, so wait in that case.
  const blur = (k: keyof typeof form) => (e: React.FocusEvent<HTMLInputElement>) => {
    if (form[k] && !e.relatedTarget?.closest('a, button')) setTouched(t => ({ ...t, [k]: true }));
  };

  useEffect(() => {
    if (!done) return;
    const t = window.setTimeout(onClose, 1600);
    return () => window.clearTimeout(t);
  }, [done, onClose]);

  const switchMode = (m: Mode) => {
    setMode(m);
    setSubmitted(false);
    setTouched({});
    setServerError(null);
  };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setSubmitted(true);
    setServerError(null);
    if (Object.keys(errors).length) {
      e.currentTarget.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    setBusy(true);
    try {
      if (mode === 'login') await login(form.email.trim(), form.password);
      else await register(form.email.trim(), form.password, form.name.trim());
      setForm(f => ({ ...f, password: '' }));
      setDone(mode === 'login' ? 'Signed in' : 'Account created');
    } catch (x) {
      setServerError(x instanceof Error ? x.message : 'Something went wrong. Try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="modal-hero">
        <CoinField density="light" />
        <div className="relative flex items-start justify-between gap-3">
          <Logo size={26} />
          <button type="button" className="icon-btn -mr-2 -mt-1" aria-label="Close and continue as guest" onClick={onClose}>
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>
        <h2 id="auth-title" className="relative mt-4 text-[22px] font-semibold tracking-[-0.02em]">
          {done ? done : mode === 'login' ? (welcome ? 'Welcome to CryptoSentinel' : 'Sign in') : 'Create your free account'}
        </h2>
        <p id="auth-desc" className="relative mt-1.5 text-[13.5px] leading-6 text-[color:var(--ink-2)]">
          {message ?? 'Market data, charts and forecasts are free to browse. An account adds:'}
        </p>
        {!done && !message && (
          <ul className="relative mt-2 space-y-1 text-[13px] text-[color:var(--ink-2)]">
            {['A watchlist saved to your account', 'Your default coin, horizon and chart range', 'The same verified data, nothing paywalled'].map(t => (
              <li key={t} className="flex items-center gap-2"><CheckIcon />{t}</li>
            ))}
          </ul>
        )}
      </div>

      <div className="p-6 pt-5">
        {done ? (
          <div role="status" className="flex flex-col items-center gap-3 py-4 text-center">
            <svg viewBox="0 0 52 52" width="56" height="56" aria-hidden>
              <circle cx="26" cy="26" r="24" fill="rgb(var(--up-rgb) / 0.12)" stroke="var(--up)" strokeWidth="2" />
              <path className="success-check" pathLength={1} d="M15 27l7 7 15-16" fill="none" stroke="var(--up)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <p className="text-[14px] text-[color:var(--ink-2)]">{done}. Your watchlist and preferences are now saved to your account.</p>
          </div>
        ) : (
          <>
            <div className="seg mb-5 w-full" role="group" aria-label="Choose sign in or create account">
              <button type="button" className="flex-1" aria-pressed={mode === 'login'} onClick={() => switchMode('login')}>Sign in</button>
              <button type="button" className="flex-1" aria-pressed={mode === 'signup'} onClick={() => switchMode('signup')}>Create account</button>
            </div>
            <form onSubmit={submit} noValidate className="space-y-4">
              {mode === 'signup' && (
                <Field id="m-name" label="Display name (optional)" autoComplete="nickname" maxLength={80} value={form.name}
                  onChange={set('name')} onBlur={blur('name')} error={show('name')} />
              )}
              <Field id="m-email" type="email" label="E-mail" autoComplete="email" inputMode="email" maxLength={254} value={form.email}
                onChange={set('email')} onBlur={blur('email')} error={show('email')} />
              <PasswordField id="m-password" label="Password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} maxLength={200}
                value={form.password} onChange={set('password')} onBlur={blur('password')} error={show('password')}
                hint={mode === 'signup' ? 'At least 10 characters. A long passphrase is best.' : undefined} />
              <FormError error={serverError} />
              <Button type="submit" block disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner mr-2 align-[-2px]" aria-hidden />{mode === 'login' ? 'Signing in…' : 'Creating account…'}</> : mode === 'login' ? 'Sign in' : 'Create account'}
              </Button>
              <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                {mode === 'login'
                  ? <Link href="/forgot-password" onClick={onClose} className="text-[color:var(--ink-3)] hover:text-[color:var(--fg)] hover:underline">Forgot password?</Link>
                  : <span className="text-[color:var(--ink-3)]">By signing up you accept the <Link href="/terms" onClick={onClose} className="underline">terms</Link>.</span>}
                <button type="button" onClick={onClose} className="font-semibold text-[color:var(--accent-text)] hover:underline">Continue as guest →</button>
              </div>
            </form>
          </>
        )}
      </div>
    </>
  );
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="var(--up)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0">
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  );
}
