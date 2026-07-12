import { getDb } from '../db';
import { syncTransactionToShadow } from '../apis/ai-shadow';
import crypto from 'node:crypto';

// Deterministic device_hash fallback when callers don't supply one. The
// production MFS mobile app will eventually send real device fingerprints;
// until then this fallback gives the AI service's MULTI_ACCOUNT_LINKAGE
// detector a stable, reproducible signal across the demo seed + first-boot
// backfill + per-tx sync paths. STABLE: do not change the version string
// once deployed — changing it invalidates downstream hash matches.
function deriveDeviceHash(accountId: string | null | undefined): string {
	return crypto
		.createHash('sha256')
		.update(`${accountId ?? 'unknown'}|device_v1`)
		.digest('hex');
}
import { aiClient, providerNameToId } from '../apis/ai-client';
import { isDegraded } from '../middlewares/degraded-mode';

export interface Agent {
	id: number;
	name: string;
	phone: string;
	password: string;
	role: 'admin' | 'agent' | 'field_officer' | 'area_manager' | 'central_ops' | 'risk_analyst' | 'customer';
	area: string | null;
	created_at: string;
}

export interface Provider {
	id: number;
	name: string;
	display_name: string;
}

export interface CashDrawer {
	id: number;
	agent_id: number;
	physical_cash: number;
	updated_at: string;
}

export interface ProviderBalance {
	id: number;
	agent_id: number;
	provider_id: number;
	e_money_balance: number;
	updated_at: string;
}

export interface Transaction {
	id: number;
	agent_id: number;
	provider_id: number;
	type: 'cash_in' | 'cash_out';
	amount: number;
	account_id: string | null;
	status: 'completed' | 'pending' | 'failed';
	created_at: string;
}

export interface Alert {
	id: number;
	agent_id: number;
	provider_id: number | null;
	type: 'liquidity' | 'anomaly' | 'data_issue';
	severity: 'low' | 'medium' | 'high' | 'critical';
	status: 'open' | 'acknowledged' | 'escalated' | 'resolved';
	owner_role: string | null;
	assigned_to: string | null;
	evidence_json: string | null;
	recommended_action: string | null;
	resolution_notes: string | null;
	seen: number;
	seen_at: string | null;
	/**
	 * AI-specific fields populated when the alert came from one of the 13
	 * unsupervised detectors. These have no CHECK constraint, so they
	 * preserve the precise enum (e.g. 'VELOCITY_SPIKE') that the AI
	 * emitted. The coarse `type` column above ('anomaly' / 'data_issue')
	 * is preserved separately so existing auto-resolve + role-assignment
	 * logic keeps working.
	 */
	ai_type: string | null;
	ai_severity: string | null;
	ai_score: number | null;
	created_at: string;
	updated_at: string;
}

export interface AlertHistory {
	id: number;
	alert_id: number;
	action: string;
	actor_role: string | null;
	actor_name: string | null;
	note: string | null;
	created_at: string;
}

const ROLES = ['admin', 'agent', 'field_officer', 'area_manager', 'central_ops', 'risk_analyst', 'customer'] as const;
type Role = typeof ROLES[number];

// --- Agent / Stakeholder queries ---

const getAllAgents = (role?: string) => {
	const db = getDb();
	if (role) {
		return db.prepare('SELECT id, name, phone, role, area, created_at FROM agents WHERE role = ?').all(role);
	}
	return db.prepare('SELECT id, name, phone, role, area, created_at FROM agents').all();
};

const getAgentById = (id: number) => {
	const db = getDb();
	return db.prepare('SELECT id, name, phone, role, area, created_at FROM agents WHERE id = ?').get(id);
};

const createAgent = (name: string, phone: string, password: string, role: string, area?: string) => {
	const db = getDb();
	const result = db.prepare(
		'INSERT INTO agents (name, phone, password, role, area) VALUES (?, ?, ?, ?, ?)'
	).run(name, phone, password, role, area || null);
	return result.lastInsertRowid;
};

const updateAgent = (id: number, fields: Partial<{ name: string; phone: string; role: string; area: string }>) => {
	const db = getDb();
	const sets: string[] = [];
	const vals: any[] = [];
	if (fields.name) { sets.push('name = ?'); vals.push(fields.name); }
	if (fields.phone) { sets.push('phone = ?'); vals.push(fields.phone); }
	if (fields.role) { sets.push('role = ?'); vals.push(fields.role); }
	if (fields.area) { sets.push('area = ?'); vals.push(fields.area); }
	if (sets.length === 0) return null;
	vals.push(id);
	db.prepare(`UPDATE agents SET ${sets.join(', ')} WHERE id = ?`).run(...vals);
	return getAgentById(id);
};

const deleteAgent = (id: number) => {
	const db = getDb();
	db.prepare('DELETE FROM agents WHERE id = ?').run(id);
};

const findUserByPhone = (phone: string): Agent | undefined => {
	const db = getDb();
	return db.prepare('SELECT * FROM agents WHERE phone = ?').get(phone) as Agent | undefined;
};

// --- Provider queries ---

const getAllProviders = () => {
	const db = getDb();
	return db.prepare('SELECT * FROM providers').all();
};

const createProvider = (name: string, display_name: string) => {
	const db = getDb();
	return db.prepare('INSERT INTO providers (name, display_name) VALUES (?, ?)').run(name, display_name);
};

// --- Cash drawer ---

const getCashDrawer = (agent_id: number) => {
	const db = getDb();
	return db.prepare('SELECT * FROM cash_drawer WHERE agent_id = ?').get(agent_id);
};

const upsertCashDrawer = (agent_id: number, physical_cash: number) => {
	const db = getDb();
	db.prepare(`
		INSERT INTO cash_drawer (agent_id, physical_cash, updated_at) VALUES (?, ?, datetime('now'))
		ON CONFLICT(agent_id) DO UPDATE SET physical_cash = ?, updated_at = datetime('now')
	`).run(agent_id, physical_cash, physical_cash);
};

// --- Provider balances ---

const getProviderBalances = (agent_id: number) => {
	const db = getDb();
	return db.prepare(`
		SELECT pb.*, p.name AS provider_name, p.display_name
		FROM provider_balances pb
		JOIN providers p ON pb.provider_id = p.id
		WHERE pb.agent_id = ?
	`).all(agent_id);
};

