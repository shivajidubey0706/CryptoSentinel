'use client';

// Floating "Ask AI" button and chat panel. Questions go to the backend
// (/api/v1/assistant/chat through the same-origin proxy), which adds verified
// CryptoSentinel data for the coins mentioned and streams the provider's
// answer back. The API key lives only on the server. If no provider is
// configured the panel says so; it never makes up an answer.

import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react';
import { usePresence } from '@/components/motion/usePresence';
import { BACKEND, useApi } from '@/lib/api';
import { fmtDateTime } from '@/lib/format';

type Source = { symbol: string; as_of: string | null; freshness: string | null; provider: string | null };
type Headline = { published_at: string; publisher: string | null; headline: string; url: string };
type Meta = { provider: string; model: string; coins: string[]; sources: Source[]; headlines?: Headline[] };
type Msg = {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  at: number;
  meta?: Meta;
  error?: { detail: string; code?: string };
  streaming?: boolean;
  stopped?: boolean;
};
type Status = { configured: boolean; provider: string | null; model: string | null; message: string | null; limits: { max_question_chars: number } };

const MAX_CHARS = 2000;
const HISTORY = 12;
const PROVIDER_LABEL: Record<string, string> = { anthropic: 'Anthropic', openai: 'OpenAI-compatible' };

let nextId = 1;

function suggestionsFor(path: string | null): string[] {
  const coin = path?.match(/^\/coins\/([A-Za-z0-9]+)/)?.[1]?.toUpperCase();
  if (coin) return [`Why did ${coin} move today?`, `Explain ${coin}'s 7-day forecast and its uncertainty`, `What do RSI and MACD show for ${coin} right now?`];
  if (path?.startsWith('/predictions')) return ['How should I read these forecasts?', 'Why compare against a no-change baseline?', 'What does the 80% range mean?'];
  if (path?.startsWith('/models')) return ['What does RMSE vs no-change mean?', 'What is a Diebold–Mariano test?', 'Why did a baseline win most of the time?'];
  return ['How do I use CryptoSentinel?', 'Why did BTC change today?', 'What is the difference between market cap and volume?', "What does 'Cached' mean next to a price?"];
}

