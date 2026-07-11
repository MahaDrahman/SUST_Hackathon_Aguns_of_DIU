/**
 * AI Service client — typed wrapper around the Python FastAPI AI microservice
 * at AI/ai-service/.
 *
 * Runs in the Node.js backend. Makes outbound HTTP calls to AI service
 * over loopback (default `http://localhost:8001`).
 *
 * Robustness contract:
 *   - All methods return `null` on terminal failure (never throw into the
 *     request path). Callers check for null and fall back to local math.
 *   - 500 ms per-request timeout via `AbortController`.
 *   - retry=1 on transient errors (5xx, ECONNREFUSED, abort). No retry on 4xx.
 *   - `ingestTransaction` is fire-and-forget; swallows errors silently.
 *
 * ID conventions:
 *   - Backend's `agents.id` is INTEGER; AI's `agent_id` is `'AG-NNN'` (string).
 *     `agentIdToString` does the padding conversion.
 *   - Backend's `providers.id` is INTEGER; AI's `provider_id` is enum string
 *     ('bkash'|'nagad'|'rocket'|'cash'). Built once at boot from a SELECT on
 *     the providers table.
 */
import { getDb } from '../db';

// -----------------------------
// AI service types (mirror Pydantic models in AI/ai-service/models/schemas.py)
// -----------------------------

export type ProviderName = 'bkash' | 'nagad' | 'rocket' | 'cash';
export type Scope = 'provider' | 'cash' | 'aggregate';
export type Regime = 'NORMAL' | 'VOLATILE';
export type Confidence = 'HIGH' | 'MEDIUM' | 'LOW' | 'UNKNOWN';
export type Severity = 'LOW' | 'MEDIUM' | 'HIGH';
export type FeedStatus = 'FRESH' | 'STALE' | 'UNKNOWN';
export type AnomalyType =
	| 'VELOCITY_SPIKE'
	| 'REPEATED_AMOUNT'
	| 'CIRCULAR_ACTIVITY'
	| 'BALANCE_CONFLICT'
	| 'IMPLAUSIBLE_TRAVEL'
	| 'ABNORMAL_FAILURE_RATE'
	| 'FAN_IN_PATTERN'
	| 'RATIO_DRIFT'
	| 'COUNTERPARTY_CONCENTRATION'
	| 'BEHAVIORAL_DISTANCE'
	| 'MULTI_ACCOUNT_LINKAGE'
	| 'GRAPH_COMMUNITY'
	| 'POST_FLAG_CHURN';

export interface ForecastResponse {
	agent_id: string;
	scope: Scope;
	provider_id: ProviderName | null;
	current_balance: number;
	burn_rate_bdt_per_min: number;
	ewma_component: number;
	seasonal_component: number | null;
	seasonal_weight: number;
	regime: Regime;
	eta_minutes: number | null;
	eta_p10_minutes: number | null;
	eta_p50_minutes: number | null;
	eta_p90_minutes: number | null;
	confidence: Confidence;
	confidence_reason: string;
	coefficient_of_variation: number | null;
	warning: string | null;
	demand_multiplier: number;
	window_minutes: number;
	computed_at: string;
}

export interface MultiForecastResponse {
	agent_id: string;
	forecasts: ForecastResponse[];
	total_balance: number;
	aggregate_warning: string | null;
}

export interface AnomalyAdvisory {
	narrative: { en: string; bn: string };
	followup: {
		action: string;
		label: { en: string; bn: string };
		instructions: { en: string; bn: string };
		estimated_response_minutes?: number;
	};
}

export interface Anomaly {
	anomaly_id: string;
	agent_id: string;
	provider_id: ProviderName;
	type: AnomalyType;
	severity: Severity;
	score: number;
	threshold_used: number;
	evidence: { transactions: any[]; extra: Record<string, any> };
	explanation_en: string;
	explanation_bn: string;
	recommendation: string;
	advisory_only: true;
	composite_signal?: { co_occurring_types: AnomalyType[]; composite_score: number; composite_severity: Severity; explanation_en: string; explanation_bn: string } | null;
	detected_at: string;
	advisory?: AnomalyAdvisory;
}

export interface AnomalyListResponse {
	agent_id: string;
	anomalies: Anomaly[];
}

export interface ProviderFeedStatus {
	provider_id: ProviderName;
	last_update_ts: string | null;
	age_minutes: number | null;
	typical_interval_minutes: number | null;
	stale_threshold_minutes: number;
	status: FeedStatus;
}

export interface DataQualityFeedFreshnessResponse {
	providers: Record<ProviderName, ProviderFeedStatus>;
	recommended_confidence_cap: Confidence;
}

