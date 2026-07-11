/**
 * AI Shadow DB — translates backend's `hackathon.db` rows into the schema
 * the AI service expects, so the AI service can be pointed at the shadow
 * without modifying its code or breaking its tests.
 *
 * Backend DB schema (Node.js, better-sqlite3):
 *   transactions(id INT, agent_id INT, provider_id INT, type TEXT, amount REAL,
 *                account_id TEXT, status TEXT, created_at TEXT)
 *   provider_balances(id INT, agent_id INT, provider_id INT, e_money_balance REAL, updated_at)
 *   cash_drawer(id INT, agent_id INT UNIQUE, physical_cash REAL, updated_at)
 *   providers(id INT, name TEXT, display_name TEXT)
 *
 * AI service DB schema (Python, sqlite3):
 *   transactions(tx_id TEXT, agent_id TEXT, provider_id TEXT, ts TEXT, type TEXT,
 *                amount REAL, account_hash TEXT, status TEXT,
 *                sender_id TEXT, receiver_id TEXT, zone_id TEXT, customer_id TEXT)
 *   balances(agent_id TEXT, provider_id TEXT, ts TEXT, current_balance REAL)
 *   provider_feeds(provider_id TEXT, ts TEXT)
 *
 * One-way sync: backend → shadow. AI service writes ONLY to balances and
 * provider_feeds (its own tables) and is treated as read-only on the
 * `transactions`, `provider_balances`, `cash_drawer` tables.
 */
import fs from 'node:fs';
import path from 'node:path';
import Database from 'better-sqlite3';

export interface AiShadowHandles {
	conn: Database.Database;
}

let shadowConn: Database.Database | null = null;
let backendConnRef: Database.Database | null = null;

// Deterministic device_hash fallback when backend doesn't supply one. Matches
// the same algorithm used by seed.ts so the production MFS app and the demo
// seed both end up with the same hash for the same (account_id, version) pair.
import crypto from 'node:crypto';
function deriveDeviceHash(accountId: string | null | undefined): string {
	return crypto
		.createHash('sha256')
		.update(`${accountId ?? 'unknown'}|device_v1`)
		.digest('hex');
}

