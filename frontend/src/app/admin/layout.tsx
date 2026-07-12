'use client';

import { useEffect, type ReactNode } from 'react';
import { useAuth } from '@/lib/auth-context';
import { useRouter, usePathname } from 'next/navigation';
import Link from 'next/link';

export default function AdminLayout({ children }: { children: ReactNode }) {
  const { user, initialized, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  const isLoginPage = pathname === '/admin/login';

  useEffect(() => {
    if (initialized && !user && !isLoginPage) {
      router.replace('/admin/login');
    }
  }, [initialized, user, isLoginPage, router]);

  if (isLoginPage) {
    return <>{children}</>;
  }

  if (!initialized || !user) {
    return <div className="p-6 text-center text-zinc-400">Redirecting to login...</div>;
  }

  const tabs = [
    { key: '/admin', label: 'Dashboard', href: '/admin' },
    { key: 'stakeholders', label: 'Stakeholders', href: '/admin/stakeholders' },
    { key: 'providers', label: 'Providers', href: '/admin/providers' },
    { key: 'transactions', label: 'Transactions', href: '/admin/transactions' },
    { key: 'alerts', label: 'Alerts', href: '/admin/alerts' },
    { key: 'calibration', label: 'Calibration', href: '/admin/calibration' },
    { key: 'data-quality', label: 'Data quality', href: '/admin/data-quality' },
    { key: 'metrics', label: 'Metrics', href: '/admin/metrics' },
    { key: 'scenarios', label: 'Scenarios', href: '/admin/scenarios' },
  ];

  return (
    <div className="flex h-full">
      <aside className="w-56 border-r bg-white p-4 flex flex-col gap-1 shrink-0">
        <div className="mb-4 px-2">
          <div className="font-semibold text-sm">{user.name}</div>
          <div className="text-xs text-zinc-400 capitalize">{user.role}</div>
        </div>
        {tabs.map(t => (
          <Link
            key={t.key}
            href={t.href}
            className={`px-3 py-2 rounded-lg text-sm ${
              pathname === t.href ? 'bg-blue-50 text-blue-700 font-medium' : 'hover:bg-zinc-50'
            }`}
          >
            {t.label}
          </Link>
        ))}
        <button
          onClick={logout}
          className="mt-auto px-3 py-2 rounded-lg text-sm text-red-600 hover:bg-red-50 text-left"
        >
          Logout
        </button>
      </aside>
      <div className="flex-1 overflow-auto p-6">{children}</div>
    </div>
  );
}
