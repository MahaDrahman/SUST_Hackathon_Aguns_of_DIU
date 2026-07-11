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
	const result = db.prepare(`
		INSERT INTO transactions (agent_id, provider_id, type, amount, account_id)
		VALUES (?, ?, ?, ?, ?)
	`).run(agent_id, provider_id, type, amount, account_id || null);
	return result.lastInsertRowid;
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

export {
	ROLES, Role,
	getAllAgents, getAgentById, createAgent, updateAgent, deleteAgent, findUserByPhone,
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, createAlert, updateAlertStatus, getAlertHistory,
};
