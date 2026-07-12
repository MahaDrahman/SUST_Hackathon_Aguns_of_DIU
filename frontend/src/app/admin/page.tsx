'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useAuth } from '@/lib/auth-context';
import { AnomalyBadge } from '@/components/anomaly-badge';
import { effectiveAlertType } from '@/lib/effective-type';
import { anomalyMeta } from '@/lib/anomaly-types';
import { barChartLayout, linePath, PALETTE } from '@/lib/chart-utils';

interface Stakeholder {
  role: string;
  name?: string;
  id?: number;
}

interface Transaction {
  id: number;
  created_at: string;
  type?: string;
  amount?: number;
}

interface Alert {
  id: number;
  status: string;
  severity: string;
  type: string;
  ai_type?: string | null;
  recommended_action: string | null;
  agent_id?: number;
  agent_name?: string;
  created_at?: string;
  latest_outcome?: string | null;
}

interface ProviderBalance {
  provider_id: number;
  display_name: string;
  e_money_balance: number;
}

interface AgentLiquidity {
  agent_id: number;
  agent_name: string;
  area: string | null;
  shared_cash: number;
  balances: ProviderBalance[];
}

interface DashboardSummary {
  stakeholders: Stakeholder[];
  providers: unknown[];
  transactions: Transaction[];
  alerts: Alert[];
  liquidity: AgentLiquidity[];
}

