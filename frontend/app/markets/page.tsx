import { MarketsView } from '@/components/market/MarketsView';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Markets',
  description: 'Prices, 24 h changes, market capitalisation, volume and trade counts for tracked cryptocurrencies, with source and freshness.',
  path: '/markets',
});

export default function MarketsPage() {
  return <MarketsView />;
}
