import { expect, test } from '@playwright/test';
import { API, PAGES, enter, settled, watch } from './helpers';

test('every page opens without errors or sideways scrolling', async ({ browser }) => {
  test.setTimeout(240_000);
  for (const viewport of [{ width: 1366, height: 900 }, { width: 768, height: 1024 }, { width: 375, height: 800 }]) {
    const page = await (await browser.newContext({ viewport })).newPage();
    await enter(page, '/help');
    const problems = watch(page);
    for (const path of PAGES) {
      await page.goto(path);
      await settled(page);
      await expect(page.locator('h1').first(), path).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${path} at ${viewport.width}px`).toBeLessThanOrEqual(1);
    }
    expect(problems).toEqual([]);
    await page.context().close();
  }
});

test('every internal link leads to a page', async ({ page, request }) => {
  test.setTimeout(120_000);
  await enter(page, '/help');
  const links = new Set<string>();
  for (const path of PAGES) {
    await page.goto(path);
    await settled(page);
    for (const href of await page.locator('a[href]').evaluateAll(a => a.map(x => x.getAttribute('href')!))) {
      expect(href, `empty link on ${path}`).not.toMatch(/^(#|javascript:)?$/);
      if (href.startsWith('/')) links.add(href.split('#')[0]);
    }
  }
  expect(links.size).toBeGreaterThan(20);
  for (const href of links) expect((await request.get(href)).status(), href).toBe(200);
  expect((await request.get('/no-such-page')).status()).toBe(404);
});

test('markets show real prices with their age, and a coin opens', async ({ page, request }) => {
  const { coins } = await (await request.get(`${API}/market/overview`)).json();
  expect(coins).toHaveLength(18);
  for (const c of coins) {
    expect(c.price.value).toBeGreaterThan(0);
    expect(c.price.provider).toMatch(/binance|coinbase|coingecko/);
    expect(['live', 'cached']).toContain(c.price.freshness);
    // a live price that is far from the last real daily close would be wrong
    expect(Math.abs(c.price.value / c.last_candle.close - 1)).toBeLessThan(0.5);
  }
  await enter(page, '/markets');
  await page.locator('main').getByRole('link', { name: /Ethereum/ }).first().click();
  await expect(page).toHaveURL(/\/coins\/ETH/);
  await expect(page.locator('main canvas').first()).toBeVisible();
  await expect(page.locator('main')).toContainText('80% range for the close of');
});

test('a prediction shows its range, dates, baseline and evaluation', async ({ page, request }) => {
  const { horizons } = await (await request.get(`${API}/predictions/ETH`)).json();
  await enter(page, '/predictions?coin=ETH');
  const boxes = page.getByRole('region', { name: /80% range for/ });
  await expect(boxes).toHaveCount(2);
  const main = page.locator('main');
  for (const t of ['Forecast made', 'Data used', 'Model trained', 'Track record', 'Price MAPE', 'cannot reliably tell you']) await expect(main).toContainText(t);
  for (const [i, h] of ['1', '7'].entries()) {
    const f = horizons[h].forecast;
    expect(f.status).toBe('current');
    const days = (Date.parse(f.target_date) - Date.parse(f.feature_date)) / 864e5;
    expect(days).toBe(Number(h));
    await expect(boxes.nth(i)).toContainText(`${(f.predicted_return * 100).toFixed(2)}%`);
    // the page may call it a baseline exactly when it is one
    await expect(main.getByText('Baseline estimate')).toHaveCount(f.baseline_selected ? 2 : 0);
  }
  await page.goto('/models');
  await expect(page.locator('main')).toContainText('80%');
});

test('research shows real headlines with publisher, time and link', async ({ page, request }) => {
  const { articles } = await (await request.get(`${API}/research/BTC/news?limit=12`)).json();
  expect(articles.length).toBeGreaterThan(0);
  expect(new Set(articles.map((a: { title: string }) => a.title)).size).toBe(articles.length);
  for (const a of articles) {
    expect(Date.parse(a.published_at)).toBeLessThan(Date.now() + 300_000);
    expect(a.url).toMatch(/^https?:\/\//);
    expect(a.domain).toBeTruthy();
    expect(['positive', 'neutral', 'negative']).toContain(a.label);
  }
  await enter(page, '/research');
  await expect(page.getByRole('link', { name: articles[0].title }).first()).toHaveAttribute('href', articles[0].url);
  await expect(page.locator('main')).toContainText('computed from the headline only');
});

test('old data is labelled stale, never live', async ({ page }) => {
  await enter(page, '/help');
  await page.route(`**${API}/market/**`, async route => {
    const res = await route.fetch().catch(() => null); // cancelled by the next navigation
    const text = await res?.text().catch(() => null);
    if (!res || !text) return route.abort().catch(() => {});
    const body = JSON.parse(text.replaceAll(/"freshness":"(live|cached)"/g, '"freshness":"stale"').replaceAll(/"age_seconds":\d+/g, '"age_seconds":90000'));
    await route.fulfill({ response: res, json: body }).catch(() => {});
  });
  await page.route(`**${API}/predictions/BTC`, async route => {
    const res = await route.fetch();
    const body = await res.json();
    for (const h of Object.values<{ forecast: object }>(body.horizons)) Object.assign(h.forecast, { status: 'stale', days_behind: 5 });
    await route.fulfill({ response: res, json: body });
  });
  await page.goto('/markets');
  await expect(page.locator('main .fresh-stale').first()).toBeVisible();
  await expect(page.locator('main .fresh-live, main .fresh-cached')).toHaveCount(0);
  await page.goto('/predictions?coin=BTC');
  await expect(page.locator('main')).toContainText('Stale forecast.');
});

test('a failing backend is explained on every data page', async ({ page }) => {
  await enter(page, '/help');
  await page.route(`**${API}/**`, r => r.fulfill({ status: 502, json: { detail: 'The data server is not responding. Try again in a minute.' } }));
  for (const path of ['/markets', '/coins/BTC', '/predictions', '/models', '/research', '/status']) {
    await page.goto(path);
    await expect(page.locator('main'), path).toContainText(/not responding/);
    await expect(page.locator('main'), path).not.toContainText(/NaN|undefined/);
  }
});

test('security headers are sent and the policy blocks foreign scripts', async ({ page, request }) => {
  const h = (await request.get('/')).headers();
  expect(h['content-security-policy']).toContain("default-src 'self'");
  expect(h['x-frame-options']).toBe('DENY');
  expect(h['x-content-type-options']).toBe('nosniff');
  await enter(page);
  const blocked = await page.evaluate(() => new Promise<boolean>(resolve => {
    document.addEventListener('securitypolicyviolation', () => resolve(true), { once: true });
    document.head.append(Object.assign(document.createElement('script'), { src: 'https://example.com/x.js' }));
    setTimeout(() => resolve(false), 3000);
  }));
  expect(blocked).toBe(true);
});
