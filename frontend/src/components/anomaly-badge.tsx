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
  /**
   * The alert's `evidence_json` parsed as an object. The component
   * knows how to render every field:
   *   - ai_explanation_en / ai_explanation_bn → "Situation" section
   *     (shown together when both present, useful for non-BN-mode users
   *     to see the bilingual narrative the AI service emits)
   *   - ai_recommendation + ai_followup_action → "Recommended action" section
   *   - ai_evidence → "Evidence" section with a tree renderer for nested
   *     objects (so future detectors that emit rich evidence don't render
   *     as "[object Object]")
   *   - everything else is hidden (internal IDs like ai_anomaly_id,
   *     ai_threshold aren't useful to a human reviewer)
   *
   * For backwards compatibility, if `evidenceExtra` is a *bare* evidence
   * map (no ai_ prefix), it falls through to the legacy Evidence grid.
   */
  evidenceJson?: Record<string, unknown> | null;
  severity?: string;
  description?: string | null;
  recommendedAction?: string | null;
  /** Optional language override; falls back to the evidence's en string. */
  language?: 'en' | 'bn';
}

/**
 * Format any JS value for display in the Evidence section. Strings and
 * numbers are formatted normally; booleans become "yes"/"no"; arrays
 * show their length; objects render as a nested key/value tree.
 *
 * This is what prevents the "AI evidence: [object Object]" rendering
 * bug — before this helper, objects were coerced to the literal string
 * "[object Object]" via String(v).
 */
function formatValue(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === 'string') return v;
  if (Array.isArray(v)) return `${v.length} items`;
  if (typeof v === 'object') {
    try {
      return JSON.stringify(v);
    } catch {
      return '[unserializable]';
    }
  }
  return String(v);
}

/**
 * Recursive renderer for a nested evidence object. Renders one row per
 * top-level key; if a value is itself a plain object, its keys are
 * rendered as indented sub-rows so the structure stays readable.
 *
 * The current detector fleet mostly emits flat evidence, but several
 * new detectors (multi_account_linkage's shared_device_hash tree,
 * post_flag_churn's watched_account context, etc.) nest data — this
 * renderer is the contract for that.
 */
