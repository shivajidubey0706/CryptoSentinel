'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { Button } from '@/components/ui';
import { apiSend } from '@/lib/api';
import { useSession } from '@/lib/session';

/** Only same-site paths may be used as a post-login redirect. */
export function safeNext(raw: string | null) {
  return raw && raw.startsWith('/') && !raw.startsWith('//') ? raw : '/watchlist';
}

function Shell({ title, sub, children, foot }: { title: string; sub?: ReactNode; children: ReactNode; foot?: ReactNode }) {
  return (
    <section className="auth-card view-fade">
      <div className="panel p-6 sm:p-7">
        <h1 className="text-[24px] font-semibold tracking-[-0.02em]">{title}</h1>
        {sub && <p className="mt-1.5 text-[13.5px] leading-6 text-[color:var(--ink-3)]">{sub}</p>}
        <div className="mt-5">{children}</div>
      </div>
      {foot && <p className="mt-4 text-center text-[13px] text-[color:var(--ink-3)]">{foot}</p>}
    </section>
  );
}

type FieldProps = React.InputHTMLAttributes<HTMLInputElement> & { id: string; label: string; hint?: string; error?: string | null };

function describedBy(id: string, hint?: string, error?: string | null) {
  return [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ') || undefined;
}

export function Field({ id, label, hint, error, ...props }: FieldProps) {
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      <input id={id} className="text-input" aria-invalid={error ? true : undefined} aria-describedby={describedBy(id, hint, error)} {...props} />
      {hint && <p id={`${id}-hint`} className="mt-1 text-[11.5px] text-[color:var(--ink-3)]">{hint}</p>}
      {error && <p id={`${id}-error`} className="field-error">{error}</p>}
    </div>
  );
}

/** Password input with a show/hide toggle. The value only ever lives in the
 * input element and is sent once to the backend; it is never stored. */
export function PasswordField({ id, label, hint, error, ...props }: Omit<FieldProps, 'type'>) {
  const [shown, setShown] = useState(false);
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      <div className="pw-wrap">
        <input id={id} type={shown ? 'text' : 'password'} className="text-input" aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, hint, error)} autoCapitalize="none" spellCheck={false} {...props} />
        <button type="button" className="icon-btn" aria-label={shown ? 'Hide password' : 'Show password'} aria-pressed={shown} aria-controls={id}
          onClick={() => setShown(v => !v)}>
          <EyeIcon off={shown} />
        </button>
      </div>
      {hint && <p id={`${id}-hint`} className="mt-1 text-[11.5px] text-[color:var(--ink-3)]">{hint}</p>}
      {error && <p id={`${id}-error`} className="field-error">{error}</p>}
    </div>
  );
}

function EyeIcon({ off }: { off: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12Z" />
      <circle cx="12" cy="12" r="2.8" />
      {off && <path d="m4 4 16 16" />}
    </svg>
  );
}

export function FormError({ error }: { error: string | null }) {
  if (!error) return null;
  return <p role="alert" className="rounded-lg border border-[rgb(var(--down-rgb)/0.35)] bg-[rgb(var(--down-rgb)/0.07)] px-3 py-2 text-[13px] text-[color:var(--ink-2)]">{error}</p>;
}

function useRedirectIfSignedIn(next: string) {
  const { user } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (user) router.replace(next);
  }, [user, next, router]);
}

export function LoginForm() {
  const params = useSearchParams();
  const next = safeNext(params.get('next'));
  const { login } = useSession();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useRedirectIfSignedIn(next);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await login(String(f.get('email')), String(f.get('password')));
    } catch (x) {
      setError(x instanceof Error ? x.message : 'Sign-in failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Sign in" sub="Market data and forecasts are public. An account adds a saved watchlist and preferences."
      foot={<>No account? <Link href={`/signup?next=${encodeURIComponent(next)}`} className="text-[color:var(--accent-text)] hover:underline">Create one</Link></>}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field id="email" name="email" type="email" label="E-mail" autoComplete="email" required maxLength={254} />
        <PasswordField id="password" name="password" label="Password" autoComplete="current-password" required maxLength={128} />
        <FormError error={error} />
        <Button type="submit" block disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
        <p className="text-center text-[12.5px]"><Link href="/forgot-password" className="text-[color:var(--ink-3)] hover:text-[color:var(--fg)] hover:underline">Forgot your password?</Link></p>
      </form>
    </Shell>
  );
}

