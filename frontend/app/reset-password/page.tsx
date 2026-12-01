import { Suspense } from 'react';
import { ResetPasswordForm } from '@/components/auth/AuthForms';
import { Loading } from '@/components/dashboard/Panel';

export const metadata = { title: 'Reset password', robots: { index: false } };

export default function Page() {
  return (
    <Suspense fallback={<Loading height={320} />}>
      <ResetPasswordForm />
    </Suspense>
  );
}
