'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useAuth } from '@/lib/auth-context';

type CrossProviderRow = {
  account_id: string;
  provider_count: number;
  providers: string;
  agent_count: number;
  agents: string;
  total_amount: number;
  total_cash_out: number;
  tx_count: number;
};

type HotspotRow = {
  area: string;
  agent_count: number;
  tx_count: number;
  total_volume: number;
  total_cash_out: number;
  total_cash_in: number;
};

export default function AdminInsightsPage() {
  const { authedApi } = useAuth();
  const [tab, setTab] = useState<'cross' | 'hotspots'>('cross');

  // Cross-provider state
  const [minProviders, setMinProviders] = useState(2);
  const [sinceDays, setSinceDays] = useState(30);
  const [crossData, setCrossData] = useState<CrossProviderRow[] | null>(null);
  const [crossLoading, setCrossLoading] = useState(false);
  const [crossError, setCrossError] = useState('');

  // Hotspot state
  const [sinceDaysH, setSinceDaysH] = useState(30);
  const [hotspotData, setHotspotData] = useState<HotspotRow[] | null>(null);
  const [hotspotLoading, setHotspotLoading] = useState(false);
  const [hotspotError, setHotspotError] = useState('');

  const loadCross = () => {
    setCrossLoading(true);
    setCrossError('');
    const params: Record<string, string> = { minProviders: String(minProviders), limit: '50' };
    if (sinceDays > 0) {
      const since = new Date(Date.now() - sinceDays * 86400_000).toISOString();
      params.since = since;
    }
    authedApi<CrossProviderRow[]>(`/operations/insights/cross-provider?${new URLSearchParams(params).toString()}`)
      .then(setCrossData)
      .catch(e => setCrossError(e.message))
      .finally(() => setCrossLoading(false));
  };

  const loadHotspots = () => {
    setHotspotLoading(true);
    setHotspotError('');
    const params: Record<string, string> = {};
    if (sinceDaysH > 0) {
      const since = new Date(Date.now() - sinceDaysH * 86400_000).toISOString();
      params.since = since;
    }
    const qs = new URLSearchParams(params).toString();
    authedApi<HotspotRow[]>(`/operations/insights/hotspots${qs ? `?${qs}` : ''}`)
      .then(setHotspotData)
      .catch(e => setHotspotError(e.message))
      .finally(() => setHotspotLoading(false));
  };

  useEffect(() => { loadCross(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);
  useEffect(() => { loadHotspots(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold">Advanced Insights</h1>
          <p className="text-sm text-zinc-500">
            Cross-provider patterns, geographic hotspots, and projection simulators — all derived from existing data via SQL joins and pure math.
          </p>
        </div>
        <Link
          href="/admin/insights/what-if"
          className="text-sm bg-purple-600 text-white px-4 py-2 rounded-lg hover:bg-purple-700"
        >
          Open What-If Simulator →
        </Link>
      </div>

      {/* Tabs */}
      <div className="border-b mb-6 flex gap-2">
        <button
          onClick={() => setTab('cross')}
          className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
            tab === 'cross' ? 'border-blue-600 text-blue-700' : 'border-transparent text-zinc-500 hover:text-zinc-700'
          }`}
        >
          Cross-Provider Accounts
        </button>
        <button
          onClick={() => setTab('hotspots')}
          className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
            tab === 'hotspots' ? 'border-blue-600 text-blue-700' : 'border-transparent text-zinc-500 hover:text-zinc-700'
          }`}
        >
          Area Hotspots
        </button>
      </div>

      {tab === 'cross' && (
        <section>
          <div className="bg-white border rounded-xl p-4 shadow-sm mb-4 flex flex-wrap gap-4 items-end">
            <label className="text-xs font-medium text-zinc-600">
              Min providers per account
              <input
                type="number" min={2} max={5}
                className="block mt-1 border rounded px-2 py-1.5 text-sm w-20"
                value={minProviders}
                onChange={e => setMinProviders(parseInt(e.target.value) || 2)}
              />
            </label>
            <label className="text-xs font-medium text-zinc-600">
              Window (days)
              <input
                type="number" min={1} max={365}
                className="block mt-1 border rounded px-2 py-1.5 text-sm w-20"
                value={sinceDays}
                onChange={e => setSinceDays(parseInt(e.target.value) || 30)}
              />
            </label>
            <button
              onClick={loadCross}
              className="text-sm bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700"
              disabled={crossLoading}
            >
              {crossLoading ? 'Loading…' : 'Refresh'}
            </button>
            {crossData && (
              <span className="ml-auto text-xs text-zinc-500">
                {crossData.length} account(s) match · min {minProviders} providers
              </span>
            )}
          </div>

          {crossError && <div className="text-red-600 text-sm">{crossError}</div>}

          {crossData && crossData.length === 0 && (
            <div className="bg-white border rounded-xl p-6 text-sm text-zinc-500 text-center">
              No accounts appear on {minProviders}+ providers in this window. (Try widening the window or lowering the threshold.)
            </div>
          )}

          {crossData && crossData.length > 0 && (
            <div className="bg-white border rounded-xl shadow-sm overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-zinc-50 text-zinc-600 text-xs uppercase">
                  <tr>
                    <th className="text-left px-4 py-2">Account</th>
                    <th className="text-left px-4 py-2">Providers</th>
                    <th className="text-right px-4 py-2"># Providers</th>
                    <th className="text-left px-4 py-2">Agents</th>
                    <th className="text-right px-4 py-2">Total Volume</th>
                    <th className="text-right px-4 py-2">Cash Out</th>
                    <th className="text-right px-4 py-2">Tx Count</th>
                  </tr>
                </thead>
                <tbody>
                  {crossData.map(r => (
                    <tr key={r.account_id} className="border-t hover:bg-zinc-50">
                      <td className="px-4 py-2 font-mono text-xs">{r.account_id}</td>
                      <td className="px-4 py-2">
                        <div className="flex flex-wrap gap-1">
                          {(r.providers || '').split(',').filter(Boolean).map(p => (
                            <span key={p} className="text-xs rounded bg-blue-100 text-blue-800 px-2 py-0.5">{p}</span>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-2 text-right font-medium">{r.provider_count}</td>
                      <td className="px-4 py-2 text-xs text-zinc-600">{r.agents || '—'}</td>
                      <td className="px-4 py-2 text-right font-medium">৳{r.total_amount.toLocaleString()}</td>
                      <td className="px-4 py-2 text-right text-red-700">৳{(r.total_cash_out ?? 0).toLocaleString()}</td>
                      <td className="px-4 py-2 text-right">{r.tx_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="text-xs text-zinc-400 mt-3">
            Same mobile-wallet account number seen on multiple providers within the window may indicate collusion, shared-agent rerouting, or platform misuse. Investigate before taking action.
          </p>
        </section>
      )}

      {tab === 'hotspots' && (
        <section>
          <div className="bg-white border rounded-xl p-4 shadow-sm mb-4 flex flex-wrap gap-4 items-end">
            <label className="text-xs font-medium text-zinc-600">
              Window (days)
              <input
                type="number" min={1} max={365}
                className="block mt-1 border rounded px-2 py-1.5 text-sm w-20"
                value={sinceDaysH}
                onChange={e => setSinceDaysH(parseInt(e.target.value) || 30)}
              />
            </label>
            <button
              onClick={loadHotspots}
              className="text-sm bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700"
              disabled={hotspotLoading}
            >
              {hotspotLoading ? 'Loading…' : 'Refresh'}
            </button>
            {hotspotData && (
              <span className="ml-auto text-xs text-zinc-500">{hotspotData.length} area(s)</span>
            )}
          </div>

          {hotspotError && <div className="text-red-600 text-sm">{hotspotError}</div>}

          {hotspotData && hotspotData.length === 0 && (
            <div className="bg-white border rounded-xl p-6 text-sm text-zinc-500 text-center">
              No transactions in this window.
            </div>
          )}

          {hotspotData && hotspotData.length > 0 && (
            <div className="bg-white border rounded-xl shadow-sm overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-zinc-50 text-zinc-600 text-xs uppercase">
                  <tr>
                    <th className="text-left px-4 py-2">Area</th>
                    <th className="text-right px-4 py-2">Agents</th>
                    <th className="text-right px-4 py-2">Tx Count</th>
                    <th className="text-right px-4 py-2">Total Volume</th>
                    <th className="text-right px-4 py-2">Cash Out</th>
                    <th className="text-right px-4 py-2">Cash In</th>
                    <th className="text-left px-4 py-2">Pressure</th>
                  </tr>
                </thead>
                <tbody>
                  {(() => {
                    const decorated = hotspotData.map(h => ({
                      ...h,
                      net_flow: h.total_cash_out - h.total_cash_in,
                    }));
                    const maxAbs = Math.max(...decorated.map(h => Math.abs(h.net_flow)), 1);
                    return decorated.map(h => {
                      const ratio = Math.abs(h.net_flow) / maxAbs;
                      const dir = h.net_flow < 0 ? 'red' : 'green';
                      return (
                        <tr key={h.area} className="border-t hover:bg-zinc-50">
                          <td className="px-4 py-2 font-medium">{h.area}</td>
                          <td className="px-4 py-2 text-right">{h.agent_count}</td>
                          <td className="px-4 py-2 text-right">{h.tx_count}</td>
                          <td className="px-4 py-2 text-right font-medium">৳{h.total_volume.toLocaleString()}</td>
                          <td className="px-4 py-2 text-right text-red-700">৳{h.total_cash_out.toLocaleString()}</td>
                          <td className="px-4 py-2 text-right text-green-700">৳{h.total_cash_in.toLocaleString()}</td>
                          <td className="px-4 py-2">
                            <div className="flex items-center gap-2">
                              <span className={`font-mono text-xs ${dir === 'red' ? 'text-red-700' : 'text-green-700'}`}>
                                {h.net_flow > 0 ? '+' : ''}{h.net_flow.toLocaleString()}
                              </span>
                              <div className="h-2 w-20 bg-zinc-100 rounded-full overflow-hidden">
                                <div
                                  className={`h-full ${dir === 'red' ? 'bg-red-500' : 'bg-green-500'}`}
                                  style={{ width: `${Math.max(5, ratio * 100)}%` }}
                                />
                              </div>
                            </div>
                          </td>
                        </tr>
                      );
                    });
                  })()}
                </tbody>
              </table>
            </div>
          )}

          <p className="text-xs text-zinc-400 mt-3">
            Areas sorted by net outflow. Persistent net outflow across multiple agents signals liquidity stress — useful for field-team placement or upstream provider reminders.
          </p>
        </section>
      )}
    </div>
  );
}