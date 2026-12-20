import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SWRConfig } from 'swr';
import { describe, expect, it, vi } from 'vitest';
import { AskAI } from '@/components/assistant/AskAI';

vi.mock('next/navigation', () => ({ usePathname: () => '/predictions' }));

const status = (configured: boolean) => ({ configured, provider: configured ? 'anthropic' : null, model: configured ? 'test-model' : null, message: configured ? null : 'No AI provider key is set on the server.', limits: { max_question_chars: 2000 } });
const open = async (handler: (url: string) => Response) => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => handler(String(url))));
  render(<SWRConfig value={{ provider: () => new Map() }}><AskAI /></SWRConfig>);
  await userEvent.click(screen.getByRole('button', { name: /Ask AI/ }));
};

describe('AskAI', () => {
  it('says that it is not configured and cannot be used', async () => {
    await open(() => Response.json(status(false)));
    expect(await screen.findByText('Ask AI is not configured.')).toBeTruthy();
    expect((screen.getByLabelText('Your question') as HTMLTextAreaElement).disabled).toBe(true);
  });

  it('shows the answer with the headlines it was given, and no unsafe link', async () => {
    const events = [
      ['meta', { provider: 'anthropic', model: 'test-model', coins: [], sources: [], headlines: [
        { published_at: '2026-01-01T10:00:00Z', publisher: 'a.test', headline: 'A headline', url: 'https://a.test/1' },
        { published_at: '2026-01-01T10:00:00Z', publisher: 'b.test', headline: 'Bad link', url: 'javascript:alert(1)' }] }],
      ['delta', { text: 'An **answer** <img src=x>' }], ['done', {}]];
    await open(url => url.includes('/chat')
      ? new Response(events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join(''), { status: 200 })
      : Response.json(status(true)));
    await userEvent.click(await screen.findByRole('button', { name: 'What does the 80% range mean?' }));
    const link = await screen.findByRole('link', { name: 'A headline', hidden: true });
    expect(link.getAttribute('href')).toBe('https://a.test/1');
    expect(screen.queryByRole('link', { name: 'Bad link', hidden: true })).toBeNull();
    expect(document.querySelector('.ai-log img')).toBeNull(); // model output is text, never HTML
  });

  it('shows a provider failure instead of an answer', async () => {
    await open(url => url.includes('/chat') ? Response.json({ detail: 'The AI provider is unavailable right now.', code: 'ai_unavailable' }, { status: 502 }) : Response.json(status(true)));
    await userEvent.click(await screen.findByRole('button', { name: 'What does the 80% range mean?' }));
    expect((await screen.findByRole('alert')).textContent).toContain('unavailable right now');
  });
});