export interface BalanceConflictEntry {
	agent_id: string;
	provider_id: ProviderName;
	expected_balance: number;
	reported_balance: number;
	diff_pct: number;
	last_5_tx_ids: string[];
	detected_at: string;
}

export interface DataQualityConflictsResponse {
	conflicts: BalanceConflictEntry[];
}

export interface NarrateResponse {
	template_key: string;
	en: string;
	bn: string;
}

export interface AutoCalibrationDetectorOutcomes {
	detector: string;
	confirmed: number;
	false_positive: number;
	inconclusive: number;
	total: number;
	precision_at_10: number | null;
	multiplier: number;
}

export interface AutoCalibrationResponse {
	outcomes_30d: AutoCalibrationDetectorOutcomes[];
	active_thresholds: Record<string, number>;
	last_recomputed_at: string | null;
	auto_tuning_active: boolean;
	total_outcomes: number;
}

export interface AiHealth {
	status: 'ok';
	version: string;
	db_reachable: boolean;
	known_providers: ProviderName[];
}

// -----------------------------
// ID maps
// -----------------------------

const ID_MAPS_TTL_MS = 60 * 60 * 1000; // refresh every 1 h

interface ProviderMaps {
	byId: Map<number, ProviderName>;
	byName: Map<ProviderName, number>;
	loadedAt: number;
}

const providerMaps: ProviderMaps = {
	byId: new Map(),
	byName: new Map(),
	loadedAt: 0,
};

/**
 * Backend's `agents.id` is integer (1, 2, ..., 14, ...).
 * AI service uses `'AG-NNN'` (zero-padded 3 digits).
 */
export function agentIdToString(agentId: number): string {
	return 'AG-' + String(agentId).padStart(3, '0');
}

/**
 * Refresh the provider ID maps from the backend's `providers` table.
 * Call once at boot, then refresh periodically (every 1 h).
 */
function loadProviderMaps(): void {
	const db = getDb();
	const rows = db.prepare('SELECT id, name FROM providers').all() as Array<{ id: number; name: string }>;
	providerMaps.byId.clear();
	providerMaps.byName.clear();
	for (const row of rows) {
		// Type guard: AI service only knows bkash/nagad/rocket/cash; skip others.
		if (row.name === 'bkash' || row.name === 'nagad' || row.name === 'rocket' || row.name === 'cash') {
			providerMaps.byId.set(row.id, row.name);
			providerMaps.byName.set(row.name, row.id);
		}
	}
	providerMaps.loadedAt = Date.now();
}

/**
 * Convert backend's integer provider_id (or name string) to AI's enum string.
 * Returns null if unknown.
 */
export function providerIdToName(id: number | string | null | undefined): ProviderName | null {
	if (id == null) return null;
	if (typeof id === 'string') {
		return providerMaps.byName.has(id as ProviderName) ? (id as ProviderName) : null;
	}
	if (Date.now() - providerMaps.loadedAt > ID_MAPS_TTL_MS) loadProviderMaps();
	return providerMaps.byId.get(id) ?? null;
}

/**
 * Convert AI's enum string back to backend's integer.
 */
export function providerNameToId(name: ProviderName): number | null {
	if (Date.now() - providerMaps.loadedAt > ID_MAPS_TTL_MS) loadProviderMaps();
	return providerMaps.byName.get(name) ?? null;
}

// -----------------------------
// HTTP client
// -----------------------------

interface FetchOptions {
	method?: 'GET' | 'POST';
	query?: Record<string, string | number | undefined | null>;
	body?: unknown;
	timeoutMs?: number;
	retry?: 0 | 1;
}

async function fetchJson<T>(path: string, opts: FetchOptions = {}): Promise<T | null> {
	const baseUrl = process.env.AI_SERVICE_URL || 'http://localhost:8001';
	const timeoutMs = opts.timeoutMs ?? parseInt(process.env.AI_SERVICE_TIMEOUT_MS || '500', 10);
	const retry = opts.retry ?? 1;

	const url = new URL(path, baseUrl);
	if (opts.query) {
		for (const [k, v] of Object.entries(opts.query)) {
			if (v != null) url.searchParams.append(k, String(v));
		}
	}

	let lastErr: unknown = null;
	for (let attempt = 0; attempt <= retry; attempt++) {
		const controller = new AbortController();
		const timer = setTimeout(() => controller.abort(), timeoutMs);
		try {
			const res = await fetch(url.toString(), {
				method: opts.method || 'GET',
				headers: opts.body ? { 'content-type': 'application/json' } : undefined,
				body: opts.body ? JSON.stringify(opts.body) : undefined,
				signal: controller.signal,
			});
			clearTimeout(timer);
			if (!res.ok) {
				// 4xx is non-retryable; 5xx/ECONNREFUSED/abort are retryable.
				if (res.status >= 400 && res.status < 500) {
					return null;
				}
				lastErr = new Error(`AI service ${res.status}`);
				continue;
			}
			return (await res.json()) as T;
		} catch (err) {
			clearTimeout(timer);
			lastErr = err;
			// Network/abort errors are transient → retry.
			continue;
		}
	}
	if (process.env.NODE_ENV !== 'test') {
		console.warn(`[ai-client] ${opts.method || 'GET'} ${path} failed:`, (lastErr as Error)?.message || lastErr);
	}
	return null;
}