export default function AdminDashboard() {
  const { authedApi } = useAuth();
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState('');
  const [scanMsg, setScanMsg] = useState('');

  useEffect(() => {
    Promise.all([
      authedApi('/stakeholders').catch(() => []),
      authedApi('/operations/providers').catch(() => []),
      // 1000 tx is enough for a 24h hourly sparkline; the dashboard
      // doesn't need every row.
      authedApi('/operations/transactions?limit=1000').catch(() => []),
      authedApi('/operations/alerts?limit=50').catch(() => []),
      authedApi<AgentLiquidity[]>('/operations/agents/liquidity'),
    ] as const).then(([stakeholders, providers, transactions, alerts, liquidity]) => {
      setSummary({
        stakeholders: stakeholders as Stakeholder[],
        providers: providers as unknown[],
        transactions: transactions as Transaction[],
        alerts: alerts as Alert[],
        liquidity,
      });
    }).catch(e => setError(e.message));
  }, [authedApi]);

  const detectors = useMemo(() => {
    if (!summary) return [];
    const counts: Record<string, number> = {};
    for (const a of summary.alerts) {
      const t = effectiveAlertType(a);
      counts[t] = (counts[t] ?? 0) + 1;
    }
    return Object.entries(counts)
      .map(([type, n]) => ({ type, n, meta: anomalyMeta(type) }))
      .sort((a, b) => b.n - a.n);
  }, [summary]);

  // 24h hourly volume from the tx list. Pure derivation — no chart lib.
  const hourlyVolume = useMemo(() => {
    if (!summary) return [];
    const txs = summary.transactions;
    if (txs.length === 0) return [];
    const HOURS = 24;
    const mostRecent = new Date(txs.reduce((m, t) => Math.max(m, new Date(t.created_at).getTime()), 0));
    mostRecent.setMinutes(0, 0, 0);
    const startMs = mostRecent.getTime() - (HOURS - 1) * 3600 * 1000;
    const buckets = new Array(HOURS).fill(0);
    for (const t of txs) {
      const ts = new Date(t.created_at).getTime();
      const idx = Math.floor((ts - startMs) / 3600 / 1000);
      if (idx >= 0 && idx < HOURS) buckets[idx] += 1;
    }
    return buckets;
  }, [summary]);

  const runScan = async () => {
    setScanMsg('Scanning…');
    try {
      const r = await authedApi<{ created: number }>('/operations/alerts/scan', { method: 'POST' });
      setScanMsg(`Scan complete — ${r.created} new alert${r.created === 1 ? '' : 's'}`);
      // Refresh alerts to pick up new entries.
      const fresh = await authedApi<Alert[]>('/operations/alerts?limit=50').catch(() => []);
      if (Array.isArray(fresh) && summary) {
        setSummary({ ...summary, alerts: fresh });
      }
    } catch (e: any) {
      setScanMsg(`Scan failed: ${e.message ?? 'unknown error'}`);
    }
  };

  if (error) {
    return <div className="text-red-600">Error: {error}</div>;
  }

  if (!summary) {
    return <div className="text-zinc-400">Loading dashboard...</div>;
  }

  const agents = summary.stakeholders.filter(s => s.role === 'agent').length;
  const alertsOpen = summary.alerts.filter(a => a.status === 'open').length;
  const totalTx = summary.transactions.length;
  const detectorMax = Math.max(1, ...detectors.map(d => d.n));

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold">Admin Dashboard</h1>
        <button onClick={runScan} className="text-sm px-3 py-1.5 rounded bg-blue-600 text-white hover:bg-blue-700">
          Run a scan
        </button>
      </div>
      {scanMsg && <div className="text-xs text-zinc-500 mb-3">{scanMsg}</div>}

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        <KPI label="Total Stakeholders" value={summary.stakeholders.length} />
        <KPI label="Agents" value={agents} />
        <KPI label="Open Alerts" value={alertsOpen} tone="amber" />
        <KPI label="Recent Tx" value={totalTx.toLocaleString()} />
      </div>

      {/* Charts row: detector stacked bar + tx sparkline */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">

        {/* Detector volume — stacked horizontal bar */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="flex items-baseline justify-between mb-3">
            <h2 className="font-semibold">Open alerts by detector</h2>
            <Link href="/admin/alerts" className="text-xs text-blue-600 hover:underline">All alerts →</Link>
          </div>
          {detectors.length === 0 ? (
            <p className="text-sm text-zinc-400">No alerts yet — run a scan to populate.</p>
          ) : (
            <div className="space-y-1.5">
              {detectors.map(d => {
                const meta = d.meta;
                const pct = (d.n / detectorMax) * 100;
                return (
                  <Link
                    key={d.type}
                    href={`/admin/alerts`}
                    className="flex items-center gap-2 text-xs hover:bg-zinc-50 rounded px-1 py-0.5"
                    title={meta.description}
                  >
                    <span className="w-32 truncate flex items-center gap-1 text-zinc-700">
                      <span aria-hidden>{meta.icon}</span>
                      {meta.shortLabel}
                    </span>
                    <div className="flex-1 h-3 bg-zinc-100 rounded overflow-hidden">
                      <div className={`h-full ${meta.color.split(' ')[0] ?? 'bg-zinc-300'}`} style={{ width: `${pct}%` }} />
                    </div>
                    <span className="w-8 text-right tabular-nums text-zinc-700">{d.n}</span>
                  </Link>
                );
              })}
            </div>
          )}
        </div>

        {/* 24h tx sparkline */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="flex items-baseline justify-between mb-3">
            <h2 className="font-semibold">Tx volume (last 24h)</h2>
            <Link href="/admin/transactions" className="text-xs text-blue-600 hover:underline">All tx →</Link>
          </div>
          {hourlyVolume.length === 0 ? (
            <p className="text-sm text-zinc-400">No transactions in the last 24h.</p>
          ) : (
            <Sparkline values={hourlyVolume} />
          )}
        </div>
      </div>

      <section className="bg-white border rounded-xl p-5 shadow-sm mb-6">
        <div className="mb-4">
          <h2 className="font-semibold">Agent Liquidity Portfolio</h2>
          <p className="text-sm text-zinc-500">Shared physical cash and provider balances remain separate for every agent.</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-2xl text-sm">
            <thead>
              <tr className="text-left text-zinc-500 border-b">
                <th className="pb-2">Agent</th>
                <th className="pb-2">Area</th>
                <th className="pb-2 text-right">Shared Cash</th>
                <th className="pb-2">Separate Provider Balances</th>
              </tr>
            </thead>
            <tbody>
              {summary.liquidity.map(agent => (
                <tr key={agent.agent_id} className="border-b last:border-0 align-top">
                  <td className="py-3 font-medium">
                    <Link href={`/admin/stakeholders/${agent.agent_id}`} className="text-blue-700 hover:underline">
                      {agent.agent_name}
                    </Link>
                  </td>
                  <td className="py-3 text-zinc-500">{agent.area || 'Unassigned'}</td>
                  <td className="py-3 text-right font-semibold text-emerald-700">৳{agent.shared_cash.toLocaleString()}</td>
                  <td className="py-3">
                    <div className="flex flex-wrap gap-2">
                      {agent.balances.map(balance => (
                        <span key={balance.provider_id} className="rounded-full bg-blue-50 px-3 py-1 text-blue-800">
                          {balance.display_name}: ৳{balance.e_money_balance.toLocaleString()}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Stakeholders by Role</h2>
          <table className="w-full text-sm">
            <thead><tr className="text-left text-zinc-500"><th>Role</th><th>Count</th></tr></thead>
            <tbody>
              {Object.entries(
                summary.stakeholders.reduce<Record<string, number>>((acc, s) => {
                  acc[s.role] = (acc[s.role] || 0) + 1;
                  return acc;
                }, {})
              ).map(([role, count]) => (
                <tr key={role} className="border-t">
                  <td className="py-1 capitalize">{role.replace('_', ' ')}</td>
                  <td>{count as number}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="flex items-baseline justify-between mb-3">
            <h2 className="font-semibold">Recent Alerts</h2>
            <Link href="/admin/alerts" className="text-xs text-blue-600 hover:underline">View all →</Link>
          </div>
          {summary.alerts.length === 0 && <p className="text-sm text-zinc-400">No alerts</p>}
          <div className="space-y-2 max-h-72 overflow-auto">
              {summary.alerts.slice(0, 8).map(a => (
              <div key={a.id} className={`text-sm p-2 rounded border-l-4 ${
                a.severity === 'critical' ? 'border-l-red-500 bg-red-50' :
                a.severity === 'high' ? 'border-l-orange-500 bg-orange-50' :
                'border-l-yellow-500 bg-yellow-50'
              }`}>
                <div className="flex items-center gap-2 flex-wrap">
                  <AnomalyBadge type={effectiveAlertType(a)} />
                  <span className="ml-auto text-xs text-zinc-400">[{a.status}]</span>
                </div>
                <p className="text-xs text-zinc-500 mt-1 truncate">{a.recommended_action ?? '—'}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function KPI({ label, value, tone }: { label: string; value: number | string; tone?: 'amber' }) {
  const toneClass = tone === 'amber' ? 'text-amber-600' : 'text-zinc-900';
  return (
    <div className="bg-white border rounded-xl p-5 shadow-sm">
      <div className="text-sm text-zinc-500">{label}</div>
      <div className={`text-2xl font-bold tabular-nums ${toneClass}`}>{value}</div>
    </div>
  );
}

function Sparkline({ values }: { values: number[] }) {
  const w = 360;
  const h = 80;
  const pad = 4;
  const max = Math.max(1, ...values);
  const xStep = (w - pad * 2) / Math.max(1, values.length - 1);
  const yScale = (v: number) => h - pad - (v / max) * (h - pad * 2);
  const points: Array<[number, number]> = values.map((v, i) => [pad + i * xStep, yScale(v)]);
  return (
    <div>
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-20">
        <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke={PALETTE.rule} />
        <path d={linePath(points)} fill="none" stroke={PALETTE.blue} strokeWidth={1.5} />
      </svg>
      <div className="flex justify-between text-[10px] text-zinc-400 tabular-nums mt-1">
        <span>{values[0] ?? 0} tx</span>
        <span>max {max}</span>
        <span>{values[values.length - 1] ?? 0} tx</span>
      </div>
    </div>
  );
}
