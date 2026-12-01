import { DataStatusView } from '@/components/market/DataStatusView';
import { StatusView } from '@/components/research/StatusView';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Data & model status',
  description: 'Provider health, data freshness, scheduled jobs, model versions, and the sentiment study pipeline.',
  path: '/status',
});

export default function StatusPage() {
  return (
    <div className="space-y-14">
      <DataStatusView />
      <StatusView />
    </div>
  );
}
