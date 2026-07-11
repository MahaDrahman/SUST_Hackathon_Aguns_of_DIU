'use client';

import { useEffect, useState } from 'react';
import { useAuth } from '@/lib/auth-context';
import { AnomalyBadge } from '@/components/anomaly-badge';

interface Stakeholder {
  role: string;
}

interface Transaction {
  id: number;
}

interface Alert {
  id: number;
  status: string;
  severity: string;
  type: string;
  recommended_action: string | null;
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

  useEffect(() => {
    Promise.all([
      authedApi('/stakeholders').catch(() => []),
      authedApi('/operations/providers').catch(() => []),
      authedApi('/operations/transactions?limit=5').catch(() => []),
      authedApi('/operations/alerts').catch(() => []),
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

  if (error) {
    return <div className="text-red-600">Error: {error}</div>;
  }

  if (!summary) {
    return <div className="text-zinc-400">Loading dashboard...</div>;
  }

  const agents = summary.stakeholders.filter(s => s.role === 'agent').length;
  const alertsOpen = summary.alerts.filter(a => a.status === 'open').length;
  const totalTx = summary.transactions.length;

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Admin Dashboard</h1>

      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4 mb-8">
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Total Stakeholders</div>
          <div className="text-2xl font-bold">{summary.stakeholders.length}</div>
        </div>
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Agents</div>
          <div className="text-2xl font-bold">{agents}</div>
        </div>
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Open Alerts</div>
          <div className="text-2xl font-bold text-orange-600">{alertsOpen}</div>
        </div>
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Recent Transactions</div>
          <div className="text-2xl font-bold">{totalTx}</div>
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
                  <td className="py-3 font-medium">{agent.agent_name}</td>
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
          <h2 className="font-semibold mb-3">Recent Alerts</h2>
          {summary.alerts.length === 0 && <p className="text-sm text-zinc-400">No alerts</p>}
          <div className="space-y-2 max-h-64 overflow-auto">
              {summary.alerts.slice(0, 5).map(a => (
              <div key={a.id} className={`text-sm p-2 rounded border-l-4 ${
                a.severity === 'critical' ? 'border-l-red-500 bg-red-50' :
                a.severity === 'high' ? 'border-l-orange-500 bg-orange-50' :
                'border-l-yellow-500 bg-yellow-50'
              }`}>
                <div className="flex items-center gap-2 flex-wrap">
                  <AnomalyBadge type={a.type} />
                  <span className="ml-auto text-xs text-zinc-400">[{a.status}]</span>
                </div>
                <p className="text-xs text-zinc-500 mt-1">{a.recommended_action}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