// The shadow DB schema mirrors AI service's expected schema
// (AI/ai-service/data_access/connection.py:SCHEMA).
const SHADOW_SCHEMA = `
CREATE TABLE IF NOT EXISTS transactions (
    tx_id          TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    type           TEXT NOT NULL,
    amount         REAL NOT NULL,
    account_hash   TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'success',
    sender_id      TEXT,
    receiver_id    TEXT,
    zone_id        TEXT,
    customer_id    TEXT,
    -- Phase-5: device_hash mirrored from backend. Nullable; the sync
    -- layer derives sha256(account_id + '|device_v1') when missing so
    -- the AI service's MULTI_ACCOUNT_LINKAGE detector always has a
    -- stable device signal in production today.
    device_hash    TEXT
);
CREATE INDEX IF NOT EXISTS ix_tx_agent_provider_ts
    ON transactions(agent_id, provider_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_sender_receiver
    ON transactions(sender_id, receiver_id);
CREATE INDEX IF NOT EXISTS ix_tx_customer_ts
    ON transactions(customer_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_zone_ts
    ON transactions(zone_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_device_hash
    ON transactions(device_hash) WHERE device_hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS balances (
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    current_balance REAL NOT NULL,
    PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE IF NOT EXISTS provider_feeds (
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    PRIMARY KEY (provider_id, ts)
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id       TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    type           TEXT NOT NULL,
    severity       TEXT NOT NULL,
    ts             TEXT NOT NULL
);
-- Phase-6: per-(agent, provider) rolling feature cache for
-- BEHAVIORAL_DISTANCE (Pattern 12). Refreshed on demand from the
-- trailing 30 days of transactions; cold-start fallback substitutes
-- cross-agent population statistics when sample_size < 30.
CREATE TABLE IF NOT EXISTS behavioral_features (
    agent_id                       TEXT NOT NULL,
    provider_id                    TEXT NOT NULL,
    as_of_date                     TEXT NOT NULL,
    mean_amount                    REAL NOT NULL,
    std_amount                     REAL NOT NULL,
    mean_hour                      REAL NOT NULL,
    std_hour                       REAL NOT NULL,
    weekday_mix                    TEXT NOT NULL,
    counterparty_concentration     REAL NOT NULL,
    sample_size                    INTEGER NOT NULL,
    computed_at                    TEXT NOT NULL,
    PRIMARY KEY (agent_id, provider_id, as_of_date)
);
CREATE INDEX IF NOT EXISTS ix_behavioral_agent_provider
    ON behavioral_features(agent_id, provider_id);
-- Phase-6: regime_log widens detector thresholds under VOLATILE
-- (Eid, salary week, festivals). Detectors 1 (velocity) and 2
-- (repeated amounts) consult this; the default is NORMAL when empty.
CREATE TABLE IF NOT EXISTS regime_log (
    agent_id    TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    regime      TEXT NOT NULL,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, provider_id, computed_at)
);
CREATE INDEX IF NOT EXISTS ix_regime_log_agent_provider
    ON regime_log(agent_id, provider_id);
-- Phase-7 (adaptive thresholds): one row per resolved AI anomaly.
-- Populated by the AI service's POST /outcomes when the backend
-- forwards an analyst's confirmed/false_positive/inconclusive
-- decision. Read by services/calibration.py to recompute per-
-- detector threshold multipliers. PRIMARY KEY on anomaly_id means
-- re-resolution overwrites the prior outcome (most recent wins).
CREATE TABLE IF NOT EXISTS anomaly_outcomes (
    anomaly_id   TEXT PRIMARY KEY,
    outcome      TEXT NOT NULL CHECK(outcome IN
                  ('confirmed', 'false_positive', 'inconclusive')),
    decided_by   TEXT,
    decided_at   TEXT NOT NULL,
    agent_id     TEXT,
    provider_id  TEXT,
    ai_type      TEXT,
    ai_score     REAL,
    ai_version   TEXT
);
CREATE INDEX IF NOT EXISTS ix_outcomes_ai_type
    ON anomaly_outcomes(ai_type, outcome);
CREATE INDEX IF NOT EXISTS ix_outcomes_decided_at
    ON anomaly_outcomes(decided_at);
-- Phase-7 (adaptive thresholds): one row per detector carrying the
-- current multiplier (1.0 = baseline; >1.0 = tighter; <1.0 = looser).
-- Multipliers are clamped to [0.5, 2.0] when written.
CREATE TABLE IF NOT EXISTS active_thresholds (
    detector_name TEXT PRIMARY KEY,
    multiplier    REAL NOT NULL,
    sample_size   INTEGER NOT NULL,
    computed_at   TEXT NOT NULL
);
`;

// Cache provider_id → name mapping (small table, lookup on every tx).
interface ProviderRow { id: number; name: string; display_name: string }
const providerCache = new Map<number, ProviderRow>();
let cacheLoaded = false;

function loadProviderCache(backendConn: Database.Database): void {
	providerCache.clear();
	const rows = backendConn.prepare('SELECT id, name, display_name FROM providers').all() as ProviderRow[];
	for (const row of rows) providerCache.set(row.id, row);
	cacheLoaded = true;
}

function providerName(id: number): string {
	if (!cacheLoaded) return '';
	const row = providerCache.get(id);
	return row ? row.name : '';
}

/**
 * Initialize the shadow DB. Idempotent — safe to call from app startup.
 * - Opens the shadow file (creating it if missing).
 * - Applies the AI schema (CREATE IF NOT EXISTS — additive).
 * - Pre-populates from backend's existing transactions (first boot only;
 *   later boots see no rows to backfill because we mirror them on write).
 */
