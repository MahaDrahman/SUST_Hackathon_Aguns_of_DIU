'use client';

import { useEffect, useState } from 'react';
import { useAuth } from '@/lib/auth-context';
import Link from 'next/link';

type Provider = { id: number; name: string; display_name: string };

type Projection = {
  cash_exhaustion_minutes?: number | null;
  shared_cash_exhaustion_minutes?: number | null;
  cash_exhaustion_at?: string | null;
  cash_confidence?: number;
  composite_confidence?: number;
  confidence_breakdown?: {
    freshness_factor: number;
    sample_factor: number;
    variance_factor: number;
  };
  provider_projections?: Array<{
    provider_id: number;
    provider_name: string;
    display_name: string;
    exhaustion_minutes: number | null;
    exhaustion_at?: string | null;
    confidence: number;
    composite_confidence?: number;
    confidence_breakdown?: {
      freshness_factor: number;
      sample_factor: number;
      variance_factor: number;
    };
    what_if_multiplier?: number;
  }>;
  highest_pressure?: { type: 'shared_cash' | 'provider'; name: string; exhaustion_minutes: number } | null;
};

type ScenarioResp = {
  agent_id: number;
  multipliers: { shared_cash: number; per_provider: Record<number, number> };
  base: Projection;
  scenario: Projection;
};

