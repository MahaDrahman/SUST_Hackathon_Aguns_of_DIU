/**
 * Anomaly type registry — single source of truth for how each AI anomaly
 * type is rendered in the UI.
 *
 * The backend uses these UPPER_SNAKE strings as Alert.type (and as
 * evidence_json.ai_type). The frontend was previously rendering them
 * raw ("VELOCITY_SPIKE") which leaked the implementation detail to
 * end users. This module maps every one of the 13 types to:
 *   - label        : long human form ("Counterparty concentration")
 *   - shortLabel   : short chip form ("Concentration")
 *   - color        : tailwind classes for chip + row tint
 *   - icon         : emoji (no icon library is installed in this project)
 *   - description  : one-sentence tooltip explaining what the signal is
 *   - ownerRole    : which staff role owns the review (risk_analyst etc.)
 *
 * Missing keys fall back to the raw enum string via the helper below,
 * so adding new anomaly types won't crash the UI; the new entry just
 * won't have a friendly label until it's added here.
 */

export type AnomalyType =
  // Core 8 (shipped previously)
  | 'VELOCITY_SPIKE'
  | 'REPEATED_AMOUNT'
  | 'CIRCULAR_ACTIVITY'
  | 'BALANCE_CONFLICT'
  | 'IMPLAUSIBLE_TRAVEL'
  | 'ABNORMAL_FAILURE_RATE'
  | 'FAN_IN_PATTERN'
  | 'RATIO_DRIFT'
  // Bangladesh-specific 5 (shipped in the detector expansion)
  | 'COUNTERPARTY_CONCENTRATION'
  | 'BEHAVIORAL_DISTANCE'
  | 'MULTI_ACCOUNT_LINKAGE'
  | 'GRAPH_COMMUNITY'
  | 'POST_FLAG_CHURN';

export interface AnomalyMeta {
  label: string;
  shortLabel: string;
  /** Tailwind classes for a small colored chip. */
  color: string;
  /** Background tint for an alert row. */
  rowBg: string;
  /** Emoji glyph (no icon library is installed yet). */
  icon: string;
  /** One-sentence description, used in tooltips and detail panels. */
  description: string;
  /** Which staff role owns the human review. */
  ownerRole: 'risk_analyst' | 'area_manager' | 'central_ops';
}

export const ANOMALY_META: Record<AnomalyType, AnomalyMeta> = {
  // ── Core 8 ────────────────────────────────────────────────────────
  VELOCITY_SPIKE: {
    label: 'Velocity spike',
    shortLabel: 'Velocity',
    color: 'bg-red-100 text-red-800 border-red-300',
    rowBg: 'bg-red-50',
    icon: '🚀',
    description:
      'Transaction rate has jumped far above the agent\u2019s personal baseline over a short window.',
    ownerRole: 'risk_analyst',
  },
  REPEATED_AMOUNT: {
    label: 'Repeated amount',
    shortLabel: 'Repeats',
    color: 'bg-orange-100 text-orange-800 border-orange-300',
    rowBg: 'bg-orange-50',
    description: 'Many transactions of the same amount in a row \u2014 a classic structuring pattern.',
    icon: '\ud83d\udd01',
    ownerRole: 'risk_analyst',
  },
  CIRCULAR_ACTIVITY: {
    label: 'Circular activity',
    shortLabel: 'Circular',
    color: 'bg-purple-100 text-purple-800 border-purple-300',
    rowBg: 'bg-purple-50',
    description:
      'Funds moved in a closed loop among a small set of accounts within minutes.',
    icon: '\ud83d\udd04',
    ownerRole: 'risk_analyst',
  },
  BALANCE_CONFLICT: {
    label: 'Balance conflict',
    shortLabel: 'Conflict',
    color: 'bg-yellow-100 text-yellow-800 border-yellow-300',
    rowBg: 'bg-yellow-50',
    description: 'E-money balance disagrees with the sum of recent transaction deltas.',
    icon: '\u2696\ufe0f',
    ownerRole: 'area_manager',
  },
  IMPLAUSIBLE_TRAVEL: {
    label: 'Implausible travel',
    shortLabel: 'Travel',
    color: 'bg-pink-100 text-pink-800 border-pink-300',
    rowBg: 'bg-pink-50',
    description: 'Two consecutive transactions occurred in locations farther apart than is physically possible in the time between them.',
    icon: '\u2708\ufe0f',
    ownerRole: 'risk_analyst',
  },
  ABNORMAL_FAILURE_RATE: {
    label: 'Abnormal failure rate',
    shortLabel: 'Failures',
    color: 'bg-zinc-100 text-zinc-800 border-zinc-300',
    rowBg: 'bg-zinc-50',
    description: 'A spike in failed transactions may signal a technical outage or probing behavior.',
    icon: '\u26a0\ufe0f',
    ownerRole: 'central_ops',
  },
  FAN_IN_PATTERN: {
    label: 'Fan-in pattern',
    shortLabel: 'Fan-in',
    color: 'bg-indigo-100 text-indigo-800 border-indigo-300',
    rowBg: 'bg-indigo-50',
    description: 'Many distinct senders directing funds into one account in a short window \u2014 a possible money-mule funnel.',
    icon: '\ud83c\udf3f',
    ownerRole: 'risk_analyst',
  },
  RATIO_DRIFT: {
    label: 'Ratio drift',
    shortLabel: 'Ratio',
    color: 'bg-teal-100 text-teal-800 border-teal-300',
    rowBg: 'bg-teal-50',
    description: 'The ratio of cash-in to cash-out has shifted away from the agent\u2019s historical balance.',
    icon: '\ud83d\udcc9',
    ownerRole: 'risk_analyst',
  },

  // ── Bangladesh-specific 5 (the 5 new detectors) ──────────────────
  COUNTERPARTY_CONCENTRATION: {
    label: 'Counterparty concentration',
    shortLabel: 'Concentration',
    color: 'bg-rose-100 text-rose-800 border-rose-300',
    rowBg: 'bg-rose-50',
    description:
      'A small number of counterparties account for an unusually large share of the agent\u2019s volume \u2014 a possible gambling proxy or pass-through funnel.',
    icon: '\ud83c\udfaf',
    ownerRole: 'risk_analyst',
  },
  BEHAVIORAL_DISTANCE: {
    label: 'Behavioral distance',
    shortLabel: 'Behavior',
    color: 'bg-amber-100 text-amber-800 border-amber-300',
    rowBg: 'bg-amber-50',
    description:
      'Recent activity deviates sharply from the agent\u2019s established pattern on amount, hour-of-day, and weekday mix \u2014 a possible identity takeover.',
    icon: '\ud83e\uddca',
    ownerRole: 'risk_analyst',
  },
  MULTI_ACCOUNT_LINKAGE: {
    label: 'Multi-account linkage',
    shortLabel: 'Linkage',
    color: 'bg-fuchsia-100 text-fuchsia-800 border-fuchsia-300',
    rowBg: 'bg-fuchsia-50',
    description:
      'Multiple accounts transacting with the same counterparties in the same minutes (and on the same device) \u2014 a multi-accounting pattern.',
    icon: '\ud83d\udd17',
    ownerRole: 'risk_analyst',
  },
  GRAPH_COMMUNITY: {
    label: 'Graph community',
    shortLabel: 'Community',
    color: 'bg-cyan-100 text-cyan-800 border-cyan-300',
    rowBg: 'bg-cyan-50',
    description:
      'The agent sits inside a tightly-knit cluster of accounts that route funds among each other far more than expected \u2014 a possible fraud ring.',
    icon: '\ud83d\udda5\ufe0f',
    ownerRole: 'risk_analyst',
  },
  POST_FLAG_CHURN: {
    label: 'Post-flag churn',
    shortLabel: 'Churn',
    color: 'bg-slate-100 text-slate-800 border-slate-300',
    rowBg: 'bg-slate-50',
    description:
      'After the agent was flagged, they emptied the account and stopped transacting \u2014 a strong signal that the original alert was a true positive.',
    icon: '\ud83d\ude80',
    ownerRole: 'risk_analyst',
  },
};

