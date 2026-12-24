import { expect, test } from '@playwright/test';
import { API, enter, watch } from './helpers';

const password = 'Violet-harbour-72-lamp';
const signUp = async (page: import('@playwright/test').Page, email: string) => {
  await enter(page, '/signup');
  await page.locator('main input[type=email]').fill(email);
  for (const field of await page.locator('main input[type=password]').all()) await field.fill(password);
  await page.locator('main').getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('button', { name: 'Account menu' })).toBeVisible();
};

test('account: sign up, watchlist, preferences, sign out, sign in, delete', async ({ page, context }) => {
  test.setTimeout(120_000);
  const problems = watch(page);
  const email = `e2e-${Date.now()}@example.com`;
  await signUp(page, email);
  const cookie = (await context.cookies()).find(c => c.name === 'cs_session')!;
  expect(cookie).toMatchObject({ httpOnly: true, sameSite: 'Lax' });

  for (const coin of ['BTC', 'SOL']) {
    await page.goto(`/coins/${coin}`);
    const saved = page.waitForResponse(r => r.url().includes(`/me/watchlist/${coin}`) && r.ok());
    await page.getByRole('button', { name: new RegExp(`Add ${coin} to watchlist`, 'i') }).first().click();
    await saved;
  }
  await page.goto('/watchlist');
  await page.reload();
  await expect(page.locator('main')).toContainText('Bitcoin');
  await expect(page.locator('main')).toContainText('Solana');
  const removed = page.waitForResponse(r => r.request().method() === 'DELETE' && r.ok());
  await page.getByRole('button', { name: /Remove SOL from watchlist/i }).first().click();
  await removed;
  await page.reload();
  await expect(page.locator('main')).toContainText('Bitcoin');
  await expect(page.locator('main')).not.toContainText('Solana');

  await page.goto('/account');
  await expect(page.locator('main')).toContainText(email);
  await page.locator('main').getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('button', { name: 'Account menu' })).toHaveCount(0);
  // the old cookie must be useless, not only forgotten by the browser
  await context.addCookies([cookie]);
  expect((await page.request.get(`${API}/me/watchlist`)).status()).toBe(401);
  await context.clearCookies({ name: 'cs_session' }); // only ours: a Vercel preview's access cookie must stay

  await page.goto('/login');
  await page.locator('main input[type=email]').fill(email);
  await page.locator('main input[type=password]').fill('wrong password 1');
  await page.locator('main').getByRole('button', { name: 'Sign in' }).click();
  await expect(page.locator('main')).toContainText('Invalid e-mail or password');
  await page.locator('main input[type=password]').fill(password);
  await page.locator('main').getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('button', { name: 'Account menu' })).toBeVisible();
  await page.goto('/watchlist');
  await expect(page.locator('main')).toContainText('Bitcoin');

  await page.goto('/account');
  await page.locator('main input[type=password]').last().fill(password);
  page.on('dialog', d => d.accept());
  await page.getByRole('button', { name: 'Delete my account' }).click();
  await expect(page.getByRole('button', { name: 'Account menu' })).toHaveCount(0);
  const again = await page.request.post(`${API}/auth/login`, { data: { email, password }, headers: { 'X-Requested-With': 'CryptoSentinel' } });
  expect(again.status()).toBe(401);
  expect(problems.filter(p => !/401/.test(p))).toEqual([]); // the browser itself logs refused sign-ins
});

test('one user cannot read or change another user’s watchlist', async ({ browser, baseURL }) => {
  const make = async (name: string) => {
    const ctx = await browser.newContext({ baseURL });
    const r = await ctx.request.post(`${API}/auth/register`, { data: { email: `e2e-${name}-${Date.now()}@example.com`, password }, headers: { 'X-Requested-With': 'CryptoSentinel' } });
    expect(r.status()).toBe(201);
    return { ctx, csrf: (await r.json()).csrf_token as string };
  };
  const [a, b] = [await make('a'), await make('b')];
  const list = async (u: typeof a) => (await (await u.ctx.request.get(`${API}/me/watchlist`)).json()).items.map((i: { symbol: string }) => i.symbol);
  const add = (u: typeof a, csrf?: string) => u.ctx.request.put(`${API}/me/watchlist/ETH`, { headers: csrf ? { 'X-CSRF-Token': csrf } : {} });
  expect((await add(a, a.csrf)).status()).toBe(200);
  expect((await add(b)).status()).toBe(403);
  expect((await add(b, a.csrf)).status()).toBe(403); // another user's token does not help
  expect(await list(a)).toEqual(['ETH']);
  expect(await list(b)).toEqual([]);
  for (const u of [a, b]) {
    expect((await u.ctx.request.post(`${API}/me/delete`, { data: { password }, headers: { 'X-CSRF-Token': u.csrf } })).status()).toBe(200);
    await u.ctx.close();
  }
});

test('protected endpoints refuse visitors', async ({ request, page }) => {
  for (const path of ['/me/watchlist', '/me/preferences']) expect((await request.get(API + path)).status()).toBe(401);
  for (const job of ['market-refresh', 'train-price-models', 'refresh', 'train']) {
    expect([401, 403, 503], job).toContain((await request.post(`${API}/jobs/${job}`)).status());
    expect([403, 503], job).toContain((await request.post(`${API}/jobs/${job}`, { headers: { 'X-Job-Token': 'x'.repeat(40) } })).status());
  }
  await enter(page, '/watchlist');
  await expect(page.locator('main')).toContainText(/sign in/i);
});

test('Ask AI answers, or says that it is not configured', async ({ page, request }) => {
  const status = await (await request.get(`${API}/assistant/status`)).json();
  await enter(page, '/coins/BTC');
  await page.getByRole('button', { name: /Ask AI/ }).click();
  if (!status.configured) {
    await expect(page.getByRole('dialog')).toContainText('Ask AI is not configured.');
    await expect(page.getByLabel('Your question')).toBeDisabled();
    const r = await request.post(`${API}/assistant/chat`, { data: { messages: [{ role: 'user', content: 'What is the BTC price?' }] }, headers: { 'X-Requested-With': 'CryptoSentinel' } });
    expect(r.status()).toBe(503);
    test.info().annotations.push({ type: 'BLOCKED', description: 'no AI key: a real answer was not tested' });
    return;
  }
  await page.getByLabel('Your question').fill('In one sentence: what is the BTC price and how old is it?');
  await page.getByRole('button', { name: 'Send question' }).click();
  await expect(page.locator('.ai-msg.is-bot .ai-meta')).toContainText('BTC as of', { timeout: 60_000 });
});
