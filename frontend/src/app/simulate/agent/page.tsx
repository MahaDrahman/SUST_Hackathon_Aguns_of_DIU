'use client';

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import {
  ANOMALY_TYPE_ORDER,
  type AnomalyType,
} from '@/lib/anomaly-types';
import {
  AnomalyBadge,
  AnomalyChip,
  AnomalyDetailPanel,
} from '@/components/anomaly-badge';
import { effectiveAlertType } from '@/lib/effective-type';

export default function AgentDashboard() {
  const [stakeholders, setStakeholders] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<number>(2);
  const [drawer, setDrawer] = useState<any>(null);
  const [balances, setBalances] = useState<any[]>([]);
  const [transactions, setTransactions] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [unseenOnly, setUnseenOnly] = useState(true);
  const [unseenCount, setUnseenCount] = useState<number>(0);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [providers, setProviders] = useState<any[]>([]);
  const [projection, setProjection] = useState<any>(null);
  const [editCash, setEditCash] = useState('');
  const [editBalance, setEditBalance] = useState<Record<string, string>>({});
  const [log, setLog] = useState<string[]>([]);

  // Anomaly-type filter chips. Hidden types stay visible in counts but
  // don't appear in the list. State persists per-user via localStorage so
  // a risk_analyst's filter selection survives a refresh.
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => {
    if (typeof window === 'undefined') return new Set();
    try {
      const raw = window.localStorage.getItem('agent:hiddenTypes');
      return new Set(raw ? (JSON.parse(raw) as string[]) : []);
    } catch {
      return new Set();
    }
  });
  const toggleType = (t: string) => {
    setHiddenTypes(prev => {
      const next = new Set(prev);
      if (next.has(t)) next.delete(t);
      else next.add(t);
      try {
        window.localStorage.setItem(
          'agent:hiddenTypes',
          JSON.stringify([...next]),
        );
      } catch {
        /* localStorage may be disabled (private mode) — non-fatal */
      }
      return next;
    });
  };

  // The selected alert drives the detail panel below the list.
  const [selectedAlert, setSelectedAlert] = useState<any | null>(null);

  const addLog = (msg: string) => setLog(prev => [msg, ...prev].slice(0, 20));

  useEffect(() => {
    api.stakeholders.list().then(d => {
      setStakeholders(d.filter((s: any) => s.role === 'agent'));
    });
    api.providers.list().then(setProviders);
  }, []);

  const loadData = (id: number) => {
    api.liquidity.get(id).then(d => {
      setDrawer({ agent_id: d.agent_id, physical_cash: d.shared_cash });
      setEditCash(String(d.shared_cash));
      setBalances(d.balances);
      const m: Record<string, string> = {};
      d.balances.forEach((b: any) => { m[b.provider_id] = String(b.e_money_balance); });
      setEditBalance(m);
    }).catch(() => {});
    api.projection.get(id).then(setProjection).catch(() => {});
    api.transactions.list({ agent_id: String(id) }).then(setTransactions).catch(() => {});

    // Active list: scoped to this agent, filtered by unseen if the toggle is on.
    const activeParams: Record<string, string> = { agent_id: String(id), limit: '50' };
    if (unseenOnly) activeParams.unseen = 'true';
    api.alerts.list(activeParams).then(d => setAlerts(d)).catch(() => {});

    // Counts: total for this agent (cheap, single query, used for the badge).
    api.alerts.list({ agent_id: String(id), limit: '500' }).then((d: any[]) => {
      setTotalCount(d.length);
      setUnseenCount(d.filter(a => !a.seen).length);
    }).catch(() => {});
  };

  useEffect(() => {
    if (selectedId) loadData(selectedId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, unseenOnly]);

  const updateDrawer = async () => {
    const val = parseFloat(editCash);
    if (isNaN(val)) return;
    await api.drawer.set(selectedId, val);
    addLog(`Updated shared cash to ৳${val}`);
    loadData(selectedId);
  };

  const updateBalance = async (providerId: number) => {
    const val = parseFloat(editBalance[providerId] || '0');
    if (isNaN(val)) return;
    await api.balances.set(selectedId, providerId, val);
    addLog(`Updated provider ${providerId} balance to ৳${val}`);
    loadData(selectedId);
  };

  // Clicking an alert marks it as seen so it disappears from the "unseen" view.
  // The alert itself is never deleted from the DB; toggle "Show all" to see it.
  const handleAlertClick = async (a: any) => {
    if (a.seen) return;
    try {
      await api.alerts.markSeen(a.id);
      addLog(`Marked alert #${a.id} as seen`);
      loadData(selectedId);
    } catch (e: any) {
      addLog(`Failed to mark seen: ${e.message}`);
    }
  };

  const totalCash = drawer ? drawer.physical_cash : 0;
  const totalEmoney = balances.reduce((s, b) => s + b.e_money_balance, 0);

  const formatTime = (iso: string | null) => {
    if (!iso) return '—';
    const d = new Date(iso);
    return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
  };

  const projectionBadge = (mins: number | null) => {
    if (mins === null) return <span className="text-green-600 text-xs font-medium">Stable</span>;
    if (mins < 30) return <span className="text-red-600 text-xs font-bold">Critical ({Math.round(mins)} min)</span>;
    if (mins < 60) return <span className="text-orange-500 text-xs font-bold">Warning ({Math.round(mins)} min)</span>;
    if (mins < 180) return <span className="text-yellow-600 text-xs font-medium">{Math.round(mins)} min</span>;
    return <span className="text-green-600 text-xs">{Math.round(mins)} min</span>;
  };

  const confidenceBadge = (conf: number) => {
    const pct = Math.round(conf * 100);
    const note = conf < 0.4 ? ' · Stale/missing data' : '';
    return (
      <span className={`text-xs font-medium ${
        pct >= 70 ? 'text-green-600' :
        pct >= 40 ? 'text-yellow-600' :
        'text-red-600'
      }`}>
        {pct}% confidence{note}
      </span>
    );
  };

  return (
    <div className="p-6 max-w-6xl mx-auto">
      <h1 className="text-2xl font-bold mb-2">Agent Dashboard</h1>

      <div className="mb-6">
        <label className="text-sm font-medium text-zinc-600 mr-2">Select Agent:</label>
        <select
          className="border rounded-lg px-3 py-2 text-sm bg-white"
          value={selectedId}
          onChange={e => setSelectedId(Number(e.target.value))}
        >
          {stakeholders.map((s: any) => (
            <option key={s.id} value={s.id}>{s.name} ({s.area})</option>
          ))}
        </select>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Shared Cash (Physical Drawer)</div>
          <div className="text-2xl font-bold text-green-700">৳{totalCash.toLocaleString()}</div>
          {projection && <div className="mt-1">{projectionBadge(projection.cash_exhaustion_minutes)}</div>}
        </div>
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Total E-Money (All Providers)</div>
          <div className="text-2xl font-bold text-blue-700">৳{totalEmoney.toLocaleString()}</div>
        </div>
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <div className="text-sm text-zinc-500">Total Combined Value</div>
          <div className="text-2xl font-bold text-zinc-900">৳{(totalCash + totalEmoney).toLocaleString()}</div>
        </div>
      </div>

      {/* Projection / Pressure */}
      {projection && projection.highest_pressure && (
        <div className={`mb-6 p-4 rounded-xl border-l-4 ${
          projection.highest_pressure.exhaustion_minutes < 30 ? 'border-l-red-500 bg-red-50' :
          projection.highest_pressure.exhaustion_minutes < 60 ? 'border-l-orange-500 bg-orange-50' :
          'border-l-yellow-500 bg-yellow-50'
        }`}>
          <div className="font-medium">
            Highest Pressure: <span className="font-bold">{projection.highest_pressure.name}</span>
            {' '}~{Math.round(projection.highest_pressure.exhaustion_minutes)} minutes remaining
          </div>
          <div className="text-sm text-zinc-600 mt-1">
            Shared cash runs out at {formatTime(projection.cash_exhaustion_at)}
            {' · '}{confidenceBadge(projection.cash_confidence)}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
        {/* Provider Balances */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Provider E-Money Balances (Separate Accounts)</h2>
          <div className="space-y-3">
            {providers.map((p: any) => {
              const bal = balances.find((b: any) => b.provider_id === p.id);
              const pp = projection?.provider_projections?.find((x: any) => x.provider_id === p.id);
              return (
                <div key={p.id} className="flex flex-col gap-1 pb-2 border-b">
                  <div className="flex items-center gap-3">
                    <span className="w-20 text-sm font-medium">{p.display_name}</span>
                    <input
                      type="number"
                      className="flex-1 border rounded px-2 py-1 text-sm"
                      value={editBalance[p.id] ?? ''}
                      onChange={e => setEditBalance(prev => ({ ...prev, [p.id]: e.target.value }))}
                    />
                    <button
                      onClick={() => updateBalance(p.id)}
                      className="text-xs bg-blue-600 text-white px-3 py-1 rounded hover:bg-blue-700"
                    >
                      Update
                    </button>
                  </div>
                  {pp && (
                    <div className="text-xs text-zinc-500 ml-20">
                      Net depletion: ৳{pp.net_depletion_rate}/min ·
                      {' '}{projectionBadge(pp.exhaustion_minutes)} ·
                      {' '}{confidenceBadge(pp.confidence)}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Cash Drawer */}
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Shared Cash Drawer</h2>
          <div className="flex items-center gap-3 mb-3">
            <input
              type="number"
              className="flex-1 border rounded px-2 py-1 text-sm"
              value={editCash}
              onChange={e => setEditCash(e.target.value)}
            />
            <button
              onClick={updateDrawer}
              className="text-sm bg-green-600 text-white px-4 py-1.5 rounded hover:bg-green-700"
            >
              Update Cash
            </button>
          </div>
          {projection && (
            <div className="text-sm text-zinc-600 bg-zinc-50 rounded-lg p-3">
              <div>Net cash depletion: ৳{(
                projection.provider_projections?.reduce((s: number, p: any) => s + p.net_depletion_rate, 0) || 0
              ).toFixed(2)}/min (cash_out − cash_in)</div>
              <div>Projected exhaustion: {formatTime(projection.cash_exhaustion_at)}</div>
              <div>{confidenceBadge(projection.cash_confidence)}</div>
            </div>
          )}
        </div>
      </div>

      {/* Alerts */}
      <div className="bg-white border rounded-xl p-5 shadow-sm mb-6">
        <div className="flex items-center justify-between mb-3 gap-3 flex-wrap">
          <div className="flex items-center gap-3">
            <h2 className="font-semibold">
              Alerts
              <span className="ml-2 text-xs font-normal text-zinc-500">
                {unseenOnly
                  ? `${unseenCount} unseen · ${totalCount} total`
                  : `${totalCount} total`}
              </span>
            </h2>
            <label className="flex items-center gap-1 text-xs text-zinc-600 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={unseenOnly}
                onChange={e => setUnseenOnly(e.target.checked)}
                className="rounded"
              />
              Unseen only
            </label>
          </div>
          <button
            onClick={async () => {
              try {
                const res = await api.alerts.scan();
                addLog(`Scan complete: ${res.created} new alert(s)`);
                if (selectedId) loadData(selectedId);
              } catch (e: any) {
                addLog(`Scan failed: ${e.message}`);
              }
            }}
            className="text-xs bg-indigo-600 text-white px-3 py-1.5 rounded hover:bg-indigo-700"
          >
            Scan for alerts
          </button>
        </div>

        {/* Filter chip row — click a chip to toggle whether alerts of
            that type are shown. Counts include the full set (chip is grey
            when its count is zero). */}
        <div className="flex flex-wrap gap-1.5 mb-3">
          {ANOMALY_TYPE_ORDER.map(t => {
            const count = alerts.filter(a => a.type === t).length;
            return (
              <AnomalyChip
                key={t}
                type={t}
                count={count}
                active={!hiddenTypes.has(t)}
                onToggle={() => toggleType(t)}
              />
            );
          })}
        </div>

        {alerts.length === 0 && <p className="text-sm text-zinc-400">{unseenOnly ? 'No unseen alerts' : 'No alerts'}</p>}
        <div className="space-y-2 max-h-48 overflow-auto">
          {alerts
            .filter((a: any) => !hiddenTypes.has(a.type))
            .map((a: any) => (
              <div
                key={a.id}
                onClick={() => {
                  setSelectedAlert(a);
                  handleAlertClick(a);
                }}
                className={`text-sm p-3 rounded-lg border-l-4 cursor-pointer hover:opacity-80 transition-opacity ${
                  a.severity === 'critical' ? 'border-l-red-500 bg-red-50' :
                  a.severity === 'high' ? 'border-l-orange-500 bg-orange-50' :
                  a.severity === 'medium' ? 'border-l-yellow-500 bg-yellow-50' :
                  'border-l-blue-500 bg-blue-50'
                } ${a.seen ? 'opacity-60' : 'ring-1 ring-blue-200'} ${
                  selectedAlert?.id === a.id ? 'ring-2 ring-blue-500' : ''
                }`}
                title={a.seen ? 'Seen — click history to review' : 'Click to mark as seen'}
              >
                <div className="flex items-center gap-2">
                  {!a.seen && <span className="inline-block w-2 h-2 rounded-full bg-blue-500" aria-label="unseen" />}
                  <AnomalyBadge type={a.type} />
                  <span className="text-zinc-700"> — {a.recommended_action || 'No action'}</span>
                  <span className="ml-auto text-xs text-zinc-400">[{a.status}]</span>
                </div>
              </div>
            ))}
        </div>

        {/* Selected-alert detail panel — shows the friendly description
            plus any evidence.extra keys (e.g. shared_device_hash,
            cache_hit, threshold_multiplier) with human labels. */}
        {selectedAlert && (
          <div className="mt-4">
            <AnomalyDetailPanel
              type={effectiveAlertType(selectedAlert)}
              evidenceJson={(() => {
                try {
                  return selectedAlert.evidence_json
                    ? JSON.parse(selectedAlert.evidence_json)
                    : null;
                } catch {
                  return null;
                }
              })()}
              severity={selectedAlert.severity}
              recommendedAction={selectedAlert.recommended_action}
            />
          </div>
        )}
      </div>

      {/* Transactions & Log */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Recent Transactions</h2>
          <div className="max-h-64 overflow-auto text-sm">
            <table className="w-full">
              <thead><tr className="text-left text-zinc-500"><th>Time</th><th>Provider</th><th>Type</th><th>Amount</th></tr></thead>
              <tbody>
                {transactions.slice(0, 10).map((t: any) => (
                  <tr key={t.id} className="border-t">
                    <td className="py-1 text-xs">{t.created_at?.slice(11, 19)}</td>
                    <td>{t.display_name}</td>
                    <td className={t.type === 'cash_out' ? 'text-red-600' : 'text-green-600'}>{t.type}</td>
                    <td>৳{t.amount}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-white border rounded-xl p-5 shadow-sm">
          <h2 className="font-semibold mb-3">Action Log</h2>
          <div className="max-h-64 overflow-auto text-sm">
            {log.map((msg, i) => (
              <div key={i} className="py-1 border-b text-zinc-600">{msg}</div>
            ))}
            {log.length === 0 && <p className="text-zinc-400">No actions yet</p>}
          </div>
        </div>
      </div>
    </div>
  );
}
