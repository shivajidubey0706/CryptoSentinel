import { render, screen, waitFor } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { dataVersionOf } from '@/components/dashboard/Dashboard';
import { MarketSection } from '@/components/dashboard/MarketSection';
import type { AssetSummary, ResearchStatus } from '@/lib/api';

// The canvas chart cannot draw in jsdom: show the newest point it was given instead.
vi.mock('@/components/charts/TimeSeriesChart', () => ({
  TimeSeriesChart: ({ series, ariaLabel }: { series: { data: { time: string; value: number | null }[] }[]; ariaLabel: string }) => {
    const last = series[0]?.data.at(-1);
    return <div data-testid={ariaLabel}>{last ? `${last.time} ${last.value}` : 'empty'}</div>;
  },
}));

const row = (date: string, close: number) => ({ date, open: close, high: close, low: close, close, volume_usd: 1, market_cap_usd: null, return_1d: 0, source: 'binance' });
const asset = { symbol: 'BTC', name: 'Bitcoin', has_data: true, last_date: '2026-12-23', last_close: 47067.71, change_1d: 0, source: 'binance' } as AssetSummary;

afterEach(() => vi.unstubAllGlobals());

describe('MarketSection', () => {
  it('loads the chart again when its newest close is older than the card', async () => {
    const answers = [
      [row('2026-12-20', 46442.97), row('2026-12-21', 45047.52)],                                      // fetched mid-update
      [row('2026-12-21', 45047.52), row('2026-12-22', 48033.77), row('2026-12-23', 47067.71)],
    ];
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ symbol: 'BTC', rows: answers.shift() ?? [], missing_days: 0, data_mode: 'live' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    render(
      <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
        <MarketSection symbol="BTC" range={{ start: '2025-12-23', end: null }} assets={[asset]} onSelect={() => {}} />
      </SWRConfig>,
    );
    await waitFor(() => expect(screen.getByTestId('BTC daily closing price').textContent).toBe('2026-12-23 47067.71'));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('does not reload in a loop when the server really has no newer close', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ symbol: 'BTC', rows: [row('2026-12-21', 45047.52)], missing_days: 0, data_mode: 'live' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    render(
      <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
        <MarketSection symbol="BTC" range={{ start: '2025-12-23', end: null }} assets={[asset]} onSelect={() => {}} />
      </SWRConfig>,
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    await new Promise(r => setTimeout(r, 100));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe('dataVersionOf', () => {
  const status = (btcDay: string, forecastDay: string) => ({
    assets: {
      BTC: { prices: { last_day: btcDay }, forecast: { data_day: forecastDay } },
      ETH: { prices: { last_day: '2026-12-23' }, forecast: { data_day: '2026-12-23' } },
    },
  }) as unknown as ResearchStatus;

  it('changes when a newer candle day or forecast is stored', () => {
    const before = dataVersionOf(status('2026-12-21', '2026-12-21'));
    expect(dataVersionOf(status('2026-12-21', '2026-12-21'))).toBe(before);
    expect(dataVersionOf(status('2026-12-23', '2026-12-21'))).not.toBe(before);
    expect(dataVersionOf(status('2026-12-21', '2026-12-23'))).not.toBe(before);
  });
});