const getLiquidity = (agent_id: number) => {
	const db = getDb();
	const rows = db.prepare(`
		SELECT
			a.id AS agent_id,
			COALESCE(cd.physical_cash, 0) AS shared_cash,
			p.id AS provider_id,
			p.name AS provider_name,
			p.display_name,
			COALESCE(pb.e_money_balance, 0) AS e_money_balance,
			pb.updated_at
		FROM agents a
		LEFT JOIN cash_drawer cd ON cd.agent_id = a.id
		LEFT JOIN providers p ON 1 = 1
		LEFT JOIN provider_balances pb ON pb.agent_id = a.id AND pb.provider_id = p.id
		WHERE a.id = ?
		ORDER BY p.id
	`).all(agent_id) as Array<{
		agent_id: number;
		shared_cash: number;
		provider_id: number | null;
		provider_name: string | null;
		display_name: string | null;
		e_money_balance: number;
		updated_at: string | null;
	}>;

	if (rows.length === 0) return undefined;

	return {
		agent_id: rows[0].agent_id,
		shared_cash: rows[0].shared_cash,
		balances: rows
			.filter(row => row.provider_id !== null)
			.map(({ provider_id, provider_name, display_name, e_money_balance, updated_at }) => ({
				provider_id,
				provider_name,
				display_name,
				e_money_balance,
				updated_at,
			})),
	};
};

const getAllAgentLiquidity = () => {
	const db = getDb();
	const rows = db.prepare(`
		SELECT
			a.id AS agent_id,
			a.name AS agent_name,
			a.area,
			COALESCE(cd.physical_cash, 0) AS shared_cash,
			p.id AS provider_id,
			p.name AS provider_name,
			p.display_name,
			COALESCE(pb.e_money_balance, 0) AS e_money_balance,
			pb.updated_at
		FROM agents a
		LEFT JOIN cash_drawer cd ON cd.agent_id = a.id
		LEFT JOIN providers p ON 1 = 1
		LEFT JOIN provider_balances pb ON pb.agent_id = a.id AND pb.provider_id = p.id
		WHERE a.role = 'agent'
		ORDER BY a.name, p.id
	`).all() as Array<{
		agent_id: number;
		agent_name: string;
		area: string | null;
		shared_cash: number;
		provider_id: number | null;
		provider_name: string | null;
		display_name: string | null;
		e_money_balance: number;
		updated_at: string | null;
	}>;

	const agents = new Map<number, {
		agent_id: number;
		agent_name: string;
		area: string | null;
		shared_cash: number;
		balances: Array<{
			provider_id: number;
			provider_name: string;
			display_name: string;
			e_money_balance: number;
			updated_at: string | null;
		}>;
	}>();

	for (const row of rows) {
		if (!agents.has(row.agent_id)) {
			agents.set(row.agent_id, {
				agent_id: row.agent_id,
				agent_name: row.agent_name,
				area: row.area,
				shared_cash: row.shared_cash,
				balances: [],
			});
		}
		if (row.provider_id !== null && row.provider_name !== null && row.display_name !== null) {
			agents.get(row.agent_id)!.balances.push({
				provider_id: row.provider_id,
				provider_name: row.provider_name,
				display_name: row.display_name,
				e_money_balance: row.e_money_balance,
				updated_at: row.updated_at,
			});
		}
	}

	return [...agents.values()];
};

const upsertProviderBalance = (agent_id: number, provider_id: number, e_money_balance: number) => {
	const db = getDb();
	db.prepare(`
		INSERT INTO provider_balances (agent_id, provider_id, e_money_balance, updated_at)
		VALUES (?, ?, ?, datetime('now'))
		ON CONFLICT(agent_id, provider_id) DO UPDATE SET e_money_balance = ?, updated_at = datetime('now')
	`).run(agent_id, provider_id, e_money_balance, e_money_balance);
};

// --- Transactions ---

class InsufficientBalanceError extends Error {
	constructor(message: string) {
		super(message);
		this.name = 'InsufficientBalanceError';
	}
}

const createTransaction = (agent_id: number, provider_id: number, type: 'cash_in' | 'cash_out', amount: number, account_id?: string, device_hash?: string | null) => {
	if (amount <= 0 || !isFinite(amount)) {
		throw new InsufficientBalanceError('Transaction amount must be a positive number');
	}

	const db = getDb();

	const insertTx = db.prepare(`
		INSERT INTO transactions (agent_id, provider_id, type, amount, account_id, device_hash)
		VALUES (?, ?, ?, ?, ?, ?)
	`);
	const upsertDrawer = db.prepare(`
		INSERT INTO cash_drawer (agent_id, physical_cash)
		VALUES (?, ?)
		ON CONFLICT(agent_id) DO UPDATE SET physical_cash = physical_cash + ?
	`);
	const upsertBalance = db.prepare(`
		INSERT INTO provider_balances (agent_id, provider_id, e_money_balance)
		VALUES (?, ?, ?)
		ON CONFLICT(agent_id, provider_id) DO UPDATE SET e_money_balance = e_money_balance + ?
	`);
	const getDrawerRow = db.prepare('SELECT physical_cash FROM cash_drawer WHERE agent_id = ?');
	const getBalanceRow = db.prepare('SELECT e_money_balance FROM provider_balances WHERE agent_id = ? AND provider_id = ?');

	const sign = type === 'cash_out' ? -1 : 1;
	const delta = amount * sign;

	const doTx = db.transaction((): number => {
		// Pre-flight check: prevent overdraft / insufficient funds.
		// Without this, the system silently allows cash_out beyond available cash or
		// e-money balance, and the projection then computes a meaningless negative
		// exhaustion time — which downstream causes alerts to either misfire or be
		// suppressed, breaking the alert system.
		if (type === 'cash_out') {
			const drawerRow = getDrawerRow.get(agent_id) as { physical_cash: number } | undefined;
			const drawerCash = drawerRow ? drawerRow.physical_cash : 0;
			if (drawerCash < amount) {
				throw new InsufficientBalanceError(
					`Insufficient physical cash: drawer has ৳${drawerCash}, requested cash-out ৳${amount}`
				);
			}
			const balanceRow = getBalanceRow.get(agent_id, provider_id) as { e_money_balance: number } | undefined;
			const emoney = balanceRow ? balanceRow.e_money_balance : 0;
			if (emoney < amount) {
				throw new InsufficientBalanceError(
					`Insufficient e-money balance: provider balance is ৳${emoney}, requested cash-out ৳${amount}`
				);
			}
		}

		const r = insertTx.run(agent_id, provider_id, type, amount, account_id || null, device_hash ?? null);
		upsertDrawer.run(agent_id, delta, delta);
		upsertBalance.run(agent_id, provider_id, delta, delta);
		return r.lastInsertRowid as number;
	});

	const newId = doTx();

	// Derive the persisted device_hash if the caller didn't supply one so
	// the AI service's MULTI_ACCOUNT_LINKAGE detector always has a stable
	// device signal — even on the legacy test paths that skip the route.
	const effectiveDeviceHash = device_hash ?? deriveDeviceHash(account_id);

	// Bridge to AI service: mirror the new transaction row into the shadow DB
	// (translated schema) and notify the AI's EWMA forecaster so its in-process
	// state stays current. Both calls are fire-and-forget — they MUST NOT
	// block the API response or propagate errors back to the caller.
	try {
		const createdAt = new Date().toISOString().slice(0, 19).replace('T', ' ');
		syncTransactionToShadow({
			tx_id: newId,
			agent_id,
			provider_id,
			type,
			amount,
			account_id: account_id ?? null,
			status: 'completed',
			created_at: createdAt,
			device_hash: effectiveDeviceHash,
		});
		aiClient.ingestTransaction({
			agent_id,
			provider_id,
			amount_signed: delta,
			ts: createdAt,
		});
	} catch (_e) {
		// Shadow + ingest are best-effort. The canonical write already
		// committed; the AI service will refresh on its next /forecast call.
	}

	return newId;
};