export default function WhatIfPage() {
  const { authedApi } = useAuth();
  const [stakeholders, setStakeholders] = useState<any[]>([]);
  const [agents, setAgents] = useState<any[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<number>(2);

  // Scenario inputs
  const [sharedMult, setSharedMult] = useState<number>(1); // 1 = unchanged
  const [providerMult, setProviderMult] = useState<Record<number, number>>({}); // 1 = unchanged

  const [baseProjection, setBaseProjection] = useState<Projection | null>(null);
  const [scenarioResult, setScenarioResult] = useState<ScenarioResp | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    authedApi<any[]>('/stakeholders').then(d => {
      const agentList = d.filter((s: any) => s.role === 'agent');
      setStakeholders(agentList);
      setAgents(agentList);
      if (agentList.length > 0) setSelectedAgent(agentList[0].id);
    }).catch(e => setError(e.message));
    authedApi<Provider[]>('/operations/providers').then(setProviders).catch(() => {});
  }, [authedApi]);

  const loadBase = () => {
    setError('');
    authedApi<Projection>(`/operations/agents/${selectedAgent}/projection`)
      .then(setBaseProjection)
      .catch(e => setError(e.message));
  };

  useEffect(() => { if (selectedAgent) loadBase(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [selectedAgent]);

  const runScenario = async () => {
    setLoading(true);
    setError('');
    try {
      const body: any = {};
      if (sharedMult !== 1) body.shared_cash = sharedMult;
      const providerEntries = Object.entries(providerMult)
        .filter(([, v]) => v !== 1)
        .map(([k, v]) => [k, v]);
      if (providerEntries.length > 0) {
        body.provider = Object.fromEntries(providerEntries);
      }
      const r = await authedApi<ScenarioResp>(`/operations/agents/${selectedAgent}/what-if`, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      setScenarioResult(r);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { /* reset scenario when agent changes */ setScenarioResult(null); }, [selectedAgent]);

  const fmtMin = (m: number | null | undefined) => {
    if (m === null || m === undefined) return '∞';
    if (m < 60) return `${Math.round(m)} min`;
    return `${(m / 60).toFixed(1)} h`;
  };

  const fmtTime = (iso: string | null | undefined) => {
    if (!iso) return '—';
    return new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
  };

  const fmtPct = (n: number | undefined) => (typeof n === 'number' ? `${Math.round(n * 100)}%` : '—');

  return (
    <div>
      <div className="mb-6">
        <Link href="/admin/insights" className="text-xs text-blue-600 hover:underline">← Back to Insights</Link>
        <h1 className="text-2xl font-bold mt-2">What-If Simulator</h1>
        <p className="text-sm text-zinc-500">
          Change outflow assumptions and see how exhaustion timing &amp; confidence would shift.
          Math is run on the live projection — pure arithmetic, no model.
        </p>
      </div>

      {/* Agent + controls */}
      <div className="bg-white border rounded-xl p-5 shadow-sm mb-6">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <label className="text-sm">
            <span className="font-medium text-zinc-700">Agent</span>
            <select
              className="block w-full mt-1 border rounded-lg px-3 py-2 text-sm bg-white"
              value={selectedAgent}
              onChange={e => setSelectedAgent(parseInt(e.target.value))}
            >
              {agents.map((a: any) => (
                <option key={a.id} value={a.id}>{a.name} ({a.area})</option>
              ))}
            </select>
          </label>

          <div>
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-zinc-700">Shared cash multiplier</span>
              <span className="text-sm font-mono font-semibold">{sharedMult.toFixed(2)}×</span>
            </div>
            <input
              type="range" min={0.25} max={4} step={0.25}
              value={sharedMult}
              onChange={e => setSharedMult(parseFloat(e.target.value))}
              className="w-full mt-2"
            />
            <div className="flex justify-between text-xs text-zinc-400 mt-1">
              <span>0.25×</span><span>1× (baseline)</span><span>4×</span>
            </div>
            <p className="text-xs text-zinc-500 mt-1">
              e.g. 2× means "twice as much cash flowing out per minute" — e.g. payday, holiday rush, fraud.
            </p>
          </div>
        </div>

        {providers.length > 0 && (
          <div className="mt-5 pt-5 border-t">
            <div className="text-sm font-medium text-zinc-700 mb-3">Per-provider outflow multiplier</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {providers.map(p => (
                <div key={p.id} className="flex items-center gap-3">
                  <span className="w-24 text-sm">{p.display_name}</span>
                  <input
                    type="range" min={0.25} max={4} step={0.25}
                    value={providerMult[p.id] ?? 1}
                    onChange={e => setProviderMult(prev => ({ ...prev, [p.id]: parseFloat(e.target.value) }))}
                    className="flex-1"
                  />
                  <span className="w-12 text-right text-sm font-mono">
                    {(providerMult[p.id] ?? 1).toFixed(2)}×
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="mt-5 flex items-center gap-3">
          <button
            onClick={runScenario}
            disabled={loading}
            className="text-sm bg-purple-600 text-white px-4 py-2 rounded-lg hover:bg-purple-700 disabled:opacity-50"
          >
            {loading ? 'Running…' : 'Run scenario'}
          </button>
          <button
            onClick={() => { setSharedMult(1); setProviderMult({}); setScenarioResult(null); }}
            className="text-xs text-zinc-500 hover:text-zinc-700"
          >
            Reset to 1× (baseline)
          </button>
          {error && <span className="text-sm text-red-600">{error}</span>}
        </div>
      </div>

      {/* Baseline projection */}
      {baseProjection && (
        <div className="mb-6">
          <h2 className="text-sm font-semibold text-zinc-500 uppercase mb-2">Baseline (current data)</h2>
          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div>
                <div className="text-xs text-zinc-500">Shared cash runs out in</div>
                <div className="text-xl font-bold">{fmtMin(baseProjection.cash_exhaustion_minutes ?? null)}</div>
                <div className="text-xs text-zinc-500 mt-1">at {fmtTime(baseProjection.cash_exhaustion_at ?? null)}</div>
              </div>
              <div>
                <div className="text-xs text-zinc-500">Composite confidence</div>
                <div className="text-xl font-bold">{fmtPct(baseProjection.composite_confidence)}</div>
                {baseProjection.confidence_breakdown && (
                  <div className="text-xs text-zinc-500 mt-1 space-x-2">
                    <span>fresh {fmtPct(baseProjection.confidence_breakdown.freshness_factor)}</span>
                    <span>·</span>
                    <span>sample {fmtPct(baseProjection.confidence_breakdown.sample_factor)}</span>
                    <span>·</span>
                    <span>var {fmtPct(baseProjection.confidence_breakdown.variance_factor)}</span>
                  </div>
                )}
              </div>
              <div>
                <div className="text-xs text-zinc-500">Highest pressure bucket</div>
                {(() => {
                  const pp = baseProjection.provider_projections || [];
                  const worst = pp.filter(x => x.exhaustion_minutes !== null).sort((a, b) => (a.exhaustion_minutes! - b.exhaustion_minutes!))[0];
                  if (!worst) return <div className="text-sm text-zinc-400">No pressure</div>;
                  return (
                    <>
                      <div className="text-xl font-bold">{worst.provider_name}</div>
                      <div className="text-xs text-zinc-500 mt-1">{fmtMin(worst.exhaustion_minutes)}</div>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Scenario result */}
      {scenarioResult && (
        <div>
          <h2 className="text-sm font-semibold text-zinc-500 uppercase mb-2">Scenario projection</h2>
          <div className="bg-purple-50 border border-purple-200 rounded-xl p-5 shadow-sm mb-4">
            <div className="text-xs text-purple-700 mb-2">
              Scenario inputs: shared×{scenarioResult.multipliers?.shared_cash ?? 1}
              {scenarioResult.multipliers?.per_provider && Object.keys(scenarioResult.multipliers.per_provider).length > 0 && (
                <span> · {Object.entries(scenarioResult.multipliers.per_provider).map(([k, v]) => `p${k}=${v}×`).join(', ')}</span>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div>
                <div className="text-xs text-zinc-600">Shared cash runs out in</div>
                <div className="text-xl font-bold text-purple-900">
                  {fmtMin(scenarioResult.scenario.shared_cash_exhaustion_minutes ?? null)}
                </div>
                {scenarioResult.base.cash_exhaustion_minutes != null && scenarioResult.scenario.shared_cash_exhaustion_minutes != null && (
                  <div className="text-xs mt-1 text-purple-700">
                    Δ {Math.round((scenarioResult.scenario.shared_cash_exhaustion_minutes ?? 0) - (scenarioResult.base.cash_exhaustion_minutes ?? 0))} min
                  </div>
                )}
              </div>
              <div>
                <div className="text-xs text-zinc-600">Highest pressure (scenario)</div>
                {scenarioResult.scenario.highest_pressure ? (
                  <>
                    <div className="text-xl font-bold text-purple-900">{scenarioResult.scenario.highest_pressure.name}</div>
                    <div className="text-xs text-zinc-600 mt-1">{fmtMin(scenarioResult.scenario.highest_pressure.exhaustion_minutes)}</div>
                  </>
                ) : <div className="text-sm text-zinc-400">No pressure</div>}
              </div>
              <div />
            </div>
          </div>

          {/* Per-provider comparison */}
          <div className="bg-white border rounded-xl shadow-sm overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 text-zinc-600 text-xs uppercase">
                <tr>
                  <th className="text-left px-4 py-2">Provider</th>
                  <th className="text-right px-4 py-2">Baseline</th>
                  <th className="text-right px-4 py-2">Scenario</th>
                  <th className="text-right px-4 py-2">Δ (min)</th>
                  <th className="text-right px-4 py-2">Baseline conf.</th>
                  <th className="text-right px-4 py-2">Scenario conf.</th>
                </tr>
              </thead>
              <tbody>
                {(scenarioResult.scenario.provider_projections || []).map(s => {
                  const b = (scenarioResult.base.provider_projections || []).find(x => x.provider_id === s.provider_id);
                  const delta = (s.exhaustion_minutes !== null && b && b.exhaustion_minutes !== null && b.exhaustion_minutes !== undefined)
                    ? Math.round(s.exhaustion_minutes! - (b.exhaustion_minutes ?? 0)) : null;
                  return (
                    <tr key={s.provider_id} className="border-t hover:bg-zinc-50">
                      <td className="px-4 py-2 font-medium">{s.provider_name}</td>
                      <td className="px-4 py-2 text-right">{fmtMin(b?.exhaustion_minutes ?? null)}</td>
                      <td className="px-4 py-2 text-right text-purple-700 font-medium">{fmtMin(s.exhaustion_minutes)}</td>
                      <td className={`px-4 py-2 text-right ${delta !== null && delta < 0 ? 'text-red-600' : 'text-green-600'}`}>
                        {delta === null ? '—' : `${delta > 0 ? '+' : ''}${delta}`}
                      </td>
                      <td className="px-4 py-2 text-right">{fmtPct(b?.composite_confidence)}</td>
                      <td className="px-4 py-2 text-right">{fmtPct(s.composite_confidence)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <p className="text-xs text-zinc-400 mt-3">
            Scenario runs the same pure-math projection pipeline as baseline but multiplies each &quot;current burn rate&quot; by the slider value before recomputing the time-to-exhaustion. Confidence factors recompute too — sample size doesn&apos;t change, but variance factor can shift.
          </p>
        </div>
      )}
    </div>
  );
}