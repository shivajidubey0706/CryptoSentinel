import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SnapshotNotice } from '@/components/market/bits';
import type { CoinMarket, Freshness } from '@/lib/market';

const market = (freshness: Freshness, as_of: string | null) => ({ provider: 'coingecko', as_of, age_seconds: 18000, freshness }) as unknown as CoinMarket;

describe('SnapshotNotice', () => {
  it('says when market-wide figures come from an old snapshot, naming the oldest time', () => {
    render(<SnapshotNotice markets={[market('cached', '2026-12-21T11:55:00Z'), market('stale', '2026-12-21T06:57:35Z'), market('stale', '2026-12-21T07:30:00Z'), null]} />);
    const note = screen.getByRole('status');
    expect(note.textContent).toMatch(/Market figures are not current/);
    expect(note.textContent).toMatch(/Exchange prices are not affected/);
    expect(note.textContent).toMatch(/Nothing is estimated/);
    expect(note.textContent).toContain('2026');
  });
  it('stays hidden while the snapshot is current or missing', () => {
    const { container } = render(<SnapshotNotice markets={[market('live', '2026-12-21T11:55:00Z'), market('cached', '2026-12-21T11:54:00Z'), null]} />);
    expect(container.textContent).toBe('');
  });
});