const getTransactions = (agent_id?: number, provider_id?: number, limit = 50) => {
	const db = getDb();
	let sql = 'SELECT t.*, p.name AS provider_name, p.display_name FROM transactions t JOIN providers p ON t.provider_id = p.id';
	const wheres: string[] = [];
	const vals: any[] = [];
	if (agent_id) { wheres.push('t.agent_id = ?'); vals.push(agent_id); }
	if (provider_id) { wheres.push('t.provider_id = ?'); vals.push(provider_id); }
	if (wheres.length) sql += ' WHERE ' + wheres.join(' AND ');
	sql += ' ORDER BY t.created_at DESC LIMIT ?';
	vals.push(limit);
	return db.prepare(sql).all(...vals);
};

// --- Alerts ---

const getAlerts = (
	status?: string,
	agent_id?: number,
	opts?: { unseen?: boolean; since?: string; limit?: number }
) => {
	const db = getDb();
	// Phase-7: LEFT JOIN alert_history for the most-recent resolve_* row
	// so the listing endpoint can render a latest_outcome badge without a
	// second round-trip. Subquery filters to resolve_ actions then strips
	// the prefix so the API surface is the bare outcome enum.
	let sql = `
		SELECT
			a.*,
			ag.name AS agent_name,
			(
				SELECT REPLACE(ah.action, 'resolve_', '')
				  FROM alert_history ah
				 WHERE ah.alert_id = a.id AND ah.action LIKE 'resolve_%'
				 ORDER BY ah.created_at DESC LIMIT 1
			) AS latest_outcome
		  FROM alerts a
		  JOIN agents ag ON a.agent_id = ag.id
	`;
	const wheres: string[] = [];
	const vals: any[] = [];
	if (status) { wheres.push('a.status = ?'); vals.push(status); }
	if (agent_id) { wheres.push('a.agent_id = ?'); vals.push(agent_id); }
	if (opts?.unseen) { wheres.push('a.seen = 0'); }
	if (opts?.since) { wheres.push('a.created_at >= ?'); vals.push(opts.since); }
	if (wheres.length) sql += ' WHERE ' + wheres.join(' AND ');
	sql += ' ORDER BY a.created_at DESC';
	if (typeof opts?.limit === 'number') {
		sql += ' LIMIT ?';
		vals.push(opts.limit);
	}
	return db.prepare(sql).all(...vals);
};

const createAlert = (alert: Partial<Alert>) => {
	const db = getDb();
	const result = db.prepare(`
		INSERT INTO alerts (agent_id, provider_id, type, severity, owner_role, assigned_to, evidence_json, recommended_action, ai_type, ai_severity, ai_score)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
	`).run(
		alert.agent_id,
		alert.provider_id || null,
		alert.type,
		alert.severity,
		alert.owner_role || null,
		alert.assigned_to || null,
		alert.evidence_json || null,
		alert.recommended_action || null,
		alert.ai_type ?? null,
		alert.ai_severity ?? null,
		alert.ai_score ?? null,
	);
	return result.lastInsertRowid;
};

const updateAlertStatus = (id: number, status: string, note?: string, actor_role?: string, actor_name?: string) => {
	const db = getDb();
	db.prepare(`UPDATE alerts SET status = ?, updated_at = datetime('now') WHERE id = ?`).run(status, id);
	if (note || actor_role || actor_name) {
		db.prepare(`
			INSERT INTO alert_history (alert_id, action, actor_role, actor_name, note)
			VALUES (?, ?, ?, ?, ?)
		`).run(id, `status_changed_to_${status}`, actor_role || null, actor_name || null, note || null);
	}
};

/**
 * Mark an alert as seen by the dashboard user. The alert row itself is NEVER
 * deleted (the audit trail is preserved); we just flip a flag so the active
 * listing can filter it out of the default "unseen" view.
 *
 * Idempotent: re-marking an already-seen alert updates `seen_at` only if the
 * caller passes a different timestamp, but does not duplicate history rows.
 * `actor_role` and `actor_name` are optional and used purely for the audit log.
 */
const markAlertSeen = (id: number, actor_role?: string, actor_name?: string) => {
	const db = getDb();
	const existing = db.prepare('SELECT id, seen FROM alerts WHERE id = ?').get(id) as { id: number; seen: number } | undefined;
	if (!existing) return { changed: false, reason: 'not_found' as const };
	if (existing.seen === 1) return { changed: false, reason: 'already_seen' as const };
	db.prepare(`UPDATE alerts SET seen = 1, seen_at = datetime('now') WHERE id = ?`).run(id);
	if (actor_role || actor_name) {
		db.prepare(`
			INSERT INTO alert_history (alert_id, action, actor_role, actor_name, note)
			VALUES (?, ?, ?, ?, ?)
		`).run(id, 'marked_seen', actor_role || null, actor_name || null, null);
	}
	return { changed: true, reason: 'marked' as const };
};

const getAlertHistory = (alert_id: number) => {
	const db = getDb();
	return db.prepare('SELECT * FROM alert_history WHERE alert_id = ? ORDER BY created_at ASC').all(alert_id);
};

/**
 * Resolve an alert with a specific outcome (confirmed / false_positive /
 * inconclusive). Mirrors `markAlertSeen`'s audit-trail pattern: the alert
 * row's status flips to 'resolved' and a single ``alert_history`` row is
 * inserted with the outcome-encoded action string.
 *
 * The action values follow the existing free-form string pattern in the
 * audit log; the AI service reads them via the
 * `evidence_json.ai_anomaly_id` lookup (see ``ai_anomaly_id_lookup``) and
 * converts them into the closed-loop calibration signal.
 *
 * Idempotent at the alert level (always sets status='resolved' and updates
 * updated_at), but the audit row IS inserted on every call so analysts can
 * see who decided what when. Re-resolution with a different outcome
 * records the latest decision.
 */
const resolveAlertWithOutcome = (
	id: number,
	outcome: 'confirmed' | 'false_positive' | 'inconclusive',
	note?: string,
	actor_role?: string,
	actor_name?: string,
) => {
	const db = getDb();
	const existing = db.prepare('SELECT id FROM alerts WHERE id = ?').get(id) as { id: number } | undefined;
	if (!existing) return { changed: false, reason: 'not_found' as const };
	db.prepare(`UPDATE alerts SET status = 'resolved', updated_at = datetime('now') WHERE id = ?`).run(id);
	db.prepare(`
		INSERT INTO alert_history (alert_id, action, actor_role, actor_name, note)
		VALUES (?, ?, ?, ?, ?)
	`).run(id, `resolve_${outcome}`, actor_role || null, actor_name || null, note || null);
	return { changed: true, reason: 'resolved' as const, outcome };
};

