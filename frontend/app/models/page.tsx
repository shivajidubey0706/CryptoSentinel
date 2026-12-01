import { ModelsView } from '@/components/models/ModelsView';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Model performance',
  description: 'Out-of-sample walk-forward evaluation of every price model against no-change and historical-mean baselines.',
  path: '/models',
});

export default function ModelsPage() {
  return <ModelsView />;
}
