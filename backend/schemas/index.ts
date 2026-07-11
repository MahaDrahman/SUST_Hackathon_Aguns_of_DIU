import { getDb } from '../db';

export interface Agent {
	id: number;
	name: string;
	area: string | null;
	phone: string | null;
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

const findUserByPhone = (phone: string) => {
	const db = getDb();
	return db.prepare('SELECT * FROM agents WHERE phone = ?').get(phone);
};

const createUser = (phone: string, name: string, password: string) => {
	const db = getDb();
	const result = db.prepare(
		'INSERT INTO agents (name, phone) VALUES (?, ?)'
	).run(name, phone);
	return result.lastInsertRowid;
};

export default { findUserByPhone, createUser };