/**
 * Look up the AI anomaly_id stored inside an alert's evidence_json.
 * Returns undefined when the alert has no evidence_json or the
 * ai_anomaly_id field is missing.
 *
 * Used by the resolve controller to forward the outcome to the AI
 * service's POST /outcomes endpoint (fire-and-forget).
 */
const ai_anomaly_id_lookup = (id: number): string | undefined => {
	const db = getDb();
	const row = db.prepare('SELECT evidence_json FROM alerts WHERE id = ?').get(id) as { evidence_json: string | null } | undefined;
	if (!row || !row.evidence_json) return undefined;
	try {
		const evidence = JSON.parse(row.evidence_json);
		return evidence?.ai_anomaly_id;
	} catch {
		return undefined;
	}
};

/**
 * Fetch the latest outcome-action for an alert (so the listing endpoint
 * can render a 'latest_outcome' badge next to the status pill).
 *
 * Returns null when the alert has no resolution row yet. The query is
 * the inverse of ``getAlertHistory``: only the most recent action whose
 * name starts with ``resolve_``.
 */
const latestOutcomeForAlert = (id: number): string | null => {
	const db = getDb();
	const row = db.prepare(`
		SELECT action FROM alert_history
		 WHERE alert_id = ? AND action LIKE 'resolve_%'
		 ORDER BY created_at DESC LIMIT 1
	`).get(id) as { action: string } | undefined;
	if (!row) return null;
	return row.action.replace(/^resolve_/, '');
};

/**
 * Anomaly type → backend Alert.type mapping. Most AI anomaly types roll
 * up to backend's 'anomaly' bucket. Domain-specific exceptions:
 *   - BALANCE_CONFLICT → 'data_issue' (it's a data-quality concern)
 */
const ANOMALY_TO_BACKEND_TYPE: Record<string, 'anomaly' | 'data_issue'> = {
	VELOCITY_SPIKE: 'anomaly',
	REPEATED_AMOUNT: 'anomaly',
	CIRCULAR_ACTIVITY: 'anomaly',
	BALANCE_CONFLICT: 'data_issue',
	IMPLAUSIBLE_TRAVEL: 'anomaly',
	ABNORMAL_FAILURE_RATE: 'anomaly',
	FAN_IN_PATTERN: 'anomaly',
	RATIO_DRIFT: 'anomaly',
	COUNTERPARTY_CONCENTRATION: 'anomaly',
	BEHAVIORAL_DISTANCE: 'anomaly',
	MULTI_ACCOUNT_LINKAGE: 'anomaly',
	GRAPH_COMMUNITY: 'anomaly',
	POST_FLAG_CHURN: 'anomaly',
};

const AI_SEVERITY_MAP: Record<string, 'low' | 'medium' | 'high' | 'critical'> = {
	LOW: 'low',
	MEDIUM: 'medium',
	HIGH: 'high',
	// AI never emits CRITICAL; escalation is encoded in advisory.followup
	// rather than in severity, but the case queue workflow can still bump
	// manually via /alerts/:id PUT if needed.
};

/**
 * Decide which backend role owns the human review for a given anomaly type.
 * The advisory.followup.action on each anomaly gives a finer-grained
 * workflow verb; this picks the ROLE for the case queue assignment.
 */
function ownerRoleFor(anomalyType: string): string {
	switch (anomalyType) {
		case 'BALANCE_CONFLICT':
			return 'area_manager';
		case 'ABNORMAL_FAILURE_RATE':
			return 'central_ops';
		case 'CIRCULAR_ACTIVITY':
		case 'FAN_IN_PATTERN':
		case 'COUNTERPARTY_CONCENTRATION':
		case 'BEHAVIORAL_DISTANCE':
		case 'MULTI_ACCOUNT_LINKAGE':
		case 'GRAPH_COMMUNITY':
		case 'POST_FLAG_CHURN':
			return 'risk_analyst';
		default:
			return 'risk_analyst';
	}
}

/**
 * Async autoGenerateAlerts — drives the alert pipeline from the AI microservice.
 *
 * For each agent:
 *   1. Pull the AI forecast (MultiForecastResponse) — used to generate
 *      liquidity alerts in the same shape as the legacy code.
 *   2. Pull the AI anomaly list (AnomalyListResponse) and persist each
 *      anomaly as a backend alert (mapped to backend's 'anomaly' or
 *      'data_issue' type via ANOMALY_TO_BACKEND_TYPE).
 *   3. Resolve any open alerts whose conditions no longer apply.
 *
 * Falls back to the legacy all-local math (`getProjectionLocal` + no
 * anomaly generation) when the AI service is unreachable; the same
 * `createOrUpgrade` semantics keep alerts from being silently dropped.
 */
