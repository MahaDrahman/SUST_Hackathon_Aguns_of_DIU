'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

interface Stakeholder {
  id: number;
  name: string;
  role: string;
  area: string | null;
}

interface RoleSpec {
  label: string;
  href: string;
  desc: string;
}

const ROLE_SPECS: Record<string, RoleSpec> = {
  agent: { label: 'Agent', href: '/simulate/agent', desc: 'Cash drawer + provider balances + alerts' },
  customer: { label: 'Customer', href: '/simulate/customer', desc: 'Send a transaction, see the liquidity response' },
  field_officer: { label: 'Field Officer', href: '/simulate/agent', desc: 'Read-only view of assigned agents' },
  area_manager: { label: 'Area Manager', href: '/admin', desc: 'Multi-agent overview (admin dashboard)' },
  central_ops: { label: 'Central Ops', href: '/admin', desc: 'Full system view (admin dashboard)' },
  risk_analyst: { label: 'Risk Analyst', href: '/simulate/agent', desc: 'Investigate individual agent anomalies' },
  admin: { label: 'Admin', href: '/admin', desc: 'Full system + configuration' },
  management: { label: 'Management', href: '/admin', desc: 'Aggregated KPIs (admin dashboard)' },
};

export default function SimulatePage() {
  const [stakeholders, setStakeholders] = useState<Stakeholder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    api.stakeholders.list()
      .then(d => setStakeholders(d as Stakeholder[]))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  // Build one card per unique role present in the stakeholders list.
  // Falls back to the hardcoded set when the API is unreachable.
  const presentRoles = Array.from(new Set(stakeholders.map(s => s.role)));
  const cards = presentRoles
    .filter(r => ROLE_SPECS[r])
    .map(r => ({ key: r, ...ROLE_SPECS[r], count: stakeholders.filter(s => s.role === r).length }));

  return (
    <div className="p-6 max-w-4xl mx-auto">
      <h1 className="text-2xl font-bold mb-2">Simulation Hub</h1>
      <p className="text-zinc-600 mb-2">Select a stakeholder role.</p>
      {error && <p className="text-xs text-amber-700 mb-4">Roles shown are the static fallback — the live API returned: {error}</p>}

      {loading ? (
        <p className="text-zinc-400">Loading roles…</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {cards.map(r => (
            <Link
              key={r.key}
              href={r.href}
              className="flex flex-col gap-1 p-5 rounded-xl border bg-white shadow-sm hover:shadow-md"
            >
              <div className="flex items-baseline justify-between">
                <span className="font-semibold">{r.label}</span>
                <span className="text-xs text-zinc-400 tabular-nums">{r.count}</span>
              </div>
              <span className="text-xs text-zinc-400 font-mono">{r.key}</span>
              <span className="text-sm text-zinc-600 mt-1">{r.desc}</span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}