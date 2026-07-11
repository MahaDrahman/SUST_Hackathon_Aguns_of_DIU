'use client';

import { useEffect, useMemo, useState } from 'react';
import { useAuth } from '@/lib/auth-context';
import { useLocale, pickExplanation } from '@/lib/locale-context';

interface Alert {
  id: number;
  agent_id: number;
  agent_name: string;
  agent_area: string | null;
  provider_id: number | null;
  provider_display_name: string | null;
  type: 'liquidity' | 'anomaly' | 'data_issue';
  severity: 'low' | 'medium' | 'high' | 'critical';
  status: 'open' | 'acknowledged' | 'escalated' | 'resolved';
  priority: number;
  owner_role: string | null;
  recommended_action: string | null;
  evidence_json: string | null;
  explanation_en?: string;
  explanation_bn?: string;
  explanation_banglish?: string;
  created_at: string;
  updated_at: string;
}

interface HistoryEntry {
  id: number;
  action: string;
  actor_role: string | null;
  actor_name: string | null;
  note: string | null;
  created_at: string;
}

// Hardcoded transition table — must mirror backend VALID_TRANSITIONS.
const VALID_TRANSITIONS: Record<string, string[]> = {
  open: ['acknowledged', 'escalated', 'resolved'],
  acknowledged: ['escalated', 'resolved'],
  escalated: ['acknowledged', 'resolved'],
  resolved: ['open'],
};

const SEVERITY_COLORS: Record<string, string> = {
  critical: 'bg-red-100 text-red-900 border-red-300',
  high: 'bg-orange-100 text-orange-900 border-orange-300',
  medium: 'bg-yellow-100 text-yellow-900 border-yellow-300',
  low: 'bg-blue-100 text-blue-900 border-blue-300',
};

const STATUS_COLORS: Record<string, string> = {
  open: 'bg-slate-100 text-slate-800',
  acknowledged: 'bg-amber-100 text-amber-900',
  escalated: 'bg-rose-100 text-rose-900',
  resolved: 'bg-emerald-100 text-emerald-900',
};

