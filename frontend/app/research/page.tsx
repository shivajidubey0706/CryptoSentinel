import { Dashboard } from '@/components/dashboard/Dashboard';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Sentiment research',
  description: 'Does aggregated daily news sentiment help predict 1-3 day BTC and ETH returns? Research dashboard with walk-forward results.',
  path: '/research',
});

export default function ResearchPage() {
  return <Dashboard />;
}
