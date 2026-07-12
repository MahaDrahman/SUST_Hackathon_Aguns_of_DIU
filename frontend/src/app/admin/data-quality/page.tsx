'use client';

/**
 * /admin/data-quality — surfaces the AI's /data-quality output:
 *   1. Feed freshness per provider (FRESH / STALE / UNKNOWN ages)
 *   2. Balance conflicts (reported vs expected)
 *   3. Top banner when recommended_confidence_cap === LOW
 *
 * Renders a top banner when the AI flags data as too stale / too
 * conflicting to trust. The contents page on /admin/metrics page
 * also notes degraded data quality — this page is the dedicated one.
 */

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

interface FreshnessItem {
  provider: string;
  last_event_at?: string | null;
  age_minutes?: number | null;
  status?: 'fresh' | 'stale' | 'unknown' | string;
}
interface ConflictItem {
  agent_id?: number;
  provider_id?: number;
  provider_name?: string;
  expected?: number;
  reported?: number;
  diff_pct?: number;
}
interface DataQualityResponse {
  freshness?: FreshnessItem[];
  conflicts?: ConflictItem[];
  recommended_confidence_cap?: 'LOW' | 'NORMAL' | 'HIGH' | string;
  ai_down?: boolean;
}

export default function DataQualityPage() {
  const [data, setData] = useState<DataQualityResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const refresh = () => {
    setLoading(true);
    api.dataQuality()
      .then(d => setData(d as DataQualityResponse))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(refresh, []);

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Data quality</h1>
      <p className="text-sm text-zinc-500 mb-6">How fresh is each provider's feed, and where do reported balances disagree with the AI's expected totals?</p>

      {data?.recommended_confidence_cap === 'LOW' && (
        <div className="bg-amber-50 border border-amber-300 text-amber-900 rounded-xl p-4 mb-6 text-sm">
          <strong className="font-semibold">Low-confidence:</strong> all AI outputs should be reviewed with extra caution.
          Either a feed is stale or balance conflicts exceed thresholds — see the panels below for detail.
        </div>
      )}

      {data?.ai_down && (
        <div className="bg-red-50 border border-red-300 text-red-900 rounded-xl p-4 mb-6 text-sm">
          AI service is degraded — data quality endpoint not available. Showing last known values when available; refresh when the AI recovers.
        </div>
      )}

      {error && !loading && (
        <div className="bg-amber-50 border border-amber-200 text-amber-900 rounded-xl p-4 mb-6 text-sm">{error}</div>
      )}

      {loading && <div className="text-zinc-400">Loading data quality…</div>}

      {data && (
        <div className="space-y-6">

          {/* Freshness */}
          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="font-semibold">Feed freshness</h2>
              <button onClick={refresh} className="text-xs text-blue-600 hover:underline">Refresh</button>
            </div>
            {!data.freshness || data.freshness.length === 0 ? (
              <p className="text-sm text-zinc-400">No feed-freshness data from the AI yet.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="text-xs text-zinc-500 uppercase tracking-wide">
                  <tr>
                    <th className="text-left py-1.5">Provider</th>
                    <th className="text-left py-1.5">Last event</th>
                    <th className="text-left py-1.5">Age</th>
                    <th className="text-left py-1.5">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.freshness.map(f => {
                    const status = (f.status ?? 'unknown').toString().toLowerCase();
                    const tone = status === 'fresh' ? 'green' : status === 'stale' ? 'red' : 'zinc';
                    return (
                      <tr key={f.provider} className="border-t border-zinc-100">
                        <td className="py-1.5 font-medium">{f.provider}</td>
                        <td className="py-1.5 tabular-nums text-zinc-700">{f.last_event_at ? new Date(f.last_event_at).toLocaleString() : '—'}</td>
                        <td className="py-1.5 tabular-nums text-zinc-700">{f.age_minutes == null ? '—' : `${f.age_minutes.toFixed(1)} min`}</td>
                        <td className="py-1.5">
                          <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                            tone === 'green' ? 'bg-green-100 text-green-700' :
                            tone === 'red' ? 'bg-red-100 text-red-700' :
                            'bg-zinc-100 text-zinc-600'
                          }`}>{status}</span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          {/* Conflicts */}
          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <h2 className="font-semibold mb-3">Balance conflicts</h2>
            {!data.conflicts || data.conflicts.length === 0 ? (
              <p className="text-sm text-zinc-400">No balance conflicts. AI expectations match reported balances.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="text-xs text-zinc-500 uppercase tracking-wide">
                  <tr>
                    <th className="text-left py-1.5">Agent</th>
                    <th className="text-left py-1.5">Provider</th>
                    <th className="text-right py-1.5">Expected</th>
                    <th className="text-right py-1.5">Reported</th>
                    <th className="text-right py-1.5">Diff %</th>
                  </tr>
                </thead>
                <tbody>
                  {data.conflicts.map((c, i) => (
                    <tr key={i} className="border-t border-zinc-100">
                      <td className="py-1.5 tabular-nums">{c.agent_id ?? '—'}</td>
                      <td className="py-1.5">{c.provider_name ?? c.provider_id ?? '—'}</td>
                      <td className="py-1.5 text-right tabular-nums">{c.expected?.toLocaleString() ?? '—'}</td>
                      <td className="py-1.5 text-right tabular-nums">{c.reported?.toLocaleString() ?? '—'}</td>
                      <td className="py-1.5 text-right tabular-nums">
                        <span className={Math.abs(c.diff_pct ?? 0) > 10 ? 'text-red-600 font-semibold' : 'text-amber-600'}>
                          {c.diff_pct == null ? '—' : `${c.diff_pct.toFixed(1)}%`}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
