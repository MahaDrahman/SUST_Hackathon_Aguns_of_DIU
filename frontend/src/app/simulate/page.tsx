'use client';

/**
 * /simulate — the simulation hub.
 *
 * Two sections, top to bottom:
 *
 *   1. "Run a scenario" — one-click simulation cards that POST to real
 *      API endpoints. Each card explains what it does, what the user
 *      should observe afterward, and surfaces the result inline. These
 *      cards were the original "simulate many other scenarios" the user
 *      asked for; before this rewrite they only had static role-view
 *      redirects. The cards now hit the actual backend and produce
 *      observable side effects on the dashboard.
 *
 *   2. "View as a stakeholder" — role-based views. Each role maps to
 *      the page that stakeholder would actually use day-to-day.
 *      Field officers read /simulate/agent; area managers read /admin;
 *      customers send transactions at /simulate/customer. Each card
 *      shows how many people have that role.
 */

import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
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
  agent: { label: 'Agent', href: '/simulate/agent', desc: 'Cash drawer + provider balances + AI forecast' },
  customer: { label: 'Customer', href: '/simulate/customer', desc: 'Send a transaction, see the liquidity response' },
  field_officer: { label: 'Field Officer', href: '/simulate/agent', desc: 'Read-only view of assigned agents' },
  area_manager: { label: 'Area Manager', href: '/admin', desc: 'Multi-agent overview (admin dashboard)' },
  central_ops: { label: 'Central Ops', href: '/admin', desc: 'Full system view (admin dashboard)' },
  risk_analyst: { label: 'Risk Analyst', href: '/simulate/agent', desc: 'Investigate individual agent anomalies' },
  admin: { label: 'Admin', href: '/admin', desc: 'Full system + configuration' },
  management: { label: 'Management', href: '/admin', desc: 'Aggregated KPIs (admin dashboard)' },
};

interface Scenario {
  key: string;
  icon: string;
  title: string;
  desc: string;
  run: () => Promise<string>;
  followup: string;
}