// -----------------------------
// Public API
// -----------------------------

export class AiClient {
	/**
	 * Boot-time health check. Sets `providerMaps` if the AI service is up.
	 */
	async loadIdMaps(): Promise<void> {
		loadProviderMaps();
	}

	async healthCheck(): Promise<AiHealth | null> {
		return fetchJson<AiHealth>('/health', { retry: 0 });
	}

	async getForecast(agentId: number, providerId?: number): Promise<MultiForecastResponse | null> {
		const path = providerId != null
			? `/forecast/${agentIdToString(agentId)}/${providerIdToName(providerId) ?? ''}`
			: `/forecast/${agentIdToString(agentId)}`;
		return fetchJson<MultiForecastResponse>(path);
	}

	async getAnomalies(agentId: number, providerId?: number): Promise<AnomalyListResponse | null> {
		const path = providerId != null
			? `/anomalies/${agentIdToString(agentId)}/${providerIdToName(providerId) ?? ''}`
			: `/anomalies/${agentIdToString(agentId)}`;
		return fetchJson<AnomalyListResponse>(path);
	}

	/**
	 * Fire-and-forget write-through: called from createTransaction after
	 * backend commits. Notifies the AI service's EWMA forecaster that a new
	 * transaction just happened. AI recalculates internal state from the
	 * shared DB on the next /forecast call anyway, so the cost of dropping
	 * these is minimal.
	 */
	ingestTransaction(args: { agent_id: number; provider_id: number; amount_signed: number; ts?: string }): void {
		const providerName = providerIdToName(args.provider_id);
		if (!providerName) return;
		const params: Record<string, string> = {
			agent_id: agentIdToString(args.agent_id),
			provider_id: providerName,
			amount_signed: String(args.amount_signed),
		};
		if (args.ts) params.ts = args.ts;
		fetchJson('/forecast/ingest', { method: 'POST', query: params, retry: 0 }).catch(() => undefined);
	}

	/**
	 * Phase-7: fire-and-forget outcome forwarding. Called from the
	 * resolveAlert handler after the backend's audit row is committed
	 * (the audit trail in alert_history is the source of truth). The AI
	 * service uses the trailing-30-day outcomes to retune detector
	 * thresholds; dropped forwards just delay the next manual pass, they
	 * don't lose data.
	 *
	 * No retry: a 4xx (bad anomaly_id) won't fix itself, and a 5xx storm
	 * during a degraded mode shouldn't pile up at the AI service.
	 */
	reportOutcome(args: {
		anomaly_id: string;
		outcome: 'confirmed' | 'false_positive' | 'inconclusive';
		decided_by?: string;
		decided_at: string;
	}): void {
		fetchJson('/outcomes', { method: 'POST', body: args, retry: 0 }).catch(() => undefined);
	}

	async narrate(template_key: string, vars: Record<string, any>): Promise<NarrateResponse | null> {
		return fetchJson<NarrateResponse>('/narrate', { method: 'POST', body: { template_key, vars } });
	}

	async getDataQuality(): Promise<{
		freshness: DataQualityFeedFreshnessResponse | null;
		conflicts: DataQualityConflictsResponse | null;
	}> {
		const [freshness, conflicts] = await Promise.all([
			fetchJson<DataQualityFeedFreshnessResponse>('/data-quality/feed-freshness'),
			fetchJson<DataQualityConflictsResponse>('/data-quality/conflicts', { query: { limit: 20 } }),
		]);
		return { freshness, conflicts };
	}

	/**
	 * Phase-7: proxy for the AI service's auto-calibration dashboard.
	 * Returns trailing-30-day per-detector outcome stats + the multipliers
	 * the tuner is currently applying. Read-only — the tuner mutates
	 * state on the AI side, not here.
	 */
	async getAutoCalibration(): Promise<AutoCalibrationResponse | null> {
		return fetchJson<AutoCalibrationResponse>('/metrics/auto-calibration', { retry: 0 });
	}

	/** Lightweight metric: list anomaly count for an agent. */
	async anomalyCount(agentId: number): Promise<number> {
		const a = await this.getAnomalies(agentId);
		return a?.anomalies?.length ?? 0;
	}
}

export const aiClient = new AiClient();
