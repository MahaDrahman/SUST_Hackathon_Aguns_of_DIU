import { Locale, explainLiquiditySharedCash, explainLiquidityProvider, explainDataStale, explainAnomaly, LiquidityEvidence, AnomalyEvidence } from './explanations';

/**
 * Decorate an alert row (as returned by the schema) with localized
 * explanations derived from `evidence_json`.  Pure formatting — no I/O,
 * no model calls — so it's safe to call on every list response.
 *
 * The result keeps the original DB fields and adds `explanation_en`,
 * `explanation_bn`, `explanation_banglish`. The frontend can render the
 * matching one for the user's preferred locale.
 */
export const decorateAlertWithExplanations = (alert: any): any => {
	let parsed: LiquidityEvidence | AnomalyEvidence | null = null;
	try {
		parsed = alert.evidence_json ? JSON.parse(alert.evidence_json) : null;
	} catch {
		parsed = null;
	}

	const locales: Locale[] = ['en', 'bn', 'banglish'];
	const out: Record<string, string> = {};

	if (alert.type === 'liquidity' && parsed) {
		const isProvider = (parsed as LiquidityEvidence).provider !== undefined;
		for (const loc of locales) {
			out[`explanation_${loc}`] = isProvider
				? explainLiquidityProvider(parsed as LiquidityEvidence, loc)
				: explainLiquiditySharedCash(parsed as LiquidityEvidence, loc);
		}
	} else if (alert.type === 'anomaly' && parsed) {
		const ev = parsed as any;
		if (ev.subtype === 'rule_based') {
			for (const loc of locales) {
				out[`explanation_${loc}`] = explainAnomaly(ev as AnomalyEvidence, loc);
			}
		} else {
			// 'data_stale' (or legacy alerts without a subtype)
			const minutesSince = ev.minutes_since_last_tx ?? null;
			for (const loc of locales) {
				out[`explanation_${loc}`] = explainDataStale(loc, minutesSince);
			}
		}
	}

	return { ...alert, ...out };
};