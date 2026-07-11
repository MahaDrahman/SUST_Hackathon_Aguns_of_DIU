'use client';

/**
 * /admin/calibration — Phase-7 auto-tuning dashboard.
 *
 * Reads the AI service's trailing-30-day per-detector outcome stats and
 * the multipliers the tuner is currently applying. Pure display; the
 * tuner mutates state server-side, this page just visualises it.
 *
 * Three sections:
 *  1. Header banner — auto_tuning_active flag + last recompute timestamp.
 *  2. Per-detector panel — outcome stats (confirmed / false_positive /
 *     inconclusive), precision@10, multiplier gauge (0.5× — 2.0×).
 *  3. Footer note — explains the math in plain language so the operator
 *     understands *why* a multiplier moved without reading the spec.
 */

import { useEffect, useState } from 'react';
import { useAuth } from '@/lib/auth-context';
import { ANOMALY_TYPE_ORDER, anomalyMeta } from '@/lib/anomaly-types';

interface DetectorOutcomes {
  detector: string;
  confirmed: number;
  false_positive: number;
  inconclusive: number;
  total: number;
  precision_at_10: number | null;
  multiplier: number;
}

interface AutoCalibrationResponse {
  outcomes_30d: DetectorOutcomes[];
  active_thresholds: Record<string, number>;
  last_recomputed_at: string | null;
  auto_tuning_active: boolean;
  total_outcomes: number;
}

const MULT_MIN = 0.5;
const MULT_MAX = 2.0;

export default function AdminCalibrationPage() {
  const { authedApi } = useAuth();
  const [data, setData] = useState<AutoCalibrationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    authedApi<AutoCalibrationResponse>('/operations/calibration')
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, [authedApi]);

  if (loading) {
    return <div className="text-zinc-400 text-sm">Loading calibration stats…</div>;
  }
  if (error) {
    return (
      <div className="bg-red-50 border-l-4 border-red-500 text-red-800 p-3 rounded text-sm">
        {error}
      </div>
    );
  }
  if (!data) return null;

  return (
    <div>
      <h1 className="text-2xl font-bold mb-2">Detector calibration</h1>
      <p className="text-sm text-zinc-500 mb-6">
        Auto-tuning from analyst outcomes. Each detector's threshold multiplier adjusts
        based on the trailing 30 days of confirmed / false-positive / inconclusive decisions
        recorded in the audit log.
      </p>

      {/* Header banner */}
      <div
        className={`p-4 rounded-xl mb-6 border ${
          data.auto_tuning_active
            ? 'bg-green-50 border-green-300'
            : 'bg-yellow-50 border-yellow-300'
        }`}
      >
        <div className="flex items-center gap-3">
          <span
            className={`text-xs font-bold uppercase px-2 py-1 rounded-full ${
              data.auto_tuning_active
                ? 'bg-green-600 text-white'
                : 'bg-yellow-500 text-white'
            }`}
          >
            {data.auto_tuning_active ? 'Auto-tuning active' : 'Auto-tuning inactive'}
          </span>
          <span className="text-sm text-zinc-700">
            {data.total_outcomes} outcomes recorded in the last 30 days
            {data.last_recomputed_at && (
              <>
                {' · '}
                Last recompute:{' '}
                <span className="font-mono">
                  {new Date(data.last_recomputed_at).toLocaleString()}
                </span>
              </>
            )}
          </span>
        </div>
        {!data.auto_tuning_active && (
          <p className="text-xs text-zinc-600 mt-2">
            Auto-tuning stays inactive until at least one detector has ≥10 outcomes AND
            at least one multiplier has drifted from 1.0×. Mark some alerts as confirmed
            or false-positive on the alerts page to seed the signal.
          </p>
        )}
      </div>

      {/* Per-detector panels — one row per detector type, sorted by
          the canonical anomaly-type ordering so the table is stable. */}
      <div className="space-y-2">
        {ANOMALY_TYPE_ORDER.map(t => {
          const stats = data.outcomes_30d.find(o => o.detector === t);
          const multiplier = stats?.multiplier ?? data.active_thresholds[t] ?? 1.0;
          return (
            <DetectorRow
              key={t}
              type={t}
              stats={stats}
              multiplier={multiplier}
            />
          );
        })}
      </div>

      {/* Footer note */}
      <div className="mt-8 text-xs text-zinc-500 leading-relaxed bg-white border rounded-xl p-4">
        <strong className="block mb-1">How the math works</strong>
        Each detector is tuned independently. After every 20 outcomes the tuner recomputes
        a multiplier from the trailing 30-day precision:
        <ul className="list-disc ml-5 mt-1 space-y-0.5">
          <li>
            <strong>precision &lt; 10%</strong> (noisy — mostly false positives) → multiply
            threshold by <strong>1.2</strong> (cap 2.0×). Tells the detector to be more
            selective.
          </li>
          <li>
            <strong>precision &gt; 40% AND ≥5 confirmed</strong> (too quiet) → multiply
            threshold by <strong>0.9</strong> (floor 0.5×). Lets the detector fire more
            often.
          </li>
          <li>
            Otherwise the multiplier is left alone — any drift here would just oscillate.
          </li>
        </ul>
        Minimum sample size: 10 outcomes per detector. Below that the signal is too noisy
        to act on.
      </div>
    </div>
  );
}