export function SignupForm() {
  const params = useSearchParams();
  const next = safeNext(params.get('next'));
  const { register } = useSession();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useRedirectIfSignedIn(next);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const pw = String(f.get('password'));
    if (pw !== String(f.get('confirm'))) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await register(String(f.get('email')), pw, String(f.get('name') || ''));
    } catch (x) {
      setError(x instanceof Error ? x.message : 'Sign-up failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Create an account" sub="Free. We store your e-mail, a salted password hash and your watchlist; nothing else."
      foot={<>Already registered? <Link href={`/login?next=${encodeURIComponent(next)}`} className="text-[color:var(--accent-text)] hover:underline">Sign in</Link></>}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field id="name" name="name" label="Display name (optional)" autoComplete="nickname" maxLength={60} />
        <Field id="email" name="email" type="email" label="E-mail" autoComplete="email" required maxLength={254} />
        <PasswordField id="password" name="password" label="Password" autoComplete="new-password" required minLength={10} maxLength={128}
          hint="At least 10 characters. A long passphrase is best." />
        <PasswordField id="confirm" name="confirm" label="Repeat password" autoComplete="new-password" required maxLength={128} />
        <FormError error={error} />
        <Button type="submit" block disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</Button>
        <p className="text-[11.5px] leading-5 text-[color:var(--ink-3)]">By creating an account you accept the <Link href="/terms" className="underline">terms</Link> and the <Link href="/risk" className="underline">risk disclosure</Link>.</p>
      </form>
    </Shell>
  );
}

export function ForgotPasswordForm() {
  const [done, setDone] = useState<{ message: string; configured: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await apiSend<{ message: string; email_delivery_configured: boolean }>('POST', '/auth/password-reset/request', { email: String(new FormData(e.currentTarget).get('email')) });
      setDone({ message: r.message, configured: r.email_delivery_configured });
    } catch (x) {
      setError(x instanceof Error ? x.message : 'Request failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Reset your password" foot={<Link href="/login" className="hover:underline">Back to sign in</Link>}>
      {done ? (
        <div className="space-y-3 text-[14px] leading-6 text-[color:var(--ink-2)]">
          <p>{done.message}</p>
          {!done.configured && <p className="text-[12.5px] text-[color:var(--warn)]">Note: e-mail delivery is not configured on this server, so no message can be sent. The administrator needs to set the SMTP settings.</p>}
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4" noValidate>
          <Field id="email" name="email" type="email" label="E-mail" autoComplete="email" required maxLength={254} />
          <FormError error={error} />
          <Button type="submit" block disabled={busy}>{busy ? 'Sending…' : 'Send reset link'}</Button>
        </form>
      )}
    </Shell>
  );
}

export function ResetPasswordForm() {
  const token = useSearchParams().get('token') ?? '';
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get('password') !== f.get('confirm')) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiSend('POST', '/auth/password-reset/confirm', { token, password: String(f.get('password')) });
      setDone(true);
    } catch (x) {
      setError(x instanceof Error ? x.message : 'Reset failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Choose a new password">
      {!token ? <FormError error="This page needs the link from the reset e-mail." /> : done ? (
        <p className="text-[14px] text-[color:var(--ink-2)]">Password updated. All other sessions were signed out. <Link href="/login" className="text-[color:var(--accent-text)] hover:underline">Sign in</Link></p>
      ) : (
        <form onSubmit={submit} className="space-y-4" noValidate>
          <PasswordField id="password" name="password" label="New password" autoComplete="new-password" required minLength={10} maxLength={128} hint="At least 10 characters." />
          <PasswordField id="confirm" name="confirm" label="Repeat new password" autoComplete="new-password" required maxLength={128} />
          <FormError error={error} />
          <Button type="submit" block disabled={busy}>{busy ? 'Saving…' : 'Save password'}</Button>
        </form>
      )}
    </Shell>
  );
}
