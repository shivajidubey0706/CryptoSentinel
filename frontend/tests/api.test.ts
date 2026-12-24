import { describe, expect, it, vi } from 'vitest';
import { apiFetch, apiSend } from '@/lib/api';

const answer = (status: number, body: unknown) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })));

describe('apiFetch', () => {
  it('passes on the reason given by the server', async () => {
    answer(503, { detail: 'Accounts are temporarily unavailable.' });
    await expect(apiFetch('/x')).rejects.toMatchObject({ status: 503, message: 'Accounts are temporarily unavailable.' });
  });
  it('explains field errors, rate limits and lost connections', async () => {
    answer(422, { detail: [{ msg: 'Too short' }] });
    await expect(apiFetch('/x')).rejects.toThrow('Too short');
    answer(429, { error: 'limit' });
    await expect(apiFetch('/x')).rejects.toThrow(/Too many requests/);
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('failed'); }));
    await expect(apiFetch('/x')).rejects.toMatchObject({ status: 0 });
  });
  it('sends the app header and the CSRF token with changes', async () => {
    const f = vi.fn(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', f);
    await apiSend('PUT', '/me/watchlist/BTC', undefined, 'token');
    expect((f.mock.calls[0] as unknown as [string, RequestInit])[1]).toMatchObject({ method: 'PUT', headers: { 'X-Requested-With': 'CryptoSentinel', 'X-CSRF-Token': 'token' } });
  });
});