function EvidenceTree({ data, depth = 0 }: { data: Record<string, unknown>; depth?: number }) {
  const entries = Object.entries(data).filter(([k]) => k !== 'transactions');
  if (entries.length === 0) return null;
  return (
    <div className={`grid grid-cols-1 ${depth === 0 ? 'sm:grid-cols-2' : ''} gap-x-4 gap-y-1 text-xs`}>
      {entries.map(([k, v]) => {
        const label = evidenceLabel(k);
        if (v && typeof v === 'object' && !Array.isArray(v)) {
          // Nested object → render label + indented sub-tree.
          const subEntries = Object.entries(v as Record<string, unknown>);
          if (subEntries.length === 0) return null;
          return (
            <div key={k} className="col-span-1 sm:col-span-2">
              <div className="text-zinc-500 mt-1">{label}</div>
              <div className="ml-3 border-l border-zinc-200 pl-2 mt-0.5">
                <EvidenceTree data={v as Record<string, unknown>} depth={depth + 1} />
              </div>
            </div>
          );
        }
        return (
          <div key={k} className="flex justify-between gap-2">
            <span className="text-zinc-500">{label}</span>
            <span className="font-mono text-zinc-800 truncate max-w-[14rem]" title={formatValue(v)}>
              {formatValue(v)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/**
 * Known internal fields on evidence_json that should NOT be rendered
 * in the human-facing "Evidence" grid (they're for tooling / audit).
 */
const INTERNAL_EVIDENCE_KEYS = new Set([
  'ai_anomaly_id',
  'ai_type',
  'ai_score',
  'ai_threshold',
  'ai_provider',
  'transactions',
]);

export function AnomalyDetailPanel({
  type,
  evidenceJson,
  severity,
  description,
  recommendedAction,
  language,
}: DetailPanelProps) {
  const meta = anomalyMeta(type);

  // Pull out the three pieces of rich content we want to surface above
  // the raw evidence grid. If the caller passes a *bare* evidence map
  // (no ai_ prefix — legacy paths), the section header is skipped and
  // the data renders directly into the Evidence section.
  const isStructured = !!evidenceJson && Object.keys(evidenceJson).some(k => k.startsWith('ai_'));
  const explanationEn = isStructured ? (evidenceJson?.ai_explanation_en as string | undefined) : undefined;
  const explanationBn = isStructured ? (evidenceJson?.ai_explanation_bn as string | undefined) : undefined;
  const aiRecommendation = isStructured ? (evidenceJson?.ai_recommendation as string | undefined) : undefined;
  const aiFollowup = isStructured ? (evidenceJson?.ai_followup_action as string | undefined) : undefined;
  const rawEvidence = (evidenceJson?.ai_evidence ?? (isStructured ? null : evidenceJson)) as Record<string, unknown> | null | undefined;
  const filteredEvidence = rawEvidence
    ? Object.fromEntries(Object.entries(rawEvidence).filter(([k]) => !INTERNAL_EVIDENCE_KEYS.has(k)))
    : null;

  // When the caller passes a language hint (from LocaleProvider), only
  // show that narrative. When no hint is passed, default to the legacy
  // "stacked EN+BN" rendering so non-locale consumers keep working.
  // Fallback chain: requested language → the other one → first available.
  const chosenExplanation =
    language === 'bn'
      ? (explanationBn ?? explanationEn)
      : language === 'en'
      ? (explanationEn ?? explanationBn)
      : explanationEn ?? explanationBn;

  // Bengali-script label helpers — the AI emits followup labels as
  // nested { en, bn } objects inside ai_followup_action. Unwrap them
  // so the Recommended-action card reads in the active language.
  const unwrapBilingual = (v: unknown): string | undefined => {
    if (!v) return undefined;
    if (typeof v === 'string') return v;
    if (typeof v === 'object') {
      const obj = v as Record<string, unknown>;
      if (language === 'bn') {
        const bn = (obj.bn ?? obj.en) as unknown;
        if (typeof bn === 'string') return bn;
      } else {
        const en = (obj.en ?? obj.bn) as unknown;
        if (typeof en === 'string') return en;
      }
      // Last resort: any string field
      for (const val of Object.values(obj)) {
        if (typeof val === 'string') return val;
      }
    }
    return undefined;
  };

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
            {language && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-zinc-100 text-zinc-500 uppercase tracking-wide">
                {language}
              </span>
            )}
          </div>
          <p className="text-sm text-zinc-700 mt-1">{description ?? meta.description}</p>

          {/* Situation — AI's bilingual narrative. When a language is
              explicitly selected, render ONLY that language. When
              neither is selected (legacy path), render both stacked so
              reviewers can cross-check. */}
          {chosenExplanation && (
            <div className="mt-3">
              <div className="text-xs font-medium text-zinc-500 uppercase mb-1">Situation</div>
              <p
                className="text-sm text-zinc-900 leading-snug"
                lang={language === 'bn' ? 'bn' : 'en'}
              >
                {chosenExplanation}
              </p>
            </div>
          )}

          {/* Recommended action — separates the AI's recommendation label
              (what it thinks should happen) from the followup action key
              (what workflow to invoke in the operations console). */}
          {(aiRecommendation || aiFollowup || recommendedAction) && (
            <div className="mt-3">
              <div className="text-xs font-medium text-zinc-500 uppercase mb-1">Recommended action</div>
              {(() => {
                // Try the bilingual-aware unwrap first; the AI emits
                // followup labels as { en, bn } objects.
                const label = unwrapBilingual(aiRecommendation) ?? recommendedAction;
                if (!label) return null;
                return (
                  <p
                    className="text-sm text-zinc-900 leading-snug"
                    lang={language === 'bn' ? 'bn' : 'en'}
                  >
                    {label}
                  </p>
                );
              })()}
              {(aiFollowup) && (
                <p className="text-xs text-zinc-500 mt-1">
                  AI recommendation: <span className="font-mono">{unwrapBilingual(aiRecommendation) ?? '—'}</span>
                  {aiFollowup && (
                    <>
                      {' · '}
                      workflow: <span className="font-mono">{unwrapBilingual(aiFollowup) ?? '—'}</span>
                    </>
                  )}
                </p>
              )}
            </div>
          )}

          {/* Evidence — the per-detector evidence bag (a_evidence inside
              evidence_json). Renders nested objects as a tree so future
              detectors don't fall back to "[object Object]". */}
          {filteredEvidence && Object.keys(filteredEvidence).length > 0 && (
            <div className="mt-3">
              <div className="text-xs font-medium text-zinc-500 uppercase mb-1">Evidence</div>
              <EvidenceTree data={filteredEvidence} />
            </div>
          )}

          {/* Fallback: no explanation + no evidence_json (e.g. liquidity
              alerts). Show whatever the caller passed via
              recommendedAction, already covered above. */}
        </div>
      </div>
    </div>
  );
}

/** Convenience export so consumers don't have to import the type twice. */
export type { AnomalyType };
