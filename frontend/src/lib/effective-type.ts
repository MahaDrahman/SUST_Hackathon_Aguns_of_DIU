/**
 * Effective alert-type helper.
 *
 * The backend stores the coarse bucket ('liquidity' / 'anomaly' /
 * 'data_issue') in `alerts.type` (constrained by a legacy CHECK), and the
 * precise AI detector (e.g. 'VELOCITY_SPIKE') in `alerts.ai_type`. Every
 * frontend surface that groups or filters by per-detector type (the 13
 * filter chips on /admin/alerts, the breakdown panel, the metrics page,
 * the stakeholder profile) must use this helper so the 13 detector types
 * actually surface instead of collapsing into one bucket.
 */
export function effectiveAlertType(a: {
  type?: string | null;
  ai_type?: string | null;
}): string {
  return (a.ai_type ?? a.type ?? 'unknown') as string;
}