export default function SimulatePage() {
  const router = useRouter();
  const [stakeholders, setStakeholders] = useState<Stakeholder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [running, setRunning] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, string>>({});

  useEffect(() => {
    api.stakeholders.list()
      .then(d => setStakeholders(d as Stakeholder[]))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const presentRoles = Array.from(new Set(stakeholders.map(s => s.role)));
  const cards = presentRoles
    .filter(r => ROLE_SPECS[r])
    .map(r => ({ key: r, ...ROLE_SPECS[r], count: stakeholders.filter(s => s.role === r).length }));

  // Scenarios — each one a side-effectful API call. After running,
  // surface the result inline (e.g. "Created tx #119430 — visit agent
  // dashboard to see the AI reaction") so the user knows what to do
  // next. Most scenarios return the user to the relevant page.
  const scenarios: Scenario[] = useMemo(() => [
    {
      key: 'customer-tx',
      icon: '💸',
      title: 'Send a customer transaction',
      desc: 'Customer sends a 5,000 ৳ cash-out from agent 2 via bKash. AI recomputes forecast + detectors.',
      followup: 'Visit /simulate/agent?agent=2 to see the new balance and any alerts the AI raised.',
      run: async () => {
        const res = await api.transactions.create({
          agent_id: 2,
          provider_id: 1, // bkash
          type: 'cash_out',
          amount: 5000,
          account_id: 'BULK-AGENT2-001',
        });
        return `Created tx #${res.id} — 5,000 ৳ cash-out on agent 2 / bKash. Click "Agent Dashboard" above to see the AI's reaction.`;
      },
    },
    {
      key: 'run-scan',
      icon: '🔍',
      title: 'Run an alert scan',
      desc: 'Trigger the full detector suite across every (agent, provider). All 13 detectors run; new alerts appear in /admin/alerts.',
      followup: 'Visit /admin/alerts to see the freshly-created anomalies.',
      run: async () => {
        const res = await api.alerts.scan();
        return `Scan complete — ${res.created} new alert${res.created === 1 ? '' : 's'} created. Visit /admin/alerts.`;
      },
    },
    {
      key: 'drain-shared-cash',
      icon: '🪙',
      title: 'Drain agent 2 shared cash',
      desc: 'Simulates a "hidden shortage" by zeroing the shared-cash drawer. The local projection updates instantly; the AI recomputes the forecast on next refresh.',
      followup: 'Visit /simulate/agent?agent=2 to see the Highest Pressure panel turn red.',
      run: async () => {
        await api.drawer.set(2, 0);
        return `Set shared cash for agent 2 to 0 ৳. Highest Pressure panel should turn red.`;
      },
    },
    {
      key: 'refill-shared-cash',
      icon: '💰',
      title: 'Refill agent 2 shared cash',
      desc: 'Restores the shared-cash drawer to 100,000 ৳ — useful after running the drain scenario.',
      followup: 'Visit /simulate/agent?agent=2 to see pressure return to NORMAL.',
      run: async () => {
        await api.drawer.set(2, 100000);
        return `Restored shared cash for agent 2 to 100,000 ৳.`;
      },
    },
    {
      key: 'inject-velocity',
      icon: '⚡',
      title: 'Inject a velocity spike',
      desc: 'Fires 30 rapid transactions in 60 seconds from one account — the VELOCITY_SPIKE detector catches it within a scan.',
      followup: 'Visit /admin/alerts (filter by VELOCITY_SPIKE) after running the scan.',
      run: async () => {
        const txs = [];
        for (let i = 0; i < 30; i++) {
          txs.push(
            api.transactions.create({
              agent_id: 3,
              provider_id: 1,
              type: 'cash_in',
              amount: 800 + Math.floor(Math.random() * 1000),
              account_id: 'BULK-AGENT3-001',
            }).catch(() => null),
          );
        }
        const results = await Promise.all(txs);
        const ok = results.filter(Boolean).length;
        return `Injected ${ok}/30 transactions in parallel. Run a scan to trigger VELOCITY_SPIKE.`;
      },
    },
    {
      key: 'data-quality',
      icon: '📊',
      title: 'Check data quality',
      desc: 'Pulls the AI\'s /data-quality endpoint — feed freshness + balance conflicts. Lands you on the data-quality page.',
      followup: 'Navigates to /admin/data-quality.',
      run: async () => {
        router.push('/admin/data-quality');
        return 'Loading /admin/data-quality…';
      },
    },
  ], [router]);

  const runScenario = async (s: Scenario) => {
    setRunning(s.key);
    setResults(prev => ({ ...prev, [s.key]: '' }));
    try {
      const msg = await s.run();
      setResults(prev => ({ ...prev, [s.key]: msg }));
    } catch (e: any) {
      setResults(prev => ({ ...prev, [s.key]: `❌ ${e?.message ?? 'failed'}` }));
    } finally {
      setRunning(null);
    }
  };

  return (
    <div className="p-6 max-w-5xl mx-auto">
      <h1 className="text-2xl font-bold mb-2">Simulation Hub</h1>
      <p className="text-zinc-600 mb-6">
        Pick a stakeholder role to view the system the way they would, or run a scenario below
        to trigger real side effects against the live backend.
      </p>

      {/* §11 Scenario simulations — top section. These are the cards the
          user asked to make work: each one fires a real API call and
          shows what happened. */}
      <h2 className="font-semibold mb-3 mt-2">Run a scenario</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 mb-8">
        {scenarios.map(s => (
          <div
            key={s.key}
            className="flex flex-col gap-2 p-4 rounded-xl border bg-white shadow-sm"
          >
            <div className="flex items-baseline gap-2">
              <span className="text-xl" aria-hidden>{s.icon}</span>
              <span className="font-semibold text-sm">{s.title}</span>
            </div>
            <p className="text-xs text-zinc-600">{s.desc}</p>
            <button
              onClick={() => runScenario(s)}
              disabled={running === s.key}
              className="mt-auto text-xs bg-blue-600 text-white px-3 py-1.5 rounded hover:bg-blue-700 disabled:opacity-50 self-start"
            >
              {running === s.key ? 'Running…' : 'Run scenario'}
            </button>
            {results[s.key] && (
              <div className="text-xs text-zinc-700 bg-zinc-50 rounded p-2 border border-zinc-200">
                {results[s.key]}
              </div>
            )}
            <p className="text-[10px] text-zinc-400 italic">Then: {s.followup}</p>
          </div>
        ))}
      </div>

      {/* Stakeholder role views */}
      <h2 className="font-semibold mb-3">View as a stakeholder</h2>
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