const autoGenerateAlerts = async (): Promise<number> => {
	const db = getDb();
	const agents = getAllAgents() as Agent[];
	let created = 0;

	const findOpen = db.prepare(`
		SELECT id, severity FROM alerts
		WHERE agent_id = ? AND (provider_id IS ? OR provider_id = ?) AND type = ? AND status IN ('open', 'acknowledged', 'escalated')
		ORDER BY created_at DESC LIMIT 1
	`);

	const resolveAlert = db.prepare(`UPDATE alerts SET status = 'resolved', updated_at = datetime('now') WHERE id = ?`);

	const severityRank: Record<string, number> = { low: 0, medium: 1, high: 2, critical: 3 };

	const createOrUpgrade = (params: {
		agent_id: number;
		provider_id: number | null;
		type: 'liquidity' | 'anomaly' | 'data_issue';
		severity: 'low' | 'medium' | 'high' | 'critical';
		owner_role: string;
		evidence_json: string;
		recommended_action: string;
		/** Optional AI detector fields. Populated when `type` came from
		 * the AI service. Preserved through re-scans so the frontend
		 * filter chips (which group by ai_type) stay stable. */
		ai_type?: string | null;
		ai_severity?: string | null;
		ai_score?: number | null;
	}) => {
		const existing = findOpen.get(params.agent_id, params.provider_id, params.provider_id, params.type) as { id: number; severity: string } | undefined;
		if (existing) {
			const oldRank = severityRank[existing.severity] ?? 0;
			const newRank = severityRank[params.severity] ?? 0;
			if (newRank > oldRank) {
				// Severity increased — resolve old, create new
				resolveAlert.run(existing.id);
			} else {
				// Same or lower severity — update existing alert with fresh evidence
				db.prepare(`
					UPDATE alerts SET
						severity = ?,
						evidence_json = ?,
						recommended_action = ?,
						ai_type = ?,
						ai_severity = ?,
						ai_score = ?,
						updated_at = datetime('now')
					WHERE id = ?
				`).run(
					params.severity,
					params.evidence_json,
					params.recommended_action,
					params.ai_type ?? null,
					params.ai_severity ?? null,
					params.ai_score ?? null,
					existing.id,
				);
				return;
			}
		}
		createAlert({
			agent_id: params.agent_id,
			provider_id: params.provider_id,
			type: params.type,
			severity: params.severity,
			owner_role: params.owner_role,
			evidence_json: params.evidence_json,
			recommended_action: params.recommended_action,
			ai_type: params.ai_type ?? null,
			ai_severity: params.ai_severity ?? null,
			ai_score: params.ai_score ?? null,
		});
		created++;
	};

	for (const agent of agents) {
		if (agent.role !== 'agent') continue;

		// 1. Pull forecast (AI preferred, local fallback). Liquidity alerts use
		// the same shape regardless of source — the projection's exhaustion
		// minutes + balance are what matter, not which side computed them.
		const proj = !isDegraded()
			? await getProjection(agent.id)
			: getProjectionLocal(agent.id);
		if (!proj) continue;

		// ---- Liquidity alerts (unchanged shape) ----
		if (proj.shared_cash <= 0) {
			createOrUpgrade({
				agent_id: agent.id,
				provider_id: null,
				type: 'liquidity',
				severity: 'critical',
				owner_role: 'field_officer',
				evidence_json: JSON.stringify({
					shared_cash: proj.shared_cash,
					exhaustion_minutes: proj.cash_exhaustion_minutes !== null
						? Math.round(Math.max(0, proj.cash_exhaustion_minutes) * 10) / 10
						: null,
					confidence: Math.round(proj.cash_confidence * 100) / 100,
					degraded: proj._degraded === true,
					reason: proj.cash_exhaustion_minutes === null
						? 'Cash drawer is empty (no projection data — last 60 min of tx history missing or stale)'
						: 'Cash drawer is empty',
				}),
				recommended_action: 'Immediate physical cash replenishment required — shared cash drawer is empty',
			});
		} else if (proj.cash_exhaustion_minutes !== null && proj.cash_exhaustion_minutes < 60) {
			const severity = proj.cash_exhaustion_minutes < 30 ? 'critical' : 'high';
			createOrUpgrade({
				agent_id: agent.id,
				provider_id: null,
				type: 'liquidity',
				severity,
				owner_role: 'field_officer',
				evidence_json: JSON.stringify({
					shared_cash: proj.shared_cash,
					exhaustion_minutes: Math.round(proj.cash_exhaustion_minutes * 10) / 10,
					confidence: Math.round(proj.cash_confidence * 100) / 100,
					degraded: proj._degraded === true,
				}),
				recommended_action: `${severity === 'critical' ? 'Immediate' : 'Schedule'} physical cash replenishment — projected exhaustion in ${Math.round(proj.cash_exhaustion_minutes)} minutes`,
			});
		}

		for (const pp of proj.provider_projections) {
			if (pp.e_money_balance <= 0) {
				createOrUpgrade({
					agent_id: agent.id,
					provider_id: pp.provider_id,
					type: 'liquidity',
					severity: 'critical',
					owner_role: 'field_officer',
					evidence_json: JSON.stringify({
						provider: pp.display_name,
						e_money_balance: pp.e_money_balance,
						exhaustion_minutes: pp.exhaustion_minutes !== null
							? Math.round(Math.max(0, pp.exhaustion_minutes) * 10) / 10
							: null,
						confidence: Math.round(pp.confidence * 100) / 100,
						degraded: proj._degraded === true,
						reason: pp.exhaustion_minutes === null
							? `${pp.display_name} e-money is empty (no projection data — last 60 min of tx history missing or stale)`
							: `${pp.display_name} e-money is empty`,
					}),
					recommended_action: `Immediate ${pp.display_name} e-money refill required — balance is empty`,
				});
			} else if (pp.exhaustion_minutes !== null && pp.exhaustion_minutes < 60) {
				const severity = pp.exhaustion_minutes < 30 ? 'critical' : 'high';
				createOrUpgrade({
					agent_id: agent.id,
					provider_id: pp.provider_id,
					type: 'liquidity',
					severity,
					owner_role: 'field_officer',
					evidence_json: JSON.stringify({
						provider: pp.display_name,
						e_money_balance: pp.e_money_balance,
						exhaustion_minutes: Math.round(pp.exhaustion_minutes * 10) / 10,
						confidence: Math.round(pp.confidence * 100) / 100,
						degraded: proj._degraded === true,
					}),
					recommended_action: `${pp.display_name} e-money projected to exhaust in ${Math.round(pp.exhaustion_minutes)} minutes. Consider requesting ${pp.display_name} e-money refill.`,
				});
			}
		}

		// ---- Stale-data alert ----
		if (proj.data_stale) {
			createOrUpgrade({
				agent_id: agent.id,
				provider_id: null,
				type: 'anomaly',
				severity: 'medium',
				owner_role: 'risk_analyst',
				evidence_json: JSON.stringify({
					confidence: Math.round(proj.cash_confidence * 100) / 100,
					degraded: proj._degraded === true,
					reason: 'Transaction data is stale or missing — projection may be unreliable',
				}),
				recommended_action: 'Check if agent is still active. Recent transaction data is needed for reliable projection.',
			});
		}

		// 2. Pull anomalies from AI microservice and persist each.
		if (!isDegraded()) {
			const anomResp = await aiClient.getAnomalies(agent.id);
			if (anomResp && anomResp.anomalies.length > 0) {
				for (const a of anomResp.anomalies) {
					const backendType = ANOMALY_TO_BACKEND_TYPE[a.type] ?? 'anomaly';
					const severity = AI_SEVERITY_MAP[a.severity] ?? 'medium';
					const providerId = providerNameToId(a.provider_id);
					const advisory = a.advisory?.followup;
					const recommendedAction = advisory
						? `${advisory.instructions.en} (workflow: ${advisory.action}${advisory.estimated_response_minutes ? `, ETA ${advisory.estimated_response_minutes}m` : ''})`
						: 'AI-flagged anomaly — see advisory block for follow-up workflow';
					createOrUpgrade({
						agent_id: agent.id,
						provider_id: providerId ?? null,
						type: backendType,
						severity,
						owner_role: ownerRoleFor(a.type),
						evidence_json: JSON.stringify({
							ai_anomaly_id: a.anomaly_id,
							ai_type: a.type,
							ai_score: a.score,
							ai_threshold: a.threshold_used,
							ai_provider: a.provider_id,
							ai_recommendation: a.recommendation,
							ai_explanation_en: a.explanation_en,
							ai_explanation_bn: a.explanation_bn,
							ai_narrative_en: a.advisory?.narrative.en,
							ai_narrative_bn: a.advisory?.narrative.bn,
							ai_followup_action: advisory?.action,
							ai_evidence: a.evidence?.extra ?? {},
						}),
						recommended_action: recommendedAction,
						// Phase-7: surface the precise detector enum on the row
						// itself (the coarse `type` column is constrained to
						// 'anomaly'/'data_issue'/'liquidity' by the legacy
						// CHECK). The frontend reads these directly so the
						// 13-anomaly-type breakdown and filter chips work.
						ai_type: a.type,
						ai_severity: a.severity,
						ai_score: a.score,
					});
				}
			}
		}

		// 3. Resolve stale alerts whose conditions no longer apply.
		const staleAlerts = db.prepare(`
			SELECT id, type, provider_id FROM alerts
			WHERE agent_id = ? AND status IN ('open', 'acknowledged', 'escalated') AND type IN ('liquidity', 'anomaly', 'data_issue')
		`).all(agent.id) as Array<{ id: number; type: string; provider_id: number | null }>;
		for (const sa of staleAlerts) {
			let stillValid = false;
			if (sa.type === 'anomaly') {
				// AI-driven anomaly alerts are resolved only by an explicit
				// POST /resolve from a risk_analyst or admin. We do not
				// auto-resolve them on each scan because the AI may not
				// re-emit the same anomaly on the next scan (e.g. a 5-min
				// velocity spike ends after 10 minutes, but the alert
				// deserves to remain visible to the analyst).
				stillValid = true;
			} else if (sa.type === 'liquidity') {
				if (sa.provider_id === null) {
					stillValid = proj.shared_cash <= 0 ||
						(proj.cash_exhaustion_minutes !== null && proj.cash_exhaustion_minutes < 60);
				} else {
					const pp = proj.provider_projections.find(x => x.provider_id === sa.provider_id);
					stillValid = pp !== undefined && (
						pp.e_money_balance <= 0 ||
						(pp.exhaustion_minutes !== null && pp.exhaustion_minutes < 60)
					);
				}
			} else if (sa.type === 'data_issue') {
				// AI-driven data_issue alerts (e.g. BALANCE_CONFLICT) — let them
				// auto-resolve when the projection returns a healthy state.
				stillValid = false;
			}
			if (!stillValid) {
				resolveAlert.run(sa.id);
			}
		}
	}

	return created;
};

