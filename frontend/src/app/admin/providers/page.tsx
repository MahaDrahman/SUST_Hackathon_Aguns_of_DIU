'use client';

/**
 * /admin/providers — provider card grid.
 *
 * Replaces the previously-404 sidebar link. Each card shows the
 * provider's display name, total e-money across all agents, open
 * alerts against it (from ai_provider), and a tiny sparkline of
 * recent activity (tx volume per provider over the last 24h).
 *
 * Reuses chart-utils for the inline SVG sparkline.
 */

import { useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';
import { effectiveAlertType } from '@/lib/effective-type';
import { AnomalyBadge } from '@/components/anomaly-badge';
import { linePath, PALETTE } from '@/lib/chart-utils';

interface Provider { id: number; name: string; display_name: string; }
interface Tx { id: number; provider_id: number; created_at: string; amount: number; type: string; }
interface Alert { id: number; provider_id: number | null; status: string; ai_type?: string | null; type: string; severity: string; }

export default function ProvidersPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [txs, setTxs] = useState<Tx[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    Promise.all([
      api.providers.list(),
      api.transactions.list({ limit: '1000' }),
      api.alerts.list(),
    ] as const)
      .then(([p, t, a]) => {
        setProviders(p as Provider[]);
        setTxs(t as Tx[]);
        setAlerts(a as Alert[]);
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  // Per-provider aggregation, computed once.
  const stats = useMemo(() => buildStats(providers, txs, alerts), [providers, txs, alerts]);

  if (loading) return <div className="text-zinc-400">Loading providers…</div>;
  if (error) return <div className="text-red-600">Error: {error}</div>;

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Providers</h1>
      <p className="text-sm text-zinc-500 mb-6">One card per provider. Open alerts count includes any alert whose `ai_provider` (or `provider_id` for liquidity rows) matches.</p>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {providers.map(p => {
          const s = stats[p.id];
          return (
            <div key={p.id} className="bg-white border rounded-xl p-5 shadow-sm flex flex-col gap-3">
              <div className="flex items-baseline justify-between">
                <h2 className="font-semibold text-zinc-900">{p.display_name}</h2>
                <span className="text-xs text-zinc-400 font-mono">{p.name}</span>
              </div>
              <div className="grid grid-cols-2 gap-3 text-sm">
                <Mini label="Total e-money" value={`${s.totalEmoney.toLocaleString(undefined, { maximumFractionDigits: 0 })} ৳`} />
                <Mini label="Open alerts" value={String(s.openAlerts)} tone={s.openAlerts > 0 ? 'amber' : undefined} />
                <Mini label="Tx (last 24h)" value={String(s.tx24h)} />
                <Mini label="Tx (last 1h)" value={String(s.tx1h)} />
              </div>
              <Sparkline values={s.hourly} />
              <div className="text-xs text-zinc-500">
                Top detector: {s.topDetector ? <AnomalyBadge type={s.topDetector} /> : <span className="text-zinc-400">none</span>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Mini({ label, value, tone }: { label: string; value: string; tone?: 'amber' | 'red' }) {
  const toneClass = tone === 'amber' ? 'text-amber-600' : tone === 'red' ? 'text-red-600' : 'text-zinc-900';
  return (
    <div>
      <div className="text-[11px] text-zinc-500 uppercase tracking-wide">{label}</div>
      <div className={`font-semibold tabular-nums ${toneClass}`}>{value}</div>
    </div>
  );
}

interface ProviderStats {
  totalEmoney: number;
  openAlerts: number;
  tx24h: number;
  tx1h: number;
  hourly: number[];
  topDetector: string | null;
}

function buildStats(providers: Provider[], txs: Tx[], alerts: Alert[]): Record<number, ProviderStats> {
  const out: Record<number, ProviderStats> = {};
  for (const p of providers) {
    // Build 24 hourly buckets ending at most-recent tx's hour.
    const myTx = txs.filter(t => t.provider_id === p.id);
    const myAlerts = alerts.filter(a => a.provider_id === p.id || (a as any).ai_provider === p.name);
    const openAlerts = myAlerts.filter(a => a.status === 'open').length;

    const buckets = new Array(24).fill(0);
    if (myTx.length > 0) {
      const mostRecent = new Date(myTx.reduce((m, t) => Math.max(m, new Date(t.created_at).getTime()), 0));
      mostRecent.setMinutes(0, 0, 0);
      const startMs = mostRecent.getTime() - 23 * 3600 * 1000;
      for (const t of myTx) {
        const ts = new Date(t.created_at).getTime();
        const idx = Math.floor((ts - startMs) / 3600 / 1000);
        if (idx >= 0 && idx < 24) buckets[idx] += 1;
      }
    }

    // Top detector: most-common ai_type among this provider's alerts.
    const counts: Record<string, number> = {};
    for (const a of myAlerts) {
      const t = effectiveAlertType(a);
      counts[t] = (counts[t] ?? 0) + 1;
    }
    const topDetector = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;

    // e-money is not aggregated server-side, so we estimate from tx amount deltas
    // (cash_in - cash_out). This is an approximation but matches what the AI uses.
    let emoney = 0;
    for (const t of myTx) {
      emoney += t.type === 'cash_in' ? t.amount : -t.amount;
    }

    out[p.id] = {
      totalEmoney: emoney,
      openAlerts,
      tx24h: buckets.reduce((s, v) => s + v, 0),
      tx1h: buckets[buckets.length - 1] ?? 0,
      hourly: buckets,
      topDetector,
    };
  }
  return out;
}

function Sparkline({ values }: { values: number[] }) {
  const w = 240;
  const h = 40;
  const max = Math.max(1, ...values);
  const xStep = (w - 4) / Math.max(1, values.length - 1);
  const points: Array<[number, number]> = values.map((v, i) => [2 + i * xStep, h - 2 - (v / max) * (h - 4)]);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-10">
      <path d={linePath(points)} fill="none" stroke={PALETTE.blue} strokeWidth={1.5} />
    </svg>
  );
}