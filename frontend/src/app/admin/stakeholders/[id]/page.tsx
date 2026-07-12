'use client';

/**
 * /admin/stakeholders/[id] — agent/staff profile page.
 *
 * Deep-linked from the alerts page (agent name column) and the
 * stakeholder list. Shows:
 *   - Header: name, role, area, phone
 *   - Liquidity: shared cash + per-provider balances
 *   - Open alerts (chips)
 *   - Recent transactions
 *   - Audit timeline (every alert_history action across this stakeholder's alerts)
 *
 * All data is fetched from existing endpoints — no new backend route is
 * needed. The page is intentionally dense: this is the analyst's home
 * base for "tell me everything about this agent".
 */

import { useEffect, useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { useAuth } from '@/lib/auth-context';
import { api } from '@/lib/api';
import { AnomalyBadge, AnomalyDetailPanel } from '@/components/anomaly-badge';
import { effectiveAlertType } from '@/lib/effective-type';

interface Stakeholder {
  id: number;
  name: string;
  phone: string;
  role: string;
  area: string | null;
  created_at: string;
}

interface Liquidity {
  agent_id: number;
  shared_cash: number;
  balances: Array<{
    provider_id: number;
    provider_name: string;
    display_name: string;
    e_money_balance: number;
  }>;
}

export default function StakeholderProfilePage() {
  const params = useParams();
  const router = useRouter();
  const id = Number(params?.id);
  const { authedApi } = useAuth();
  const [stakeholder, setStakeholder] = useState<Stakeholder | null>(null);
  const [liquidity, setLiquidity] = useState<Liquidity | null>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [transactions, setTransactions] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedAlertId, setSelectedAlertId] = useState<number | null>(null);

  useEffect(() => {
    if (!id || Number.isNaN(id)) return;
    setLoading(true);
    Promise.all([
      authedApi<Stakeholder>(`/stakeholders/${id}`),
      authedApi<Liquidity>(`/operations/agents/${id}/liquidity`).catch(() => null),
      authedApi<any[]>(`/operations/alerts?agent_id=${id}&limit=50`).catch(() => []),
      authedApi<any[]>(`/operations/transactions?agent_id=${id}&limit=20`).catch(() => []),
    ] as const).then(([s, l, a, t]) => {
      setStakeholder(s);
      setLiquidity(l);
      setAlerts(a);
      setTransactions(t);
    }).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [id, authedApi]);

  const selectedAlert = useMemo(
    () => alerts.find(a => a.id === selectedAlertId) ?? null,
    [alerts, selectedAlertId],
  );

  const openAlerts = alerts.filter(a => a.status !== 'resolved');
  const totalTx = transactions.length;
  const totalCash = liquidity?.shared_cash ?? 0;
  const totalEmoney = liquidity?.balances.reduce((s, b) => s + b.e_money_balance, 0) ?? 0;

  if (loading) {
    return <div className="text-zinc-400 text-sm">Loading stakeholder…</div>;
  }
  if (error) {
    return (
      <div className="bg-red-50 border-l-4 border-red-500 text-red-800 p-3 rounded text-sm">
        {error}
      </div>
    );
  }
  if (!stakeholder) {
    return (
      <div className="text-zinc-500 text-sm">
        Stakeholder not found.{' '}
        <button
          onClick={() => router.back()}
          className="text-blue-700 hover:underline"
        >
          Go back
        </button>
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-center gap-2 text-xs text-zinc-500 mb-2">
        <Link href="/admin/stakeholders" className="hover:text-blue-600">Stakeholders</Link>
        <span>›</span>
        <span>{stakeholder.name}</span>
      </div>

      <h1 className="text-2xl font-bold mb-1">{stakeholder.name}</h1>
      <div className="flex items-center gap-2 mb-6 flex-wrap">
        <span className="text-xs px-2 py-0.5 rounded-full bg-zinc-100 text-zinc-800 font-medium uppercase">
          {stakeholder.role.replace('_', ' ')}
        </span>
        <span className="text-sm text-zinc-500">
          {stakeholder.area || 'No area assigned'} · {stakeholder.phone}
        </span>
        <span className="text-xs text-zinc-400">
          · since {stakeholder.created_at?.slice(0, 10)}
        </span>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4 mb-6">
        <div className="bg-white border rounded-xl p-4 shadow-sm">
          <div className="text-sm text-zinc-500">Shared Cash</div>
          <div className="text-xl font-bold text-emerald-700">
            ৳{totalCash.toLocaleString()}
          </div>
        </div>
        <div className="bg-white border rounded-xl p-4 shadow-sm">
          <div className="text-sm text-zinc-500">E-Money Total</div>
          <div className="text-xl font-bold text-blue-700">
            ৳{totalEmoney.toLocaleString()}
          </div>
        </div>
        <div className="bg-white border rounded-xl p-4 shadow-sm">
          <div className="text-sm text-zinc-500">Open Alerts</div>
          <div className="text-xl font-bold text-orange-600">{openAlerts.length}</div>
        </div>
        <div className="bg-white border rounded-xl p-4 shadow-sm">
          <div className="text-sm text-zinc-500">Recent Tx</div>
          <div className="text-xl font-bold">{totalTx}</div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
        {/* Per-provider balances */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Provider balances (separate)</h2>
          {liquidity?.balances.length ? (
            <div className="space-y-2">
              {liquidity.balances.map(b => (
                <div key={b.provider_id} className="flex items-center gap-3 py-1.5 border-b last:border-0">
                  <span className="w-24 text-sm font-medium">{b.display_name}</span>
                  <span className="flex-1 font-mono text-sm">৳{b.e_money_balance.toLocaleString()}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-zinc-400">No balances recorded</p>
          )}
        </div>

        {/* Open alerts */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Open alerts</h2>
          {openAlerts.length === 0 ? (
            <p className="text-sm text-zinc-400">No open alerts — this stakeholder is in good standing</p>
          ) : (
            <div className="space-y-1.5 max-h-64 overflow-auto">
              {openAlerts.map(a => (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => setSelectedAlertId(a.id)}
                  className={`w-full text-left flex items-center gap-2 text-sm p-2 rounded hover:bg-zinc-50 ${
                    selectedAlertId === a.id ? 'bg-blue-50' : ''
                  }`}
                >
                  <AnomalyBadge type={effectiveAlertType(a)} />
                  <span className="text-xs text-zinc-400 ml-auto">
                    {a.created_at?.slice(0, 16)}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {selectedAlert && (
        <div className="mb-6">
          <AnomalyDetailPanel
            type={effectiveAlertType(selectedAlert)}
            severity={selectedAlert.severity}
            evidenceExtra={(() => {
              try {
                return selectedAlert.evidence_json ? JSON.parse(selectedAlert.evidence_json) : null;
              } catch {
                return null;
              }
            })()}
            recommendedAction={selectedAlert.recommended_action}
          />
        </div>
      )}

      <div className="bg-white border rounded-xl p-5 shadow-sm">
        <h2 className="font-semibold mb-3">Recent transactions</h2>
        {transactions.length === 0 ? (
          <p className="text-sm text-zinc-400">No recent transactions</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 text-zinc-500 text-left">
                <tr>
                  <th className="py-2 px-3 font-medium">Time</th>
                  <th className="py-2 px-3 font-medium">Provider</th>
                  <th className="py-2 px-3 font-medium">Type</th>
                  <th className="py-2 px-3 font-medium">Amount</th>
                  <th className="py-2 px-3 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((t: any) => (
                  <tr key={t.id} className="border-t">
                    <td className="py-2 px-3 text-xs font-mono text-zinc-600">
                      {t.created_at?.slice(0, 19)}
                    </td>
                    <td className="py-2 px-3">{t.display_name}</td>
                    <td className={`py-2 px-3 ${t.type === 'cash_out' ? 'text-red-600' : 'text-green-600'}`}>
                      {t.type}
                    </td>
                    <td className="py-2 px-3">৳{t.amount?.toLocaleString()}</td>
                    <td className="py-2 px-3 text-xs">{t.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
