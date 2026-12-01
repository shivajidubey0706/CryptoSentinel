import { Suspense } from 'react';
import { Loading } from '@/components/dashboard/Panel';
import { PredictionsView } from '@/components/predictions/PredictionsView';
import { pageMetadata } from '@/lib/site';

export const metadata = pageMetadata({
  title: 'Predictions',
  description: '1-day and 7-day return forecasts with intervals, compared with naive baselines on an untouched test year.',
  path: '/predictions',
});

export default function PredictionsPage() {
  return (
    <Suspense fallback={<Loading height={400} />}>
      <PredictionsView />
    </Suspense>
  );
}
