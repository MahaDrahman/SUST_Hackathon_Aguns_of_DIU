/**
 * Degraded-mode flag for the AI microservice bridge.
 *
 * The backend gracefully degrades when the AI service is unreachable:
 *   - getProjection falls back to local hand-rolled math
 *   - autoGenerateAlerts skips anomaly generation but still runs liquidity
 *     alerts via local math
 *   - The new raw AI endpoints (/forecast, /anomalies, /narrate,
 *     /data-quality) return 503 with a clear error code
 *
 * The flag is flipped at boot by `app.ts` after `aiClient.healthCheck()`.
 * Subsequent successful AI calls do NOT auto-clear the flag — that requires
 * a deliberate restart. This avoids flapping when the AI service is
 * intermittently reachable.
 *
 * During outages, `withRateLimitedWarn` throttles repeated warnings to
 * once per minute so logs don't drown.
 */

let _degraded = false;

export function setDegraded(value: boolean): void {
	if (value !== _degraded) {
		_degraded = value;
		if (value) {
			console.warn('[degraded-mode] AI microservice marked as DEGRADED — local fallback paths active');
		} else {
			console.log('[degraded-mode] AI microservice restored — primary paths resumed');
		}
	}
}

export function isDegraded(): boolean {
	return _degraded;
}

const warnTimestamps = new Map<string, number>();
const WARN_INTERVAL_MS = 60 * 1000;

/**
 * Log a warning at most once per minute per (key, message) pair.
 * Use this in request paths so a sustained outage doesn't generate
 * thousands of warn lines.
 */
export function rateLimitedWarn(key: string, message: string): void {
	const now = Date.now();
	const last = warnTimestamps.get(key) ?? 0;
	if (now - last >= WARN_INTERVAL_MS) {
		warnTimestamps.set(key, now);
		console.warn(message);
	}
}

export function resetRateLimit(key?: string): void {
	if (key) warnTimestamps.delete(key);
	else warnTimestamps.clear();
}
