import { Dashboard } from '@/components/dashboard/Dashboard';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Sentiment research',
  description: 'Does daily crypto news sentiment help predict 1-3 day BTC, ETH and SOL returns? Current headlines, prices and walk-forward results.',
  path: '/research',
});

export default function ResearchPage() {
  return <Dashboard />;
}