// --- Projection (run-rate math) ---

interface ProjectionResult {
	agent_id: number;
	shared_cash: number;
	cash_exhaustion_minutes: number | null;
	cash_exhaustion_at: string | null;
	cash_confidence: number;
	/**
	 * True when no transaction has been recorded for this agent in the last hour
	 * (i.e. `staleness_penalty` has hit its cap). Used to gate the "stale data"
	 * anomaly alert so that active low-volume agents do not get a false positive.
	 */
	data_stale: boolean;
	provider_projections: Array<{
		provider_id: number;
		provider_name: string;
		display_name: string;
		e_money_balance: number;
		exhaustion_minutes: number | null;
		exhaustion_at: string | null;
		confidence: number;
		net_depletion_rate: number;
	}>;
	highest_pressure: {
		type: 'shared_cash' | 'provider';
		name: string;
		exhaustion_minutes: number;
	} | null;
	/**
	 * True when the response was generated by the legacy local fallback path
	 * because the AI microservice was unreachable or returned no data. The
	 * frontend may surface a small banner "Local estimate — AI offline" when
	 * this flag is true so the operator isn't misled into trusting the AI's
	 * confidence bands during a degraded period.
	 */
	_degraded?: boolean;
	/** Optional AI-provided band metadata, surfaced when the AI path is used. */
	ai_confidence_band?: { p10: number; p50: number; p90: number; regime: 'NORMAL' | 'VOLATILE' };
}

/**
 * Legacy / fallback projection: 60-min run-rate math against the backend DB.
 * Always synchronous. Used both when the AI microservice is degraded AND as
 * the source for `persistLiquidityAlerts` when an `autoGenerateAlerts` call
 * happens while AI is down.
 */
const getProjectionLocal = (agent_id: number): ProjectionResult | null => {
	const db = getDb();

	// Get cash drawer
	const drawer = db.prepare('SELECT * FROM cash_drawer WHERE agent_id = ?').get(agent_id) as CashDrawer | undefined;
	const shared_cash = drawer ? drawer.physical_cash : 0;

	// Get all providers
	const providers = db.prepare('SELECT * FROM providers').all() as Provider[];

	// Get net flow per minute in last 1 hour
	// cash_out reduces physical cash, cash_in increases it
	const cutoff = new Date(Date.now() - 60 * 60 * 1000).toISOString().replace('T', ' ').substring(0, 19);
	const cashFlow = db.prepare(`
		SELECT
			COUNT(*) as tx_count,
			COALESCE(SUM(CASE WHEN type = 'cash_out' THEN amount ELSE 0 END), 0) as total_out,
			COALESCE(SUM(CASE WHEN type = 'cash_in' THEN amount ELSE 0 END), 0) as total_in
		FROM transactions
		WHERE agent_id = ? AND created_at >= ?
	`).get(agent_id, cutoff) as { tx_count: number; total_out: number; total_in: number };

	// Get per-provider net flow
	const perProviderFlow = db.prepare(`
		SELECT
			provider_id,
			COUNT(*) as tx_count,
			COALESCE(SUM(CASE WHEN type = 'cash_in' THEN amount ELSE 0 END), 0) as total_in,
			COALESCE(SUM(CASE WHEN type = 'cash_out' THEN amount ELSE 0 END), 0) as total_out
		FROM transactions
		WHERE agent_id = ? AND created_at >= ?
		GROUP BY provider_id
	`).all(agent_id, cutoff) as Array<{ provider_id: number; tx_count: number; total_in: number; total_out: number }>;

	const minutes_elapsed = 60;
	const net_cash_depletion_rate = minutes_elapsed > 0 ? (cashFlow.total_out - cashFlow.total_in) / minutes_elapsed : 0;
	const tx_count = cashFlow.tx_count;

	// Staleness check: reduce confidence when data is older than threshold
	const lastTx = db.prepare(`
		SELECT created_at FROM transactions WHERE agent_id = ? ORDER BY created_at DESC LIMIT 1
	`).get(agent_id) as { created_at: string } | undefined;

	let staleness_penalty = 0;
	if (lastTx) {
		const lastTime = new Date(lastTx.created_at + 'Z').getTime();
		const ageMinutes = (Date.now() - lastTime) / 60000;
		// Every 15 min of staleness past 30 min threshold drops confidence by 0.2
		if (ageMinutes > 30) {
			staleness_penalty = Math.min(Math.floor((ageMinutes - 30) / 15) * 0.2, 0.8);
		}
	} else {
		// No transactions at all — data is completely missing
		staleness_penalty = 0.8;
	}

	// Shared cash projection: cash_out - cash_in depletes physical cash
	const cash_exhaustion_minutes = net_cash_depletion_rate > 0 ? shared_cash / net_cash_depletion_rate : null;
	const cash_exhaustion_at = cash_exhaustion_minutes !== null
		? new Date(Date.now() + cash_exhaustion_minutes * 60 * 1000).toISOString()
		: null;
	const cash_confidence = Math.max(0, Math.min(tx_count / 10, 1) - staleness_penalty);

	// Per-provider projections: cash_in increases e-money, cash_out decreases it
	const provider_projections = providers.map(p => {
		const flow = perProviderFlow.find(o => o.provider_id === p.id);
		const net_e_money_depletion_rate = flow && minutes_elapsed > 0
			? (flow.total_out - flow.total_in) / minutes_elapsed
			: 0;

		const bal = db.prepare('SELECT e_money_balance FROM provider_balances WHERE agent_id = ? AND provider_id = ?').get(agent_id, p.id) as { e_money_balance: number } | undefined;
		const balance = bal ? bal.e_money_balance : 0;

		const exhaustion_minutes = net_e_money_depletion_rate > 0 ? balance / net_e_money_depletion_rate : null;
		const exhaustion_at = exhaustion_minutes !== null
			? new Date(Date.now() + exhaustion_minutes * 60 * 1000).toISOString()
			: null;

		// Per-provider staleness
		let p_staleness = 0;
		if (flow) {
			const pLastTx = db.prepare(`
				SELECT created_at FROM transactions WHERE agent_id = ? AND provider_id = ? ORDER BY created_at DESC LIMIT 1
			`).get(agent_id, p.id) as { created_at: string } | undefined;
			if (pLastTx) {
				const pAgeMinutes = (Date.now() - new Date(pLastTx.created_at + 'Z').getTime()) / 60000;
				if (pAgeMinutes > 30) {
					p_staleness = Math.min(Math.floor((pAgeMinutes - 30) / 15) * 0.2, 0.8);
				}
			} else {
				p_staleness = 0.8;
			}
		} else {
			// No transactions for this provider at all
			p_staleness = 0.8;
		}

		return {
			provider_id: p.id,
			provider_name: p.name,
			display_name: p.display_name,
			e_money_balance: balance,
			exhaustion_minutes,
			exhaustion_at,
			confidence: Math.max(0, Math.min((flow ? flow.tx_count : 0) / 6, 1) - p_staleness),
			net_depletion_rate: Math.round(net_e_money_depletion_rate * 100) / 100,
		};
	});

	// Determine highest pressure
	const allCandidates: Array<{ type: 'shared_cash' | 'provider'; name: string; exhaustion_minutes: number }> = [];
	if (cash_exhaustion_minutes !== null) {
		allCandidates.push({ type: 'shared_cash', name: 'Shared Cash', exhaustion_minutes: cash_exhaustion_minutes });
	}
	for (const pp of provider_projections) {
		if (pp.exhaustion_minutes !== null) {
			allCandidates.push({ type: 'provider', name: pp.display_name, exhaustion_minutes: pp.exhaustion_minutes });
		}
	}
	allCandidates.sort((a, b) => a.exhaustion_minutes - b.exhaustion_minutes);
	const highest_pressure = allCandidates.length > 0 ? allCandidates[0] : null;

	// "Stale" means the staleness penalty has hit its cap (no usable recent data).
	// 0.6 is the threshold where confidence has dropped below "usefully projectable".
	const data_stale = staleness_penalty >= 0.6;

	return {
		agent_id,
		shared_cash,
		cash_exhaustion_minutes,
		cash_exhaustion_at,
		cash_confidence,
		data_stale,
		provider_projections,
		highest_pressure,
		_degraded: true,
	};
};