export function initAiShadow(backendConn: Database.Database): AiShadowHandles {
	const shadowPath = process.env.AI_SHADOW_DB_PATH || path.join(process.cwd(), 'ai_shadow.db');
	// Make sure parent directory exists
	const dir = path.dirname(shadowPath);
	if (dir && !fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });

	const exists = fs.existsSync(shadowPath);
	const conn = new Database(shadowPath);
	conn.pragma('journal_mode = WAL');
	conn.pragma('foreign_keys = ON');
	conn.exec(SHADOW_SCHEMA);

	// Additive migration for shadow DBs that pre-date the Phase-6 / Phase-7
	// schema additions. CREATE TABLE IF NOT EXISTS won't add NEW tables to an
	// existing DB (it only no-ops), so we re-issue each CREATE TABLE here
	// wrapped in a try/catch that swallows "table already exists". Idempotent
	// and safe on every boot.
	for (const ddl of [
		// Phase-6
		`CREATE TABLE behavioral_features (
			agent_id TEXT NOT NULL,
			provider_id TEXT NOT NULL,
			as_of_date TEXT NOT NULL,
			mean_amount REAL NOT NULL,
			std_amount REAL NOT NULL,
			mean_hour REAL NOT NULL,
			std_hour REAL NOT NULL,
			weekday_mix TEXT NOT NULL,
			counterparty_concentration REAL NOT NULL,
			sample_size INTEGER NOT NULL,
			computed_at TEXT NOT NULL,
			PRIMARY KEY (agent_id, provider_id, as_of_date)
		)`,
		`CREATE INDEX ix_behavioral_agent_provider
			ON behavioral_features(agent_id, provider_id)`,
		`CREATE TABLE regime_log (
			agent_id TEXT NOT NULL,
			provider_id TEXT NOT NULL,
			regime TEXT NOT NULL,
			computed_at TEXT NOT NULL,
			PRIMARY KEY (agent_id, provider_id, computed_at)
		)`,
		`CREATE INDEX ix_regime_log_agent_provider
			ON regime_log(agent_id, provider_id)`,
		// Phase-7
		`CREATE TABLE anomaly_outcomes (
			anomaly_id TEXT PRIMARY KEY,
			outcome TEXT NOT NULL CHECK(outcome IN
				('confirmed', 'false_positive', 'inconclusive')),
			decided_by TEXT,
			decided_at TEXT NOT NULL,
			agent_id TEXT,
			provider_id TEXT,
			ai_type TEXT,
			ai_score REAL,
			ai_version TEXT
		)`,
		`CREATE INDEX ix_outcomes_ai_type
			ON anomaly_outcomes(ai_type, outcome)`,
		`CREATE INDEX ix_outcomes_decided_at
			ON anomaly_outcomes(decided_at)`,
		`CREATE TABLE active_thresholds (
			detector_name TEXT PRIMARY KEY,
			multiplier REAL NOT NULL,
			sample_size INTEGER NOT NULL,
			computed_at TEXT NOT NULL
		)`,
	]) {
		try {
			conn.exec(ddl);
		} catch (e: any) {
			// Expected on subsequent boots: "table X already exists".
			if (!/already exists/.test(e?.message || '')) {
				throw e;
			}
		}
	}

	shadowConn = conn;
	backendConnRef = backendConn;
	loadProviderCache(backendConn);

	if (!exists) {
		// First-boot one-shot backfill: copy all existing transactions.
		console.log('[ai-shadow] first-boot backfill from backend');
		const txs = backendConn.prepare(`
			SELECT id, agent_id, provider_id, type, amount, account_id, status, created_at, device_hash
			FROM transactions
		`).all() as Array<{
			id: number; agent_id: number; provider_id: number; type: string;
			amount: number; account_id: string | null; status: string; created_at: string;
			device_hash: string | null;
		}>;

		const insertTx = conn.prepare(`
			INSERT OR IGNORE INTO transactions
				(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status, device_hash)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
		`);
		const backfill = conn.transaction((rows: typeof txs) => {
			for (const tx of rows) {
				insertTx.run(
					`TX-${tx.id}`,
					'AG-' + String(tx.agent_id).padStart(3, '0'),
					providerName(tx.provider_id),
					tx.created_at,
					tx.type,
					tx.amount,
					tx.account_id || 'unknown',
					tx.status === 'failed' ? 'failed' : 'success',
					tx.device_hash ?? deriveDeviceHash(tx.account_id),
				);
			}
		});
		backfill(txs);

		// Initial balances snapshot (one row per (agent, provider) from
		// provider_balances, ts=now). AI's balances table is a time-series
		// snapshot — we only seed it with the current state. The bootstrapping
		// snapshot is enough for the forecaster to anchor.
		const balances = backendConn.prepare(`
			SELECT agent_id, provider_id, e_money_balance
			FROM provider_balances
		`).all() as Array<{ agent_id: number; provider_id: number; e_money_balance: number }>;
		const insertBal = conn.prepare(`
			INSERT INTO balances(agent_id, provider_id, ts, current_balance) VALUES (?, ?, ?, ?)
		`);
		const now = new Date().toISOString().slice(0, 19).replace('T', ' ');
		const balInsert = conn.transaction((rows: typeof balances) => {
			for (const b of rows) {
				insertBal.run(
					'AG-' + String(b.agent_id).padStart(3, '0'),
					providerName(b.provider_id),
					now,
					b.e_money_balance,
				);
			}
		});
		balInsert(balances);

		// Provider feed (last_update = now; AI refreshes via /data-quality)
		const insertFeed = conn.prepare(`INSERT INTO provider_feeds(provider_id, ts) VALUES (?, ?)`);
		const providers = backendConn.prepare('SELECT DISTINCT name FROM providers').all() as Array<{ name: string }>;
		for (const p of providers) {
			if (!['bkash', 'nagad', 'rocket', 'cash'].includes(p.name)) continue;
			insertFeed.run(p.name, now);
		}
	}

	return { conn };
}

