import { Suspense } from 'react';
import { ForgotPasswordForm } from '@/components/auth/AuthForms';
import { Loading } from '@/components/dashboard/Panel';

export const metadata = { title: 'Forgot password', robots: { index: false } };

export default function Page() {
  return (
    <Suspense fallback={<Loading height={320} />}>
      <ForgotPasswordForm />
    </Suspense>
  );
}