/**
 * Map AI confidence bands (HIGH/MEDIUM/LOW/UNKNOWN) to a numeric 0..1 score.
 * Used both for `cash_confidence` and for each provider's confidence field,
 * preserving the shape of the legacy fallback.
 */
function confidenceToNumber(c: string | undefined): number {
	switch (c) {
		case 'HIGH':
			return 0.95;
		case 'MEDIUM':
			return 0.7;
		case 'LOW':
			return 0.4;
		case 'UNKNOWN':
		default:
			return 0;
	}
}

/**
 * Project an agent's liquidity forward in time. Prefers the AI microservice;
 * falls back to the legacy hand-rolled math when the service is degraded or
 * returns nothing (e.g., brand-new agent).
 *
 * Async because the AI path is async. Single caller (`apis/operations.ts:L149`)
 * already runs in an express-async-errors context so the Promise return is
 * transparent to the route handler.
 */
const getProjection = async (agent_id: number): Promise<ProjectionResult | null> => {
	if (!isDegraded()) {
		const ai = await aiClient.getForecast(agent_id);
		if (ai) {
			// Find the cash-scope forecast (shared drawer) + each provider-scope
			// forecast. Aggregate/aggregate-warning fields also flow through.
			const cash = ai.forecasts.find(f => f.scope === 'cash');
			const providers = ai.forecasts.filter(f => f.scope === 'provider');
			const aggregate = ai.forecasts.find(f => f.scope === 'aggregate');

			// Build provider_projections in the legacy shape. Translate AI's
			// provider name back to the backend's integer provider_id using
			// the cached `providerMaps.byName`.
			const provider_projections = providers.map(p => {
				const pid = providerNameToId(p.provider_id!);
				return {
					provider_id: pid ?? -1,
					provider_name: p.provider_id!,
					display_name: p.provider_id!,
					e_money_balance: p.current_balance,
					exhaustion_minutes: p.eta_minutes,
					exhaustion_at: p.eta_minutes !== null
						? new Date(Date.now() + p.eta_minutes * 60 * 1000).toISOString()
						: null,
					confidence: confidenceToNumber(p.confidence),
					net_depletion_rate: Math.round(p.burn_rate_bdt_per_min * 100) / 100,
				};
			}).filter(p => p.provider_id !== -1);

			const allCandidates: Array<{ type: 'shared_cash' | 'provider'; name: string; exhaustion_minutes: number }> = [];
			if (cash?.eta_minutes !== null && cash?.eta_minutes !== undefined) {
				allCandidates.push({ type: 'shared_cash', name: 'Shared Cash', exhaustion_minutes: cash.eta_minutes });
			}
			for (const pp of provider_projections) {
				if (pp.exhaustion_minutes !== null && pp.exhaustion_minutes !== undefined) {
					allCandidates.push({ type: 'provider', name: pp.display_name, exhaustion_minutes: pp.exhaustion_minutes });
				}
			}
			allCandidates.sort((a, b) => a.exhaustion_minutes - b.exhaustion_minutes);
			const highest_pressure = allCandidates.length > 0 ? allCandidates[0] : null;

			return {
				agent_id,
				shared_cash: cash?.current_balance ?? 0,
				cash_exhaustion_minutes: cash?.eta_minutes ?? null,
				cash_exhaustion_at: cash?.eta_minutes !== null && cash?.eta_minutes !== undefined
					? new Date(Date.now() + (cash.eta_minutes ?? 0) * 60 * 1000).toISOString()
					: null,
				cash_confidence: confidenceToNumber(cash?.confidence),
				data_stale: (ai.aggregate_warning ?? '').toLowerCase().includes('stale'),
				provider_projections,
				highest_pressure,
				_degraded: false,
				ai_confidence_band: aggregate && (aggregate.eta_p10_minutes !== null && aggregate.eta_p50_minutes !== null && aggregate.eta_p90_minutes !== null)
					? {
							p10: aggregate.eta_p10_minutes!,
							p50: aggregate.eta_p50_minutes!,
							p90: aggregate.eta_p90_minutes!,
							regime: aggregate.regime,
						}
					: undefined,
			};
		}
	}
	// AI service unavailable → legacy fallback.
	return getProjectionLocal(agent_id);
};

