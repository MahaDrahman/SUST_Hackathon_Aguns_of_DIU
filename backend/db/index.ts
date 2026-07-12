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

	// Phase-7: AI detector type on alerts. The existing `type` column is
	// constrained to ('liquidity', 'anomaly', 'data_issue') because that is
	// the coarse bucket the rest of the app (auto-resolve, role assignment)
	// operates on. The 13 specific detector types (VELOCITY_SPIKE,
	// REPEATED_AMOUNT, etc.) cannot live in that column without dropping the
	// CHECK constraint, which would break legacy rows. So we mirror the AI's
	// per-detector `type`, `severity`, and `score` onto three sibling columns
	// that have no CHECK constraint. The frontend reads these to power the
	// filter chips + per-detector row tinting + breakdown bars; the backend
	// uses them for the §12 metrics endpoint.
	try {
		db.exec(`ALTER TABLE alerts ADD COLUMN ai_type TEXT`);
	} catch { /* column may already exist */ }
	try {
		db.exec(`ALTER TABLE alerts ADD COLUMN ai_severity TEXT`);
	} catch { /* column may already exist */ }
	try {
		db.exec(`ALTER TABLE alerts ADD COLUMN ai_score REAL`);
	} catch { /* column may already exist */ }

	// One-shot backfill for alerts that existed BEFORE the new columns were
	// added. Walks every alert with ai_type IS NULL, parses evidence_json,
	// and copies ai_type / ai_severity / ai_score into the new columns. Safe
	// to run on every boot — once rows are populated, the WHERE clause is
	// empty and the loop is a no-op. Uses a transaction so the whole pass
	// commits atomically.
	try {
		const needBackfill = db
			.prepare('SELECT COUNT(*) AS n FROM alerts WHERE ai_type IS NULL')
			.get() as { n: number };
		if (needBackfill.n > 0) {
			const rows = db
				.prepare('SELECT id, evidence_json FROM alerts WHERE ai_type IS NULL AND evidence_json IS NOT NULL')
				.all() as Array<{ id: number; evidence_json: string }>;
			const upd = db.prepare('UPDATE alerts SET ai_type = ?, ai_severity = ?, ai_score = ? WHERE id = ?');
			const tx = db.transaction((rs: typeof rows) => {
				let updated = 0;
				for (const r of rs) {
					try {
						const ev = JSON.parse(r.evidence_json);
						if (ev && typeof ev.ai_type === 'string') {
							upd.run(ev.ai_type, ev.ai_severity ?? null, ev.ai_score ?? null, r.id);
							updated++;
						}
					} catch {
						// Malformed evidence_json — skip
					}
				}
				return updated;
			});
			const updated = tx(rows);
			if (updated > 0) {
				console.log(colors.yellow(`[migration] Backfilled ai_type/ai_severity/ai_score on ${updated} existing alerts`));
			}
		}
	} catch (e: any) {
		console.warn('[migration] ai_* backfill skipped:', e?.message ?? e);
	}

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