/**
 * Mirror a single new backend transaction to the shadow DB.
 * Called from `createTransaction` after the backend commits.
 *
 * Idempotent via `tx_id` primary key — re-syncing the same row is a no-op.
 */
export function syncTransactionToShadow(args: {
	tx_id: number;
	agent_id: number;
	provider_id: number;
	type: 'cash_in' | 'cash_out';
	amount: number;
	account_id?: string | null;
	status: 'completed' | 'pending' | 'failed';
	created_at: string;
	device_hash?: string | null;
}): void {
	if (!shadowConn || !backendConnRef) return;
	if (!cacheLoaded) loadProviderCache(backendConnRef);
	const providerNameStr = providerName(args.provider_id);
	if (!providerNameStr) return; // unknown provider — skip (AI doesn't know it)
	const device = args.device_hash ?? deriveDeviceHash(args.account_id);
	shadowConn.prepare(`
		INSERT OR IGNORE INTO transactions
			(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status, device_hash)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
	`).run(
		`TX-${args.tx_id}`,
		'AG-' + String(args.agent_id).padStart(3, '0'),
		providerNameStr,
		args.created_at,
		args.type,
		args.amount,
		args.account_id || 'unknown',
		args.status === 'failed' ? 'failed' : 'success',
		device,
	);
}

/**
 * Refresh provider cache when admin adds a new provider via POST /providers.
 */
export function refreshAiShadowProviderCache(): void {
	if (backendConnRef) loadProviderCache(backendConnRef);
}

export function getShadowDbPath(): string {
	return process.env.AI_SHADOW_DB_PATH || path.join(process.cwd(), 'ai_shadow.db');
}