// The five ordered groups for the filter chip row, in priority order.
export const ANOMALY_TYPE_ORDER: AnomalyType[] = [
  'VELOCITY_SPIKE',
  'REPEATED_AMOUNT',
  'BEHAVIORAL_DISTANCE',
  'RATIO_DRIFT',
  'COUNTERPARTY_CONCENTRATION',
  'MULTI_ACCOUNT_LINKAGE',
  'GRAPH_COMMUNITY',
  'CIRCULAR_ACTIVITY',
  'FAN_IN_PATTERN',
  'IMPLAUSIBLE_TRAVEL',
  'ABNORMAL_FAILURE_RATE',
  'POST_FLAG_CHURN',
  'BALANCE_CONFLICT',
];

/**
 * Friendly label lookup with a raw-string fallback so adding a new anomaly
 * type on the backend never crashes the UI.
 */
export function anomalyLabel(t: string): string {
  return (ANOMALY_META as Record<string, AnomalyMeta>)[t]?.label ?? t;
}

export function anomalyMeta(t: string): AnomalyMeta {
  return (
    (ANOMALY_META as Record<string, AnomalyMeta>)[t] ?? {
      label: t,
      shortLabel: t,
      color: 'bg-zinc-100 text-zinc-700 border-zinc-300',
      rowBg: 'bg-zinc-50',
      icon: '\u2753',
      description: 'Unrecognized anomaly type \u2014 label pending.',
      ownerRole: 'risk_analyst',
    }
  );
}

/** Human-readable labels for the new evidence.extra keys. */
export const EVIDENCE_KEY_LABELS: Record<string, string> = {
  shared_device_hash: 'Same device fingerprint on linked account',
  shared_device_count: 'Other accounts sharing the same device',
  cache_hit: 'Behavioral baseline loaded from cache',
  threshold_multiplier: 'Threshold multiplier (volatility regime)',
  composite_score: 'Composite probability across co-occurring signals',
  gini: 'Counterparty Gini coefficient',
  median_respend_minutes: 'Median time between payments to same counterparty',
  pass_through_count: 'Count of pass-through patterns',
  sigma_max: 'Max z-score across behavior dimensions',
  mean_amount: 'Baseline mean transaction amount',
  std_amount: 'Baseline std of transaction amount',
  typical_hour: 'Baseline hour-of-day',
  cold_start: 'Cold-start (insufficient personal history)',
  jaccard: 'Counterparty-set Jaccard similarity',
  co_activity: 'Seconds of temporal co-activity',
  shared_cp: 'Shared counterparties count',
  community_size: 'Fraud-community size',
  bridge_fraction: 'Fraction of edges leaving the community',
  internal_degree: 'Internal edges in community',
  external_degree: 'External edges in community',
  density: 'Community internal edge density',
  watched_account: 'Watched counterparty (post-flag watch)',
  trigger_alert_id: 'Original alert that triggered the watch',
  activity_drop_pct: 'Activity drop percent',
  exit_amount_bdt: 'Exit cash-out amount',
};

export function evidenceLabel(key: string): string {
  return EVIDENCE_KEY_LABELS[key] ?? key.replace(/_/g, ' ');
}