function time(ts: number) {
  return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** Tiny, safe formatter for model output: paragraphs, bullet lists, **bold**
 * and `code`. Everything is rendered as React text, never as HTML. */
function Rich({ text }: { text: string }) {
  const inline = (s: string, key: string): ReactNode[] =>
    s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean).map((part, i) =>
      part.startsWith('**') && part.endsWith('**') ? <strong key={`${key}-${i}`}>{part.slice(2, -2)}</strong>
        : part.startsWith('`') && part.endsWith('`') ? <code key={`${key}-${i}`}>{part.slice(1, -1)}</code>
          : <span key={`${key}-${i}`}>{part}</span>);
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <>
      {blocks.map((block, b) => {
        const lines = block.split('\n');
        if (lines.every(l => /^\s*([-*•]|\d+[.)])\s+/.test(l))) {
          return <ul key={b}>{lines.map((l, i) => <li key={i}>{inline(l.replace(/^\s*([-*•]|\d+[.)])\s+/, ''), `${b}-${i}`)}</li>)}</ul>;
        }
        return <p key={b}>{lines.flatMap((l, i) => (i ? [<br key={`br${i}`} />, ...inline(l.replace(/^#+\s*/, ''), `${b}-${i}`)] : inline(l.replace(/^#+\s*/, ''), `${b}-${i}`)))}</p>;
      })}
    </>
  );
}

function SparkIcon({ size = 18 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden>
      <path d="M12 2.5l1.9 5.4 5.6 1.6-5.6 1.7L12 16.6l-1.9-5.4-5.6-1.7 5.6-1.6zM19 14l.9 2.4 2.4.9-2.4.9L19 20.6l-.9-2.4-2.4-.9 2.4-.9zM5.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" />
    </svg>
  );
}

export function AskAI() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const presence = usePresence(open, 200);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [announce, setAnnounce] = useState('');
  const abort = useRef<AbortController | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fabRef = useRef<HTMLButtonElement>(null);
  const stick = useRef(true);
  const status = useApi<Status>(open ? '/assistant/status' : null, { revalidateOnFocus: false });
  const configured = status.data?.configured;

  // other parts of the site (e.g. the hero) can open the panel
  useEffect(() => {
    const openPanel = () => setOpen(true);
    window.addEventListener('cs:open-ask-ai', openPanel);
    return () => window.removeEventListener('cs:open-ask-ai', openPanel);
  }, []);
  // a gentle ring around the button once per browser session, so it's discoverable
  const [attention, setAttention] = useState(false);
  useEffect(() => {
    let seen = true;
    try { seen = sessionStorage.getItem('cs.ai-hint') === '1'; sessionStorage.setItem('cs.ai-hint', '1'); } catch { /* storage blocked */ }
    if (seen) return;
    const on = window.setTimeout(() => setAttention(true), 3500);
    const off = window.setTimeout(() => setAttention(false), 9500);
    return () => { window.clearTimeout(on); window.clearTimeout(off); };
  }, []);

  // focus the input on open, return focus to the button on close
  useEffect(() => {
    if (open) {
      const t = window.setTimeout(() => inputRef.current?.focus(), 60);
      return () => window.clearTimeout(t);
    }
  }, [open]);
  const close = useCallback(() => {
    setOpen(false);
    window.setTimeout(() => fabRef.current?.focus(), 0);
  }, []);

  // keep the newest message in view unless the reader scrolled up
  useEffect(() => {
    const el = logRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [msgs]);

  const update = (id: number, fn: (m: Msg) => Msg) => setMsgs(list => list.map(m => (m.id === id ? fn(m) : m)));

  const ask = async (question: string, history: Msg[]) => {
    const q = question.trim();
    if (!q || busy) return;
    const user: Msg = { id: nextId++, role: 'user', content: q, at: Date.now() };
    const reply: Msg = { id: nextId++, role: 'assistant', content: '', at: Date.now(), streaming: true };
    const convo = [...history, user];
    setMsgs([...convo, reply]);
    setDraft('');
    setBusy(true);
    setAnnounce('Waiting for the answer…');
    stick.current = true;
    const ctrl = new AbortController();
    abort.current = ctrl;
    const payload = {
      page: pathname,
      messages: convo.filter(m => !m.error && m.content).slice(-HISTORY).map(m => ({ role: m.role, content: m.content.slice(0, 8000) })),
    };
    try {
      const res = await fetch(`${BACKEND}/assistant/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'CryptoSentinel' },
        body: JSON.stringify(payload),
        signal: ctrl.signal,
      });
      if (!res.ok || !res.body) {
        const data = await res.json().catch(() => ({}));
        const detail = typeof data?.detail === 'string' ? data.detail
          : res.status === 429 ? 'You are sending questions faster than this site allows. Wait a minute and try again.'
            : Array.isArray(data?.detail) ? 'That question could not be sent (it may be too long).'
              : `The assistant is unavailable (HTTP ${res.status}).`;
        update(reply.id, m => ({ ...m, streaming: false, error: { detail, code: data?.code } }));
        setAnnounce(detail);
        if (data?.code === 'ai_not_configured') status.mutate();
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let cut;
        while ((cut = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, cut);
          buf = buf.slice(cut + 2);
          const event = block.match(/^event: (.*)$/m)?.[1];
          const raw = block.match(/^data: (.*)$/m)?.[1];
          if (!event || !raw) continue;
          const data = JSON.parse(raw);
          if (event === 'meta') update(reply.id, m => ({ ...m, meta: data }));
          else if (event === 'delta') update(reply.id, m => ({ ...m, content: m.content + data.text }));
          else if (event === 'error') update(reply.id, m => ({ ...m, error: { detail: data.detail, code: data.code } }));
        }
      }
      update(reply.id, m => ({ ...m, streaming: false }));
      setAnnounce('Answer ready.');
    } catch (x) {
      if (ctrl.signal.aborted) {
        update(reply.id, m => ({ ...m, streaming: false, stopped: true }));
        setAnnounce('Stopped.');
      } else {
        const detail = 'Cannot reach the CryptoSentinel backend. Check that it is running.';
        update(reply.id, m => ({ ...m, streaming: false, error: { detail } }));
        setAnnounce(detail);
        console.warn('Ask AI request failed', x);
      }
    } finally {
      setBusy(false);
      abort.current = null;
    }
  };

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (draft.trim().length > MAX_CHARS) return;
    void ask(draft, msgs);
  };
  const retry = () => {
    const lastUser = [...msgs].reverse().find(m => m.role === 'user');
    if (!lastUser) return;
    const idx = msgs.indexOf(lastUser);
    void ask(lastUser.content, msgs.slice(0, idx));
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const reset = () => {
    abort.current?.abort();
    setMsgs([]);
    setDraft('');
    inputRef.current?.focus();
  };

  const tooLong = draft.length > MAX_CHARS;
  const canSend = !!configured && !busy && draft.trim().length > 0 && !tooLong;

  return (
    <div className="print:hidden">
      <button ref={fabRef} type="button" className={`ai-fab ${attention ? 'attention' : ''}`} aria-expanded={open} aria-controls="ask-ai-panel" onClick={() => setOpen(true)}>
        <SparkIcon /> Ask AI
      </button>

      {presence.mounted && (
        <section id="ask-ai-panel" role="dialog" aria-modal="false" aria-labelledby="ask-ai-title" className="ai-panel" data-state={presence.state}
          onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); close(); } }}>
          <header className="ai-head">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-[color:var(--accent)] text-[color:var(--on-accent)]"><SparkIcon /></span>
            <div className="min-w-0 flex-1">
              <h2 id="ask-ai-title" className="text-[14.5px] font-semibold leading-5">Ask CryptoSentinel AI</h2>
              <p className="truncate text-[11.5px] text-[color:var(--ink-3)]">
                {status.isLoading ? 'Checking the assistant…'
                  : configured ? `${PROVIDER_LABEL[status.data!.provider ?? ''] ?? status.data!.provider} · ${status.data!.model} · uses site data`
                    : status.error ? 'Backend unreachable' : 'Not configured on this server'}
              </p>
            </div>
            {msgs.length > 0 && (
              <button type="button" className="icon-btn" aria-label="Start a new chat" title="New chat" onClick={reset}>
                <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden><path d="M12 5v14M5 12h14" /></svg>
              </button>
            )}
            <button type="button" className="icon-btn" aria-label="Close assistant" onClick={close}>
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
            </button>
          </header>

          <div ref={logRef} className="ai-log" role="log" aria-label="Conversation"
            onScroll={e => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
            {status.data && !configured && (
              <div role="note" className="rounded-xl border border-[rgb(var(--warn-rgb)/0.45)] bg-[rgb(var(--warn-rgb)/0.07)] p-3.5 text-[13px] leading-6 text-[color:var(--ink-2)]">
                <strong className="text-[color:var(--warn)]">Ask AI is not configured.</strong>{' '}
                {status.data.message ?? 'No AI provider key is set on the server.'} Until then no answers can be generated; the assistant never makes one up.
              </div>
            )}
            {status.error && (
              <p role="alert" className="text-[13px] text-[color:var(--ink-3)]">Cannot check the assistant: {status.error.message}</p>
            )}
            {msgs.length === 0 && (
              <div className="space-y-3">
                <p className="text-[13.5px] leading-6 text-[color:var(--ink-2)]">
                  Ask about the site, market metrics, indicators, forecasts, recent headlines or how the models are evaluated. Answers use CryptoSentinel&apos;s stored data
                  for the coins you mention and say when something is missing or stale.
                </p>
                <div className="flex flex-wrap gap-2">
                  {suggestionsFor(pathname).map(s => (
                    <button key={s} type="button" className="ai-chip" disabled={!configured} onClick={() => void ask(s, msgs)}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map(m => (
              <div key={m.id} className={`ai-msg ${m.role === 'user' ? 'is-user' : 'is-bot'}`}>
                {m.role === 'assistant' && m.error && !m.content ? (
                  <div role="alert" className="ai-bubble border-[rgb(var(--down-rgb)/0.4)]!">
                    <p>{m.error.detail}</p>
                    {m.error.code !== 'ai_not_configured' && (
                      <button type="button" onClick={retry} disabled={busy} className="mt-2 text-[12.5px] font-semibold text-[color:var(--accent-text)] hover:underline">Try again</button>
                    )}
                  </div>
                ) : (
                  <div className="ai-bubble">
                    {m.role === 'user' ? m.content : m.content ? <Rich text={m.content} /> : <span className="typing" aria-label="Thinking"><span /><span /><span /></span>}
                    {m.error && m.content && <p className="mt-2 text-[12px] text-[color:var(--down)]">{m.error.detail}</p>}
                    {m.stopped && <p className="mt-1 text-[11.5px] text-[color:var(--ink-3)]">Stopped.</p>}
                  </div>
                )}
                {m.role === 'assistant' && !m.streaming && !!m.content && !!m.meta?.headlines?.length && (
                  <details className="mt-1.5 text-[12px] leading-5 text-[color:var(--ink-2)]">
                    <summary className="cursor-pointer font-semibold">{m.meta.headlines.length} stored headline{m.meta.headlines.length === 1 ? '' : 's'} given to the AI</summary>
                    <ul className="mt-1 space-y-1">
                      {m.meta.headlines.filter(h => /^https?:\/\//.test(h.url)).map(h => (
                        <li key={h.url}><a href={h.url} target="_blank" rel="noopener noreferrer nofollow" className="underline">{h.headline}</a> <span className="text-[color:var(--ink-3)]">({h.publisher}, {fmtDateTime(h.published_at)})</span></li>
                      ))}
                    </ul>
                  </details>
                )}
                <div className="ai-meta">
                  {time(m.at)}
                  {m.role === 'assistant' && m.meta && !m.streaming && (
                    <>
                      {' · '}{PROVIDER_LABEL[m.meta.provider] ?? m.meta.provider}
                      {m.meta.sources.length > 0 && <> · data: {m.meta.sources.map(s => `${s.symbol} ${s.as_of ? `as of ${fmtDateTime(s.as_of)}` : 'no price'}${s.freshness ? ` (${s.freshness})` : ''}`).join('; ')}</>}
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>

          <form onSubmit={submit} className="ai-input">
            <label htmlFor="ask-ai-input" className="sr-only">Your question</label>
            <textarea id="ask-ai-input" ref={inputRef} rows={1} value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={onKey}
              placeholder={configured === false ? 'Ask AI is not configured' : 'Ask about a coin, metric or forecast…'} disabled={configured === false}
              aria-invalid={tooLong || undefined} aria-describedby="ask-ai-foot" maxLength={MAX_CHARS + 500}
              style={{ height: Math.min(140, 42 + Math.max(0, draft.split('\n').length - 1) * 20) }} />
            {busy ? (
              <button type="button" className="ai-send" aria-label="Stop the answer" onClick={() => abort.current?.abort()}>
                <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
              </button>
            ) : (
              <button type="submit" className="ai-send" aria-label="Send question" disabled={!canSend}>
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M5 12h13M12 5l7 7-7 7" /></svg>
              </button>
            )}
          </form>
          <p id="ask-ai-foot" className="px-4 pb-3 text-[11px] leading-4 text-[color:var(--ink-4)]">
            {tooLong ? <span className="text-[color:var(--down)]">Questions are limited to {MAX_CHARS} characters ({draft.length} now).</span>
              : <>Educational only, not financial advice. AI can be wrong; check figures on the linked pages. Your account details are never sent.</>}
          </p>
          <p className="sr-only" aria-live="polite">{announce}</p>
        </section>
      )}
    </div>
  );
}
