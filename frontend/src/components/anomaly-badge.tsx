'use client';

/**
 * AnomalyBadge — small colored chip rendering a single anomaly type.
 * Used by the agent dashboard alert list, the admin dashboard's recent
 * alerts, and the new /admin/alerts full page.
 *
 * Variants:
 *   - "chip"   : compact pill with icon + short label (for filter rows)
 *   - "inline" : just "icon label" with a tooltip (for alert list rows)
 *   - "full"   : block with description, used in the detail panel
 *
 * Tooltip is implemented via the native title attribute so we don't need
 * a tooltip library.
 */

import {
  anomalyMeta,
  evidenceLabel,
  type AnomalyType,
} from '@/lib/anomaly-types';

interface ChipProps {
  type: string;
  count?: number;
  active?: boolean;
  onToggle?: () => void;
}

export function AnomalyChip({ type, count, active = true, onToggle }: ChipProps) {
  const meta = anomalyMeta(type);
  return (
    <button
      type="button"
      onClick={onToggle}
      title={meta.description}
      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs border transition-opacity ${
        meta.color
      } ${active ? '' : 'opacity-40 line-through'}`}
    >
      <span aria-hidden>{meta.icon}</span>
      <span className="font-medium">{meta.shortLabel}</span>
      {typeof count === 'number' && (
        <span className="ml-1 px-1.5 py-0.5 rounded-full bg-white/60 text-zinc-700 text-[10px] font-semibold">
          {count}
        </span>
      )}
    </button>
  );
}

interface InlineBadgeProps {
  type: string;
  className?: string;
}

export function AnomalyBadge({ type, className = '' }: InlineBadgeProps) {
  const meta = anomalyMeta(type);
  return (
    <span
      title={meta.description}
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium border ${meta.color} ${className}`}
    >
      <span aria-hidden>{meta.icon}</span>
      <span>{meta.label}</span>
    </span>
  );
}

interface DetailPanelProps {
  type: string;
  evidenceExtra?: Record<string, unknown> | null;
  severity?: string;
  description?: string | null;
  recommendedAction?: string | null;
}

export function AnomalyDetailPanel({
  type,
  evidenceExtra,
  severity,
  description,
  recommendedAction,
}: DetailPanelProps) {
  const meta = anomalyMeta(type);
  return (
    <div className={`p-4 rounded-lg border ${meta.rowBg} border-zinc-200`}>
      <div className="flex items-start gap-3">
        <span className="text-2xl" aria-hidden>
          {meta.icon}
        </span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="font-semibold text-zinc-900">{meta.label}</h3>
            {severity && (
              <span
                className={`text-xs px-2 py-0.5 rounded-full font-medium uppercase ${
                  severity === 'critical'
                    ? 'bg-red-600 text-white'
                    : severity === 'high'
                    ? 'bg-orange-500 text-white'
                    : severity === 'medium'
                    ? 'bg-yellow-400 text-zinc-900'
                    : 'bg-blue-500 text-white'
                }`}
              >
                {severity}
              </span>
            )}
            <span className="text-xs text-zinc-500">
              Owner: {meta.ownerRole.replace('_', ' ')}
            </span>
          </div>
          <p className="text-sm text-zinc-700 mt-1">{description ?? meta.description}</p>

          {evidenceExtra && Object.keys(evidenceExtra).length > 0 && (
            <div className="mt-3">
              <div className="text-xs font-medium text-zinc-500 uppercase mb-1">
                Evidence
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1 text-xs">
                {Object.entries(evidenceExtra).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2">
                    <span className="text-zinc-500">{evidenceLabel(k)}</span>
                    <span className="font-mono text-zinc-800 truncate max-w-[12rem]">
                      {typeof v === 'number'
                        ? Number.isInteger(v)
                          ? v
                          : v.toFixed(3)
                        : typeof v === 'boolean'
                        ? v
                          ? 'yes'
                          : 'no'
                        : Array.isArray(v)
                        ? v.length + ' items'
                        : String(v)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {recommendedAction && (
            <div className="mt-3 text-sm">
              <span className="font-medium text-zinc-700">Recommended: </span>
              <span className="text-zinc-900">{recommendedAction}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/** Convenience export so consumers don't have to import the type twice. */
export type { AnomalyType };