function DetectorRow({
  type,
  stats,
  multiplier,
}: {
  type: string;
  stats?: DetectorOutcomes;
  multiplier: number;
}) {
  const meta = anomalyMeta(type);
  const total = stats?.total ?? 0;
  const confirmed = stats?.confirmed ?? 0;
  const fp = stats?.false_positive ?? 0;
  const inconclusive = stats?.inconclusive ?? 0;
  const prec = stats?.precision_at_10 ?? null;
  const hasData = total > 0;

  // Bar segments — share of total outcomes for each category.
  const segConfirmed = hasData ? (confirmed / total) * 100 : 0;
  const segFP = hasData ? (fp / total) * 100 : 0;
  const segInc = hasData ? (inconclusive / total) * 100 : 0;

  // Multiplier gauge: 0.5× maps to 0%, 1.5× maps to 50%, 2.0× maps to 100%.
  const gaugePct = Math.max(0, Math.min(100, ((multiplier - MULT_MIN) / (MULT_MAX - MULT_MIN)) * 100));

  // Multiplier color: green at 1.0 (baseline), warmer when drifted.
  const drift = Math.abs(multiplier - 1.0);
  const multColor =
    drift < 0.01 ? 'text-zinc-700' : drift < 0.3 ? 'text-amber-600' : 'text-red-600';

  return (
    <div className="bg-white border rounded-xl p-4 shadow-sm">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <span aria-hidden>{meta.icon}</span>
          <span className="font-medium text-sm">{meta.label}</span>
          <span className="text-xs text-zinc-400 font-mono">{type}</span>
        </div>
        <div className={`font-mono font-semibold text-sm ${multColor}`}>
          ×{multiplier.toFixed(2)}
        </div>
      </div>

      {/* Multiplier gauge */}
      <div className="relative h-2 bg-zinc-100 rounded mb-3">
        {/* Centered marker at 1.0 */}
        <div
          className="absolute top-0 bottom-0 w-px bg-zinc-400"
          style={{ left: `${((1.0 - MULT_MIN) / (MULT_MAX - MULT_MIN)) * 100}%` }}
          title="Baseline 1.0×"
        />
        {/* Current multiplier position */}
        <div
          className="absolute top-0 bottom-0 w-1.5 rounded bg-blue-600"
          style={{ left: `${gaugePct}%`, transform: 'translateX(-50%)' }}
          title={`Current: ×${multiplier.toFixed(2)}`}
        />
      </div>

      {/* Outcome breakdown bar */}
      {hasData ? (
        <div className="flex h-4 rounded overflow-hidden border border-zinc-200 mb-2">
          <div
            className="bg-green-500 flex items-center justify-center text-[10px] text-white"
            style={{ width: `${segConfirmed}%` }}
            title={`${confirmed} confirmed`}
          >
            {segConfirmed > 12 ? confirmed : ''}
          </div>
          <div
            className="bg-zinc-400 flex items-center justify-center text-[10px] text-white"
            style={{ width: `${segFP}%` }}
            title={`${fp} false_positive`}
          >
            {segFP > 12 ? fp : ''}
          </div>
          <div
            className="bg-yellow-400 flex items-center justify-center text-[10px] text-zinc-900"
            style={{ width: `${segInc}%` }}
            title={`${inconclusive} inconclusive`}
          >
            {segInc > 12 ? inconclusive : ''}
          </div>
        </div>
      ) : (
        <div className="text-xs text-zinc-400 italic mb-2">No outcomes recorded yet</div>
      )}

      {/* Stats row */}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-600">
        <span>
          total <span className="font-mono">{total}</span>
        </span>
        <span className="text-green-700">
          ✓ confirmed <span className="font-mono">{confirmed}</span>
        </span>
        <span className="text-zinc-500">
          ✗ false_pos <span className="font-mono">{fp}</span>
        </span>
        <span className="text-yellow-700">
          ? inconclusive <span className="font-mono">{inconclusive}</span>
        </span>
        <span>
          precision@10{' '}
          <span className="font-mono">
            {prec === null ? '—' : (prec * 100).toFixed(0) + '%'}
          </span>
        </span>
      </div>
    </div>
  );
}