import { Suspense } from 'react';
import { LoginForm } from '@/components/auth/AuthForms';
import { Loading } from '@/components/dashboard/Panel';

export const metadata = { title: 'Sign in', robots: { index: false } };

export default function Page() {
  return (
    <Suspense fallback={<Loading height={320} />}>
      <LoginForm />
    </Suspense>
  );
}
