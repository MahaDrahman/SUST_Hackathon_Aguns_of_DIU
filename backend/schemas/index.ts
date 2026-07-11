import { getDb } from '../db';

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

const createTransaction = (agent_id: number, provider_id: number, type: 'cash_in' | 'cash_out', amount: number, account_id?: string) => {
	const db = getDb();

	const insertTx = db.prepare(`
		INSERT INTO transactions (agent_id, provider_id, type, amount, account_id)
		VALUES (?, ?, ?, ?, ?)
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

	const sign = type === 'cash_out' ? -1 : 1;
	const delta = amount * sign;

	const doTx = db.transaction((): number => {
		const r = insertTx.run(agent_id, provider_id, type, amount, account_id || null);
		upsertDrawer.run(agent_id, delta, delta);
		upsertBalance.run(agent_id, provider_id, delta, delta);
		return r.lastInsertRowid as number;
	});

	return doTx();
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

const getAlerts = (status?: string, agent_id?: number) => {
	const db = getDb();
	let sql = `SELECT a.*, ag.name AS agent_name FROM alerts a JOIN agents ag ON a.agent_id = ag.id`;
	const wheres: string[] = [];
	const vals: any[] = [];
	if (status) { wheres.push('a.status = ?'); vals.push(status); }
	if (agent_id) { wheres.push('a.agent_id = ?'); vals.push(agent_id); }
	if (wheres.length) sql += ' WHERE ' + wheres.join(' AND ');
	sql += ' ORDER BY a.created_at DESC';
	return db.prepare(sql).all(...vals);
};

const createAlert = (alert: Partial<Alert>) => {
	const db = getDb();
	const result = db.prepare(`
		INSERT INTO alerts (agent_id, provider_id, type, severity, owner_role, assigned_to, evidence_json, recommended_action)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)
	`).run(alert.agent_id, alert.provider_id || null, alert.type, alert.severity, alert.owner_role || null, alert.assigned_to || null, alert.evidence_json || null, alert.recommended_action || null);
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

const getAlertHistory = (alert_id: number) => {
	const db = getDb();
	return db.prepare('SELECT * FROM alert_history WHERE alert_id = ? ORDER BY created_at ASC').all(alert_id);
};

const autoGenerateAlerts = (): number => {
	const db = getDb();
	const agents = getAllAgents() as Agent[];
	let created = 0;

	const hasOpenAlert = db.prepare(`
		SELECT id FROM alerts
		WHERE agent_id = ? AND (provider_id IS ? OR provider_id = ?) AND type = ? AND status IN ('open', 'acknowledged', 'escalated')
		LIMIT 1
	`);

	for (const agent of agents) {
		if (agent.role !== 'agent') continue;
		const proj = getProjection(agent.id);
		if (!proj) continue;

		// Liquidity alerts for shared cash
		if (proj.cash_exhaustion_minutes !== null && proj.cash_exhaustion_minutes < 60) {
			const existing = hasOpenAlert.get(agent.id, null, null, 'liquidity');
			if (!existing) {
				const severity = proj.cash_exhaustion_minutes < 30 ? 'critical' : 'high';
				const evidence = JSON.stringify({
					shared_cash: proj.shared_cash,
					exhaustion_minutes: Math.round(proj.cash_exhaustion_minutes * 10) / 10,
					confidence: Math.round(proj.cash_confidence * 100) / 100,
				});
				createAlert({
					agent_id: agent.id,
					type: 'liquidity',
					severity,
					owner_role: 'field_officer',
					evidence_json: evidence,
					recommended_action: `${severity === 'critical' ? 'Immediate' : 'Schedule'} physical cash replenishment — projected exhaustion in ${Math.round(proj.cash_exhaustion_minutes)} minutes`,
				});
				created++;
			}
		}

		// Liquidity alerts per provider
		for (const pp of proj.provider_projections) {
			if (pp.exhaustion_minutes === null || pp.exhaustion_minutes >= 60) continue;
			const existing = hasOpenAlert.get(agent.id, pp.provider_id, pp.provider_id, 'liquidity');
			if (!existing) {
				const severity = pp.exhaustion_minutes < 30 ? 'critical' : 'high';
				const evidence = JSON.stringify({
					provider: pp.display_name,
					e_money_balance: pp.e_money_balance,
					exhaustion_minutes: Math.round(pp.exhaustion_minutes * 10) / 10,
					confidence: Math.round(pp.confidence * 100) / 100,
				});
				createAlert({
					agent_id: agent.id,
					provider_id: pp.provider_id,
					type: 'liquidity',
					severity,
					owner_role: 'field_officer',
					evidence_json: evidence,
					recommended_action: `${pp.display_name} e-money projected to exhaust in ${Math.round(pp.exhaustion_minutes)} minutes. Consider requesting ${pp.display_name} e-money refill.`,
				});
				created++;
			}
		}

		// Anomaly alert for stale/missing data
		if (proj.cash_confidence < 0.4) {
			const existing = hasOpenAlert.get(agent.id, null, null, 'anomaly');
			if (!existing) {
				const evidence = JSON.stringify({
					confidence: Math.round(proj.cash_confidence * 100) / 100,
					reason: 'Transaction data is stale or missing — projection may be unreliable',
				});
				createAlert({
					agent_id: agent.id,
					type: 'anomaly',
					severity: 'medium',
					owner_role: 'risk_analyst',
					evidence_json: evidence,
					recommended_action: 'Check if agent is still active. Recent transaction data is needed for reliable projection.',
				});
				created++;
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
}

const getProjection = (agent_id: number): ProjectionResult | null => {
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

	return {
		agent_id,
		shared_cash,
		cash_exhaustion_minutes,
		cash_exhaustion_at,
		cash_confidence,
		provider_projections,
		highest_pressure,
	};
};

export {
	ROLES, Role,
	getAllAgents, getAgentById, createAgent, updateAgent, deleteAgent, findUserByPhone,
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, createAlert, updateAlertStatus, getAlertHistory, autoGenerateAlerts,
	getProjection,
};
