import { expect, type Page } from '@playwright/test';

export const API = '/api/backend/api/v1';
export const PAGES = ['/', '/markets', '/coins/BTC', '/predictions', '/models', '/research', '/risk', '/status', '/watchlist', '/account', '/login', '/signup', '/forgot-password', '/help', '/methodology', '/privacy', '/terms'];

/** Collects everything a visitor's browser would report as broken. */
export function watch(page: Page) {
  const problems: string[] = [];
  page.on('pageerror', e => problems.push(`page error: ${e.message}`));
  page.on('console', m => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); });
  return problems;
}

/** First visit: close the welcome dialog. */
export async function enter(page: Page, path = '/') {
  await page.addInitScript(() => sessionStorage.setItem('cs.ai-hint', '1'));
  await page.goto(path);
  const guest = page.getByRole('button', { name: 'Continue as guest →' });
  if (await guest.waitFor({ timeout: 4000 }).then(() => true, () => false)) await guest.click(); // one click must be enough
  await expect(page.getByRole('dialog')).toHaveCount(0);
}

export async function settled(page: Page) {
  await page.waitForLoadState('networkidle').catch(() => {});
}
