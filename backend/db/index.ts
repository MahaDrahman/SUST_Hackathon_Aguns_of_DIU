import Database from 'better-sqlite3';
import colors from 'colors';
import path from 'path';

const DB_PATH = process.env.DB_PATH || path.join(__dirname, '..', '..', 'hackathon.db');

let db: Database.Database;

const init = (): void => {
	db = new Database(DB_PATH);
	db.pragma('journal_mode = WAL');
	db.pragma('foreign_keys = ON');

	db.exec(`
		CREATE TABLE IF NOT EXISTS agents (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL,
			phone TEXT UNIQUE NOT NULL,
			password TEXT NOT NULL DEFAULT '',
			role TEXT NOT NULL DEFAULT 'agent' CHECK(role IN ('admin', 'agent', 'field_officer', 'area_manager', 'central_ops', 'risk_analyst', 'customer')),
			area TEXT,
			created_at TEXT DEFAULT (datetime('now'))
		);

		CREATE TABLE IF NOT EXISTS alert_history (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			alert_id INTEGER NOT NULL REFERENCES alerts(id),
			action TEXT NOT NULL,
			actor_role TEXT,
			actor_name TEXT,
			note TEXT,
			created_at TEXT DEFAULT (datetime('now'))
		);

		CREATE TABLE IF NOT EXISTS providers (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL UNIQUE,
			display_name TEXT NOT NULL
		);

		CREATE TABLE IF NOT EXISTS cash_drawer (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			agent_id INTEGER NOT NULL UNIQUE REFERENCES agents(id),
			physical_cash REAL NOT NULL DEFAULT 0,
			updated_at TEXT DEFAULT (datetime('now'))
		);

		CREATE TABLE IF NOT EXISTS provider_balances (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			agent_id INTEGER NOT NULL REFERENCES agents(id),
			provider_id INTEGER NOT NULL REFERENCES providers(id),
			e_money_balance REAL NOT NULL DEFAULT 0,
			updated_at TEXT DEFAULT (datetime('now')),
			UNIQUE(agent_id, provider_id)
		);

		CREATE TABLE IF NOT EXISTS transactions (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			agent_id INTEGER NOT NULL REFERENCES agents(id),
			provider_id INTEGER NOT NULL REFERENCES providers(id),
			type TEXT NOT NULL CHECK(type IN ('cash_in', 'cash_out')),
			amount REAL NOT NULL,
			account_id TEXT,
			status TEXT DEFAULT 'completed' CHECK(status IN ('completed', 'pending', 'failed')),
			created_at TEXT DEFAULT (datetime('now'))
		);

		CREATE TABLE IF NOT EXISTS alerts (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			agent_id INTEGER NOT NULL REFERENCES agents(id),
			provider_id INTEGER REFERENCES providers(id),
			type TEXT NOT NULL CHECK(type IN ('liquidity', 'anomaly', 'data_issue')),
			severity TEXT NOT NULL CHECK(severity IN ('low', 'medium', 'high', 'critical')),
			status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'acknowledged', 'escalated', 'resolved')),
			owner_role TEXT,
			assigned_to TEXT,
			evidence_json TEXT,
			recommended_action TEXT,
			resolution_notes TEXT,
			created_at TEXT DEFAULT (datetime('now')),
			updated_at TEXT DEFAULT (datetime('now'))
		);
	`);

	// Migrations for existing databases
	try {
		db.exec(`ALTER TABLE agents ADD COLUMN password TEXT NOT NULL DEFAULT ''`);
	} catch { /* column may already exist */ }
	try {
		db.exec(`ALTER TABLE agents ADD COLUMN role TEXT NOT NULL DEFAULT 'agent'`);
	} catch { /* column may already exist */ }
	// Alert seen-tracking: marks whether the alert has been viewed. Alerts are
	// never deleted; the active dashboard just filters `seen = 0` for "unseen".
	try {
		db.exec(`ALTER TABLE alerts ADD COLUMN seen INTEGER NOT NULL DEFAULT 0`);
	} catch { /* column may already exist */ }
	try {
		db.exec(`ALTER TABLE alerts ADD COLUMN seen_at TEXT`);
	} catch { /* column may already exist */ }
	// Phase-5: device_hash for multi-accounting detection. Nullable; the route
	// layer fills it in via sha256(account_id + '|device_v1') if missing.
	try {
		db.exec(`ALTER TABLE transactions ADD COLUMN device_hash TEXT`);
	} catch { /* column may already exist */ }

	console.log(colors.green(`SQLite database ready at ${DB_PATH}`));
};

const getDb = (): Database.Database => {
	if (!db) {
		throw new Error('Database not initialized. Call init() first.');
	}
	return db;
};

const close = (): void => {
	if (db) {
		db.close();
		console.log(colors.yellow('Database connection closed'));
	}
};

export { init, getDb, close };