/**
 * §12 metrics bundle for the /admin/metrics page. Aggregates everything
 * one frontend page needs to render its 4 panels:
 *   1. Alert volume by detector (13 bars from `ai_type`)
 *   2. False-positive rate per detector (resolved_confirmed vs resolved_fp)
 *   3. Explanation coverage (% alerts with non-empty ai_explanation_en)
 *   4. Recent API latency sample (window function on transactions delta)
 *
 * Read-only — does not mutate. Returns safe defaults (0 / []) when the
 * underlying queries return nothing, so a fresh empty database renders
 * the page with zeros instead of crashing.
 */
const getMetrics = (): {
	detectorVolume: Array<{ type: string; count: number }>;
	falsePositiveRate: Array<{ type: string; total: number; false_positives: number; rate: number }>;
	explanationCoverage: { with_explanation: number; total: number; pct: number };
	latency: { sample_size: number; p50_ms: number | null; p95_ms: number | null; window_minutes: number };
	alertsByStatus: Record<string, number>;
	totals: { alerts: number; agents: number; transactions: number; providers: number };
} => {
	const db = getDb();

	// 1. Volume by detector. Uses ai_type (post-migration) and falls
	//    back to the coarse `type` bucket when ai_type is NULL — that
	//    happens for liquidity alerts and pre-migration rows.
	const volumeRows = db
		.prepare(`SELECT COALESCE(ai_type, type) AS type, COUNT(*) AS n FROM alerts GROUP BY COALESCE(ai_type, type) ORDER BY n DESC`)
		.all() as Array<{ type: string; n: number }>;

	// 2. False-positive rate per detector. Joins alerts to the latest
	//    resolve_* row in alert_history. LEFT JOIN so unresolved alerts
	//    still show up (in the 'total' count, but with 0 fp).
	const fprRows = db
		.prepare(`
			WITH last_outcome AS (
				SELECT alert_id,
					   action,
					   ROW_NUMBER() OVER (PARTITION BY alert_id ORDER BY created_at DESC) AS rn
				FROM alert_history
				WHERE action LIKE 'resolve_%'
			)
			SELECT COALESCE(a.ai_type, a.type) AS type,
				   COUNT(*) AS total,
				   SUM(CASE WHEN lo.action = 'resolve_false_positive' THEN 1 ELSE 0 END) AS fp
			FROM alerts a
			LEFT JOIN last_outcome lo ON lo.alert_id = a.id AND lo.rn = 1
			GROUP BY COALESCE(a.ai_type, a.type)
			ORDER BY total DESC
		`)
		.all() as Array<{ type: string; total: number; fp: number | null }>;

	// 3. Explanation coverage. An alert is "explained" when its
	//    evidence_json parses as an object with a non-empty
	//    ai_explanation_en string. The legacy bare-evidence map
	//    (liquidity alerts) doesn't count here — those have their own
	//    structured fields.
	const covRow = db
		.prepare(`
			SELECT
				SUM(CASE WHEN evidence_json LIKE '%"ai_explanation_en"%' THEN 1 ELSE 0 END) AS with_explanation,
				COUNT(*) AS total
			FROM alerts
			WHERE ai_type IS NOT NULL
		`)
		.get() as { with_explanation: number | null; total: number };

	// 4. API latency sample: window-function over the last 1000 tx,
	//    measuring the gap between consecutive created_at timestamps.
	//    This is a proxy for write-side latency (the AI shadow sync
	//    fan-out is the dominant cost in the bulk-seed path). When
	//    sample is too small, returns nulls.
	const latRow = db
		.prepare(`
			WITH ordered AS (
				SELECT id, created_at,
					   (julianday(created_at) - julianday(LAG(created_at) OVER (ORDER BY created_at))) * 86400 * 1000 AS delta_ms
				FROM transactions
				ORDER BY created_at DESC
				LIMIT 1000
			),
			valid AS (
				SELECT delta_ms FROM ordered WHERE delta_ms IS NOT NULL
			)
			SELECT
				(SELECT COUNT(*) FROM valid) AS n,
				(SELECT delta_ms FROM valid ORDER BY delta_ms LIMIT 1 OFFSET CAST((SELECT COUNT(*) FROM valid) * 0.5 AS INT)) AS p50,
				(SELECT delta_ms FROM valid ORDER BY delta_ms LIMIT 1 OFFSET CAST((SELECT COUNT(*) FROM valid) * 0.95 AS INT)) AS p95
		`)
		.get() as { n: number; p50: number | null; p95: number | null };

	const statusRows = db
		.prepare(`SELECT status, COUNT(*) AS n FROM alerts GROUP BY status`)
		.all() as Array<{ status: string; n: number }>;

	const totalsRow = db
		.prepare(`
			SELECT
				(SELECT COUNT(*) FROM alerts) AS alerts,
				(SELECT COUNT(*) FROM agents WHERE role = 'agent') AS agents,
				(SELECT COUNT(*) FROM transactions) AS transactions,
				(SELECT COUNT(*) FROM providers) AS providers
		`)
		.get() as { alerts: number; agents: number; transactions: number; providers: number };

	const withEx = covRow?.with_explanation ?? 0;
	const totalExpl = covRow?.total ?? 0;

	return {
		detectorVolume: (volumeRows || []).map(r => ({ type: r.type, count: r.n })),
		falsePositiveRate: (fprRows || []).map(r => ({
			type: r.type,
			total: r.total,
			false_positives: r.fp ?? 0,
			rate: r.total > 0 ? (r.fp ?? 0) / r.total : 0,
		})),
		explanationCoverage: {
			with_explanation: withEx,
			total: totalExpl,
			pct: totalExpl > 0 ? withEx / totalExpl : 0,
		},
		latency: {
			sample_size: latRow?.n ?? 0,
			p50_ms: latRow?.p50 ?? null,
			p95_ms: latRow?.p95 ?? null,
			window_minutes: 60,
		},
		alertsByStatus: Object.fromEntries((statusRows || []).map(r => [r.status, r.n])),
		totals: totalsRow || { alerts: 0, agents: 0, transactions: 0, providers: 0 },
	};
};

export {
	ROLES, Role,
	getAllAgents, getAgentById, createAgent, updateAgent, deleteAgent, findUserByPhone,
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, createAlert, updateAlertStatus, markAlertSeen, getAlertHistory, autoGenerateAlerts,
	resolveAlertWithOutcome, ai_anomaly_id_lookup, latestOutcomeForAlert,
	getProjection,
	getMetrics,
};
