'use client';

/**
 * /admin/metrics — §12 evidence dashboard.
 *
 * Four panels fed by one endpoint (/operations/metrics):
 *   1. Alert volume by detector (sorted horizontal bars)
 *   2. False-positive rate per detector
 *   3. Explanation coverage (% with ai_explanation_en)
 *   4. API latency sample (p50 / p95 over last 1000 tx deltas)
 *
 * Designed to be safe to render with empty data (zeros + captions),
 * so the page degrades gracefully on a freshly-migrated database.
 *
 * Pure-SVG charts via lib/chart-utils. No chart library added.
 */

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth-context';
import { barChartLayout, fmtPct, fmtNumber, PALETTE, paletteColor } from '@/lib/chart-utils';
import { anomalyMeta } from '@/lib/anomaly-types';

interface MetricsData {
  detectorVolume: Array<{ type: string; count: number }>;
  falsePositiveRate: Array<{ type: string; total: number; false_positives: number; rate: number }>;
  explanationCoverage: { with_explanation: number; total: number; pct: number };
  latency: { sample_size: number; p50_ms: number | null; p95_ms: number | null; window_minutes: number };
  alertsByStatus: Record<string, number>;
  totals: { alerts: number; agents: number; transactions: number; providers: number };
}

export default function MetricsPage() {
  const { authedApi } = useAuth();
  const [data, setData] = useState<MetricsData | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api.metrics.get()
      .then(d => setData(d as MetricsData))
      .catch(e => setError(e.message ?? 'metrics unavailable'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div>
        <h1 className="text-2xl font-bold mb-2">System metrics</h1>
        <p className="text-sm text-zinc-500 mb-6">§12 evidence for the judges — every chart is computed from live backend state.</p>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {[0, 1, 2, 3].map(i => (
            <div key={i} className="bg-white border rounded-xl p-5 shadow-sm">
              <div className="h-4 w-32 rounded shimmer mb-3" />
              <div className="h-40 rounded shimmer" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div>
        <h1 className="text-2xl font-bold mb-2">System metrics</h1>
        <div className="bg-amber-50 border border-amber-200 text-amber-900 rounded-xl p-4 text-sm">
          Could not load metrics: {error || 'no data'}. If the backend is starting up, refresh in a few seconds.
        </div>
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">System metrics</h1>
      <p className="text-sm text-zinc-500 mb-6">
        §12 evidence for the judges — every chart is computed from live backend state.{' '}
        <span className="text-zinc-400">Snapshot: {data.totals.alerts} alerts · {data.totals.agents} agents · {data.totals.transactions.toLocaleString()} transactions · {data.totals.providers} providers</span>
      </p>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        <Stat label="Alerts" value={fmtNumber(data.totals.alerts)} />
        <Stat label="Open" value={fmtNumber(data.alertsByStatus.open ?? 0)} tone="amber" />
        <Stat label="Resolved" value={fmtNumber(data.alertsByStatus.resolved ?? 0)} tone="green" />
        <Stat label="Tx" value={fmtNumber(data.totals.transactions)} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">

        {/* Alert volume by detector */}
        <Panel title="Alert volume by detector" subtitle="Counts per ai_type, sorted">
          {data.detectorVolume.length === 0 ? (
            <Empty msg="No alerts yet" />
          ) : (
            <DetectorBarChart
              items={data.detectorVolume.map(v => ({
                label: anomalyMeta(v.type).shortLabel,
                raw: v.type,
                value: v.count,
                color: anomalyMeta(v.type).color.includes('red') ? PALETTE.red : anomalyMeta(v.type).color.includes('amber') ? PALETTE.amber : PALETTE.blue,
              }))}
            />
          )}
        </Panel>

        {/* False-positive rate per detector */}
        <Panel title="False-positive rate" subtitle="Per-detector, from resolve_* in alert_history">
          {data.falsePositiveRate.length === 0 ? (
            <Empty msg="No resolved alerts yet" />
          ) : (
            <div className="space-y-2">
              {data.falsePositiveRate.map(r => (
                <div key={r.type} className="flex items-center gap-3">
                  <span className="w-32 truncate text-xs text-zinc-700" title={r.type}>{anomalyMeta(r.type).shortLabel}</span>
                  <div className="flex-1 bg-zinc-100 rounded-full h-3 overflow-hidden">
                    <div
                      className="h-3 rounded-full"
                      style={{ width: `${Math.round(r.rate * 100)}%`, backgroundColor: PALETTE.red }}
                    />
                  </div>
                  <span className="w-24 text-right text-xs text-zinc-700 tabular-nums">
                    {fmtPct(r.rate, 0)} ({r.false_positives}/{r.total})
                  </span>
                </div>
              ))}
            </div>
          )}
        </Panel>

        {/* Explanation coverage */}
        <Panel title="Explanation coverage" subtitle="% alerts with non-empty ai_explanation_en">
          <div className="flex flex-col items-center justify-center py-4">
            <CircularProgress pct={data.explanationCoverage.pct} />
            <p className="text-sm text-zinc-600 mt-3 text-center">
              <span className="font-semibold text-zinc-900">{data.explanationCoverage.with_explanation}</span> of {data.explanationCoverage.total} alerts explain themselves
              in natural language. The remaining alerts are liquidity warnings
              and pre-migration rows (legacy coarse buckets).
            </p>
          </div>
        </Panel>

        {/* Latency */}
        <Panel title="API latency sample" subtitle="p50/p95 over last 1000 tx (gap between consecutive rows)">
          {data.latency.sample_size < 10 ? (
            <Empty msg={`Sample too small (n=${data.latency.sample_size}). Generate more transactions to populate.`} />
          ) : (
            <div className="grid grid-cols-2 gap-4 py-3">
              <Stat label="p50" value={data.latency.p50_ms == null ? '—' : `${fmtNumber(data.latency.p50_ms)} ms`} tone="green" />
              <Stat label="p95" value={data.latency.p95_ms == null ? '—' : `${fmtNumber(data.latency.p95_ms)} ms`} tone="amber" />
              <Stat label="Sample" value={`${data.latency.sample_size} rows`} />
              <Stat label="Window" value={`${data.latency.window_minutes} min`} />
            </div>
          )}
          <p className="text-xs text-zinc-400 mt-3">
            Note: this measures the gap between consecutive transactions.created_at
            timestamps. On a freshly-seeded dataset the deltas reflect the
            seed-write rate, not inter-write latency in production.
          </p>
        </Panel>

      </div>
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: 'amber' | 'green' }) {
  const toneClass = tone === 'amber' ? 'text-amber-600' : tone === 'green' ? 'text-green-700' : 'text-zinc-900';
  return (
    <div className="bg-white border rounded-xl p-4 shadow-sm">
      <div className="text-xs text-zinc-500 uppercase tracking-wide">{label}</div>
      <div className={`text-2xl font-bold tabular-nums ${toneClass}`}>{value}</div>
    </div>
  );
}

function Panel({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <div className="bg-white border rounded-xl p-5 shadow-sm">
      <div className="mb-4">
        <h2 className="font-semibold text-zinc-900">{title}</h2>
        {subtitle && <p className="text-xs text-zinc-500 mt-0.5">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

function Empty({ msg }: { msg: string }) {
  return (
    <div className="text-center py-6 text-sm text-zinc-400">{msg}</div>
  );
}

function CircularProgress({ pct }: { pct: number }) {
  // SVG ring: strokeDasharray controls the visible arc.
  const size = 120;
  const stroke = 14;
  const r = (size - stroke) / 2;
  const C = 2 * Math.PI * r;
  const visible = Math.max(0, Math.min(1, pct)) * C;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#e4e4e7" strokeWidth={stroke} />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke={PALETTE.blue}
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={`${visible} ${C}`}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
      />
      <text
        x={size / 2}
        y={size / 2}
        dominantBaseline="middle"
        textAnchor="middle"
        className="font-bold"
        fill="#18181b"
        fontSize="20"
      >
        {Math.round(pct * 100)}%
      </text>
    </svg>
  );
}

interface DetectorBarItem {
  label: string;
  raw: string;
  value: number;
  color: string;
}

function DetectorBarChart({ items }: { items: DetectorBarItem[] }) {
  // Sort by value desc, then render as horizontal bars with the
  // anomaly's semantic color. The bar width is percentage of the max.
  const sorted = [...items].sort((a, b) => b.value - a.value);
  const layout = barChartLayout(sorted.map(s => ({ label: s.label, value: s.value })));
  return (
    <div className="space-y-1.5">
      {sorted.map((it, i) => (
        <div key={it.raw} className="flex items-center gap-2 text-xs">
          <span className="w-32 truncate text-zinc-700" title={it.raw}>{it.label}</span>
          <div className="flex-1 bg-zinc-100 rounded h-3 overflow-hidden">
            <div
              className="h-3 rounded"
              style={{
                width: `${Math.max(2, layout.widths[i])}%`,
                backgroundColor: it.color ?? paletteColor(i),
              }}
            />
          </div>
          <span className="w-10 text-right tabular-nums text-zinc-700">{it.value}</span>
        </div>
      ))}
    </div>
  );
}