export default function AdminAlertsPage() {
  const { authedApi } = useAuth();
  const { locale } = useLocale();
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [selected, setSelected] = useState<Alert | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState('');

  // Filters
  const [filterSeverity, setFilterSeverity] = useState<string>('');
  const [filterStatus, setFilterStatus] = useState<string>('');
  const [filterArea, setFilterArea] = useState<string>('');
  const [filterType, setFilterType] = useState<string>('');
  const [prioritized, setPrioritized] = useState(true);

  const [actorRole, setActorRole] = useState<string>('field_officer');
  const [actorName, setActorName] = useState<string>('');
  const [noteText, setNoteText] = useState<string>('');
  const [transitionError, setTransitionError] = useState('');

  const refresh = () => {
    const params: Record<string, string> = { prioritized: prioritized ? 'true' : 'false', limit: '100' };
    if (filterSeverity) params.severity = filterSeverity;
    if (filterStatus) params.status = filterStatus;
    if (filterType) params.type = filterType;
    if (filterArea) params.area = filterArea;
    authedApi<Alert[]>(`/operations/alerts?${new URLSearchParams(params).toString()}`)
      .then(setAlerts)
      .catch(e => setError(e.message));
  };

  // Convenience: counts per type for the chip row
  const refreshCounts = async () => {
    try {
      const all = await authedApi<Alert[]>('/operations/alerts?limit=500');
      setAnomalyCount(all.filter(a => a.type === 'anomaly').length);
      setLiquidityCount(all.filter(a => a.type === 'liquidity').length);
    } catch {}
  };

  const [anomalyCount, setAnomalyCount] = useState(0);
  const [liquidityCount, setLiquidityCount] = useState(0);

  useEffect(() => { refresh(); refreshCounts(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [filterSeverity, filterStatus, filterArea, filterType, prioritized]);

  const areaOptions = useMemo(() => {
    return [...new Set(alerts.map(a => a.agent_area).filter(Boolean))] as string[];
  }, [alerts]);

  const openDetail = async (a: Alert) => {
    setSelected(a);
    setHistory([]);
    setTransitionError('');
    setNoteText('');
    setLoadingDetail(true);
    try {
      const [, hist] = await Promise.all([
        authedApi(`/operations/alerts/${a.id}`),
        authedApi<{ alert: Alert; history: HistoryEntry[] }>(`/operations/alerts/${a.id}/history`),
      ]);
      setSelected(hist.alert);
      setHistory(hist.history);
    } catch (e: any) {
      setTransitionError(e.message);
    } finally {
      setLoadingDetail(false);
    }
  };

  const closeDetail = () => {
    setSelected(null);
    setHistory([]);
    setTransitionError('');
  };

  const performTransition = async (next: string) => {
    if (!selected) return;
    setTransitionError('');
    try {
      await authedApi(`/operations/alerts/${selected.id}`, {
        method: 'PUT',
        body: JSON.stringify({ status: next, note: noteText, actor_role: actorRole, actor_name: actorName }),
      });
      // refresh detail
      const hist = await authedApi<{ alert: Alert; history: HistoryEntry[] }>(`/operations/alerts/${selected.id}/history`);
      setSelected(hist.alert);
      setHistory(hist.history);
      setNoteText('');
      refresh();
    } catch (e: any) {
      setTransitionError(e.message);
    }
  };

  const runScan = async () => {
    try {
      await authedApi('/operations/alerts/scan', { method: 'POST' });
      refresh();
    } catch (e: any) {
      setError(e.message);
    }
  };

  if (error) {
    return <div className="text-red-600 p-6">Error: {error}</div>;
  }

  const evidence = (a: Alert) => {
    if (!a.evidence_json) return null;
    try { return JSON.parse(a.evidence_json); } catch { return null; }
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold">Alerts &amp; Coordination</h1>
          <p className="text-sm text-zinc-500">Filter, prioritise, and route alerts to the right stakeholder. All state changes are audited.</p>
        </div>
        <button onClick={runScan} className="text-sm bg-indigo-600 text-white px-4 py-2 rounded-lg hover:bg-indigo-700">
          Run scan
        </button>
      </div>

      {/* Filters */}
      <div className="bg-white border rounded-xl p-4 shadow-sm mb-6 flex flex-wrap gap-3 items-end">
        <label className="text-xs font-medium text-zinc-600">
          Severity
          <select className="block mt-1 border rounded px-2 py-1.5 text-sm" value={filterSeverity} onChange={e => setFilterSeverity(e.target.value)}>
            <option value="">All</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label className="text-xs font-medium text-zinc-600">
          Status
          <select className="block mt-1 border rounded px-2 py-1.5 text-sm" value={filterStatus} onChange={e => setFilterStatus(e.target.value)}>
            <option value="">All</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="escalated">Escalated</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>
        <label className="text-xs font-medium text-zinc-600">
          Type
          <select className="block mt-1 border rounded px-2 py-1.5 text-sm" value={filterType} onChange={e => setFilterType(e.target.value)}>
            <option value="">All</option>
            <option value="liquidity">Liquidity</option>
            <option value="anomaly">Anomaly / Data</option>
          </select>
        </label>
        <label className="text-xs font-medium text-zinc-600">
          Area
          <select className="block mt-1 border rounded px-2 py-1.5 text-sm" value={filterArea} onChange={e => setFilterArea(e.target.value)}>
            <option value="">All</option>
            {areaOptions.map(a => <option key={a!} value={a!}>{a}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm font-medium text-zinc-700 ml-auto">
          <input type="checkbox" checked={prioritized} onChange={e => setPrioritized(e.target.checked)} className="rounded" />
          Sort by priority
        </label>
      </div>

      {/* Quick chips for the two alert sources — pure-math anomaly vs liquidity */}
      <div className="flex flex-wrap gap-2 mb-4">
        <button
          onClick={() => setFilterType(filterType === 'anomaly' ? '' : 'anomaly')}
          className={`text-xs px-3 py-1.5 rounded-full border ${
            filterType === 'anomaly'
              ? 'bg-purple-100 border-purple-300 text-purple-800 font-medium'
              : 'bg-white border-zinc-200 text-zinc-600 hover:bg-zinc-50'
          }`}
        >
          Anomaly (rule-based) · {anomalyCount}
        </button>
        <button
          onClick={() => setFilterType(filterType === 'liquidity' ? '' : 'liquidity')}
          className={`text-xs px-3 py-1.5 rounded-full border ${
            filterType === 'liquidity'
              ? 'bg-blue-100 border-blue-300 text-blue-800 font-medium'
              : 'bg-white border-zinc-200 text-zinc-600 hover:bg-zinc-50'
          }`}
        >
          Liquidity · {liquidityCount}
        </button>
      </div>

      {/* Alert list */}
      <div className="space-y-3">
        {alerts.length === 0 && <p className="text-sm text-zinc-400">No alerts match the current filters.</p>}
        {alerts.map(a => {
          const ev = evidence(a);
          return (
            <button
              key={a.id}
              onClick={() => openDetail(a)}
              className={`w-full text-left bg-white border rounded-xl p-4 shadow-sm hover:shadow-md transition-shadow border-l-4 ${SEVERITY_COLORS[a.severity]?.split(' ').pop() || ''}`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-xs font-semibold uppercase rounded px-2 py-0.5 border ${SEVERITY_COLORS[a.severity]}`}>{a.severity}</span>
                    <span className={`text-xs rounded px-2 py-0.5 ${STATUS_COLORS[a.status]}`}>{a.status}</span>
                    <span className="text-xs text-zinc-500">{a.type}{a.provider_display_name ? ` · ${a.provider_display_name}` : ''}</span>
                    <span className="text-xs text-zinc-400">·</span>
                    <span className="text-xs text-zinc-600">{a.agent_name}{a.agent_area ? ` (${a.agent_area})` : ''}</span>
                  </div>
                  <p className="text-sm mt-2">{pickExplanation(a, locale) || a.recommended_action}</p>
                  {ev && (
                    <p className="text-xs text-zinc-400 mt-1">
                      Evidence: {Object.entries(ev).map(([k, v]) => `${k}=${v}`).join(', ')}
                    </p>
                  )}
                </div>
                <div className="text-right shrink-0">
                  <div className="text-xs text-zinc-400">{a.created_at?.slice(0, 19).replace('T', ' ')}</div>
                  <div className="text-xs text-zinc-500 mt-1">priority <span className="font-mono font-semibold">{a.priority}</span></div>
                </div>
              </div>
            </button>
          );
        })}
      </div>

      {/* Detail modal */}
      {selected && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={closeDetail}>
          <div className="bg-white rounded-2xl shadow-xl max-w-3xl w-full max-h-[90vh] overflow-auto" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b flex items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 flex-wrap mb-1">
                  <span className={`text-xs font-semibold uppercase rounded px-2 py-0.5 border ${SEVERITY_COLORS[selected.severity]}`}>{selected.severity}</span>
                  <span className={`text-xs rounded px-2 py-0.5 ${STATUS_COLORS[selected.status]}`}>{selected.status}</span>
                  <span className="text-xs text-zinc-500">{selected.type}</span>
                  <span className="text-xs text-zinc-400">priority {selected.priority}</span>
                </div>
                <h2 className="text-lg font-bold">
                  {selected.agent_name}{selected.agent_area ? ` · ${selected.agent_area}` : ''}
                  {selected.provider_display_name ? ` · ${selected.provider_display_name}` : ''}
                </h2>
                <p className="text-xs text-zinc-400 mt-1">Created {selected.created_at?.slice(0, 19).replace('T', ' ')} · Updated {selected.updated_at?.slice(0, 19).replace('T', ' ')}</p>
              </div>
              <button onClick={closeDetail} className="text-zinc-400 hover:text-zinc-700 text-2xl leading-none">×</button>
            </div>

            <div className="p-6 space-y-5">
              {/* Bilingual explanation card */}
              <section>
                <h3 className="text-xs uppercase font-semibold text-zinc-500 mb-2">Explanation ({locale})</h3>
                <div className="bg-blue-50 border-l-4 border-blue-500 rounded-r-lg p-4 text-sm">
                  {loadingDetail ? 'Loading…' : pickExplanation(selected, locale) || selected.recommended_action}
                </div>
              </section>

              {/* Evidence */}
              {evidence(selected) && (
                <section>
                  <h3 className="text-xs uppercase font-semibold text-zinc-500 mb-2">Evidence</h3>
                  <pre className="bg-zinc-50 rounded-lg p-3 text-xs overflow-auto max-h-40">
                    {JSON.stringify(evidence(selected), null, 2)}
                  </pre>
                </section>
              )}

              {/* Recommended action */}
              {selected.recommended_action && (
                <section>
                  <h3 className="text-xs uppercase font-semibold text-zinc-500 mb-2">Recommended next step</h3>
                  <p className="text-sm bg-amber-50 border-l-4 border-amber-400 rounded-r-lg p-3">{selected.recommended_action}</p>
                </section>
              )}

              {/* State machine */}
              <section>
                <h3 className="text-xs uppercase font-semibold text-zinc-500 mb-2">Coordination workflow</h3>
                <div className="grid grid-cols-2 gap-3 mb-3">
                  <label className="text-xs text-zinc-600">
                    Acting as
                    <select className="block w-full mt-1 border rounded px-2 py-1.5 text-sm" value={actorRole} onChange={e => setActorRole(e.target.value)}>
                      <option value="field_officer">Field officer</option>
                      <option value="area_manager">Area manager</option>
                      <option value="central_ops">Central ops</option>
                      <option value="risk_analyst">Risk analyst</option>
                      <option value="admin">Admin</option>
                    </select>
                  </label>
                  <label className="text-xs text-zinc-600">
                    Your name
                    <input className="block w-full mt-1 border rounded px-2 py-1.5 text-sm" placeholder="e.g. Fatima Begum" value={actorName} onChange={e => setActorName(e.target.value)} />
                  </label>
                </div>
                <textarea
                  className="w-full border rounded px-2 py-1.5 text-sm mb-2"
                  placeholder="Optional note (e.g. 'called agent, awaiting refill')"
                  rows={2}
                  value={noteText}
                  onChange={e => setNoteText(e.target.value)}
                />
                <div className="flex flex-wrap gap-2">
                  {(VALID_TRANSITIONS[selected.status] || []).map(next => (
                    <button
                      key={next}
                      onClick={() => performTransition(next)}
                      className="text-sm bg-blue-600 text-white px-3 py-1.5 rounded hover:bg-blue-700"
                    >
                      Mark as {next}
                    </button>
                  ))}
                  {(VALID_TRANSITIONS[selected.status] || []).length === 0 && (
                    <span className="text-xs text-zinc-400">No transitions available from this status.</span>
                  )}
                </div>
                {transitionError && <p className="text-sm text-red-600 mt-2">{transitionError}</p>}
              </section>

              {/* History */}
              <section>
                <h3 className="text-xs uppercase font-semibold text-zinc-500 mb-2">Audit history</h3>
                {history.length === 0 ? (
                  <p className="text-xs text-zinc-400">No history yet.</p>
                ) : (
                  <ol className="border-l-2 border-zinc-200 pl-4 space-y-3">
                    {history.map(h => (
                      <li key={h.id} className="text-xs">
                        <div className="flex items-center gap-2">
                          <span className="inline-block w-2 h-2 rounded-full bg-blue-500" />
                          <span className="font-mono text-zinc-500">{h.created_at?.slice(0, 19).replace('T', ' ')}</span>
                          <span className="font-medium">{h.action}</span>
                        </div>
                        {h.actor_name && <div className="ml-4 text-zinc-600">{h.actor_role} · {h.actor_name}</div>}
                        {h.note && <div className="ml-4 italic text-zinc-500">&ldquo;{h.note}&rdquo;</div>}
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}