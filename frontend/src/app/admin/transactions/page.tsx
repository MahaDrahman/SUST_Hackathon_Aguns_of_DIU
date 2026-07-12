'use client';

/**
 * /admin/transactions — transaction browser + 24h sparkline.
 *
 * Replaces the previously-404 link in the sidebar. Filters by agent,
 * provider, and a simple time window. The chart is a pure-SVG area
 * chart of hourly volume over the last 24 hours, computed from the
 * raw tx list (not a separate aggregated endpoint).
 */

import { useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';
import { areaPath, linePath, PALETTE } from '@/lib/chart-utils';

interface Tx {
  id: number;
  agent_id: number;
  provider_id: number;
  type: 'cash_in' | 'cash_out';
  amount: number;
  status: string;
  created_at: string;
}

interface Provider { id: number; name: string; display_name: string; }
interface Agent { id: number; name: string; role: string; }

export default function TransactionsPage() {
  const [txs, setTxs] = useState<Tx[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [agentId, setAgentId] = useState<string>('');
  const [providerId, setProviderId] = useState<string>('');
  const [limit, setLimit] = useState<number>(100);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      api.transactions.list({ limit: '1000' }),
      api.providers.list(),
      api.stakeholders.list(),
    ] as const)
      .then(([t, p, a]) => {
        setTxs(t as Tx[]);
        setProviders(p as Provider[]);
        setAgents((a as Agent[]).filter(s => s.role === 'agent'));
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const filtered = useMemo(() => {
    return txs.filter(t =>
      (!agentId || String(t.agent_id) === agentId) &&
      (!providerId || String(t.provider_id) === providerId)
    );
  }, [txs, agentId, providerId]);

  // Build 24 hourly buckets from the most recent tx's created_at
  // backwards. Same approach as the agent dashboard's recent chart.
  const hourly = useMemo(() => buildHourlyBuckets(filtered, 24), [filtered]);

  const providerMap = useMemo(() => Object.fromEntries(providers.map(p => [p.id, p])), [providers]);
  const agentMap = useMemo(() => Object.fromEntries(agents.map(a => [a.id, a])), [agents]);

  return (
    <div>
      <h1 className="text-2xl font-bold mb-2">Transactions</h1>
      <p className="text-sm text-zinc-500 mb-6">Last {limit} tx, filterable by agent and provider.</p>

      {/* Hourly volume chart */}
      <div className="bg-white border rounded-xl p-5 shadow-sm mb-6">
        <div className="flex items-baseline justify-between mb-3">
          <h2 className="font-semibold">Hourly volume (last 24h, filtered)</h2>
          <span className="text-xs text-zinc-500">Σ {hourly.reduce((s, h) => s + h.total, 0).toLocaleString()} tx · {filtered.reduce((s, t) => s + t.amount, 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} ৳</span>
        </div>
        {hourly.every(h => h.total === 0) ? (
          <div className="text-center py-6 text-sm text-zinc-400">No transactions in the current filter window.</div>
        ) : (
          <Sparkline data={hourly} />
        )}
      </div>

      {/* Filter row */}
      <div className="bg-white border rounded-xl p-4 shadow-sm mb-4 flex flex-wrap items-center gap-3">
        <label className="text-sm">
          <span className="text-zinc-500 mr-1">Agent:</span>
          <select value={agentId} onChange={e => setAgentId(e.target.value)} className="border rounded px-2 py-1 text-sm bg-white">
            <option value="">All</option>
            {agents.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="text-zinc-500 mr-1">Provider:</span>
          <select value={providerId} onChange={e => setProviderId(e.target.value)} className="border rounded px-2 py-1 text-sm bg-white">
            <option value="">All</option>
            {providers.map(p => <option key={p.id} value={p.id}>{p.display_name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="text-zinc-500 mr-1">Limit:</span>
          <select value={limit} onChange={e => setLimit(parseInt(e.target.value))} className="border rounded px-2 py-1 text-sm bg-white">
            {[50, 100, 250, 500].map(n => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <span className="ml-auto text-sm text-zinc-500 tabular-nums">{filtered.length} rows</span>
      </div>

      {/* Tx table */}
      <div className="bg-white border rounded-xl shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-zinc-50 text-xs text-zinc-500 uppercase tracking-wide">
            <tr>
              <th className="text-left px-3 py-2">Time</th>
              <th className="text-left px-3 py-2">Agent</th>
              <th className="text-left px-3 py-2">Provider</th>
              <th className="text-left px-3 py-2">Type</th>
              <th className="text-right px-3 py-2">Amount</th>
              <th className="text-left px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={6} className="px-3 py-8 text-center text-zinc-400">Loading…</td></tr>
            ) : error ? (
              <tr><td colSpan={6} className="px-3 py-8 text-center text-red-600">{error}</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={6} className="px-3 py-8 text-center text-zinc-400">No transactions match the filters.</td></tr>
            ) : filtered.slice(0, limit).map(t => (
              <tr key={t.id} className="border-t border-zinc-100 hover:bg-zinc-50">
                <td className="px-3 py-2 text-zinc-700 tabular-nums">{new Date(t.created_at).toLocaleString()}</td>
                <td className="px-3 py-2 text-zinc-700">{agentMap[t.agent_id]?.name ?? `Agent #${t.agent_id}`}</td>
                <td className="px-3 py-2 text-zinc-700">{providerMap[t.provider_id]?.display_name ?? `Provider #${t.provider_id}`}</td>
                <td className="px-3 py-2">
                  <span className={`text-xs px-2 py-0.5 rounded font-medium ${t.type === 'cash_in' ? 'bg-green-100 text-green-700' : 'bg-orange-100 text-orange-700'}`}>
                    {t.type}
                  </span>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{t.amount.toLocaleString()}</td>
                <td className="px-3 py-2 text-zinc-500 text-xs">{t.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface HourlyBucket {
  label: string; // e.g. "12:00"
  total: number;
  cash_in: number;
  cash_out: number;
}

/**
 * Bucket the tx list into N hourly slots ending at the most recent tx.
 * Returns N entries, oldest first. Used by the sparkline.
 */
function buildHourlyBuckets(txs: Tx[], hours: number): HourlyBucket[] {
  if (txs.length === 0) return Array.from({ length: hours }, (_, i) => ({ label: '', total: 0, cash_in: 0, cash_out: 0 }));
  const mostRecent = new Date(txs.reduce((m, t) => {
    const d = new Date(t.created_at).getTime();
    return d > m ? d : m;
  }, 0));
  // Round down to the hour
  mostRecent.setMinutes(0, 0, 0);
  const startMs = mostRecent.getTime() - (hours - 1) * 3600 * 1000;
  const buckets: HourlyBucket[] = [];
  for (let i = 0; i < hours; i++) {
    const ts = startMs + i * 3600 * 1000;
    const d = new Date(ts);
    const label = `${String(d.getHours()).padStart(2, '0')}:00`;
    buckets.push({ label, total: 0, cash_in: 0, cash_out: 0 });
  }
  for (const t of txs) {
    const ts = new Date(t.created_at).getTime();
    const idx = Math.floor((ts - startMs) / (3600 * 1000));
    if (idx < 0 || idx >= hours) continue;
    buckets[idx].total += 1;
    if (t.type === 'cash_in') buckets[idx].cash_in += 1;
    else buckets[idx].cash_out += 1;
  }
  return buckets;
}

function Sparkline({ data }: { data: HourlyBucket[] }) {
  // Two stacked areas: cash_in (blue) + cash_out (amber) on the same baseline.
  const w = 800;
  const h = 140;
  const pad = 8;
  const max = Math.max(1, ...data.map(d => d.total));
  const xStep = (w - pad * 2) / Math.max(1, data.length - 1);
  const yScale = (v: number) => h - pad - ((v / max) * (h - pad * 2));

  const cashInPoints: Array<[number, number]> = data.map((d, i) => [pad + i * xStep, yScale(d.cash_in)]);
  const totalPoints: Array<[number, number]> = data.map((d, i) => [pad + i * xStep, yScale(d.total)]);

  return (
    <div className="w-full overflow-x-auto">
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-32">
        {/* baseline */}
        <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke={PALETTE.rule} />
        {/* cash_in area */}
        <path d={areaPath(cashInPoints, h - pad)} fill={PALETTE.blue} opacity={0.18} />
        <path d={linePath(cashInPoints)} stroke={PALETTE.blue} fill="none" strokeWidth={1.5} />
        {/* total line on top */}
        <path d={linePath(totalPoints)} stroke={PALETTE.text} fill="none" strokeWidth={1.5} strokeDasharray="4 3" />
        {/* x labels: every 4th hour */}
        {data.map((d, i) => (i % 4 === 0) ? (
          <text key={i} x={pad + i * xStep} y={h - 1} fontSize="9" textAnchor="middle" fill={PALETTE.subtle}>{d.label}</text>
        ) : null)}
      </svg>
      <div className="flex gap-4 text-xs text-zinc-500 mt-1">
        <span><span className="inline-block w-3 h-2 align-middle" style={{ background: PALETTE.blue }} /> cash_in count</span>
        <span><span className="inline-block w-3 h-2 align-middle border-t border-dashed" style={{ borderColor: PALETTE.text }} /> total</span>
      </div>
    </div>
  );
}
