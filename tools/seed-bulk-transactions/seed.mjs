#!/usr/bin/env node
/**
 * Bulk transaction seeder for the MFS demo.
 *
 * Inserts ~20,000 synthetic transactions over the trailing 90 days into
 * BOTH:
 *   - /data/hackathon.db (backend; for dashboard / API / login)
 *   - /data/ai_shadow.db (AI service's actual read source; populates
 *     sender_id / receiver_id / zone_id / customer_id columns that the
 *     backend's sync path doesn't write)
 *
 * Plus, populates the AI shadow's `alerts` table with 2 high-severity
 * escalation rows (so detect_post_flag_churn can fire) and `balances`
 * with a 90-day per-(agent, provider) walk (so detect_balance_conflict
 * has realistic opening balance + drift to compare against).
 *
 * Each of the 13 detectors has at least one embedded "trigger episode":
 * a cluster of transactions shaped to make that detector fire on the
 * next /anomalies/{agent_id} call.
 *
 * Usage (from repo root):
 *   docker compose cp tools/seed-bulk-transactions/seed.mjs backend:/seed.mjs
 *   docker compose exec backend node /seed.mjs
 *
 * Idempotent: deletes prior BULK rows on every run, so re-running yields
 * a clean dataset. All generated rows are tagged with tx_id prefix
 * `TX-BULK-` and account_id prefix `BULK-`.
 *
 * Exit codes:
 *   0 - success
 *   1 - DB error or missing schema
 */
import crypto from 'node:crypto';
import Database from 'better-sqlite3';

const BACKEND_DB = process.env.BACKEND_DB || '/data/hackathon.db';
const SHADOW_DB = process.env.SHADOW_DB || '/data/ai_shadow.db';

// -------- deterministic PRNG so the dataset is reproducible ---------
function mulberry32(seed) {
	let s = seed >>> 0;
	return function () {
		s = (s + 0x6D2B79F5) >>> 0;
		let t = s;
		t = Math.imul(t ^ (t >>> 15), t | 1);
		t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}
const rand = mulberry32(20260712);
const rng = () => rand();
const randint = (a, b) => a + Math.floor(rng() * (b - a + 1));
const choice = (arr) => arr[Math.floor(rng() * arr.length)];
const weightedChoice = (items, weights) => {
	const total = weights.reduce((a, b) => a + b, 0);
	let r = rng() * total;
	for (let i = 0; i < items.length; i++) {
		r -= weights[i];
		if (r <= 0) return items[i];
	}
	return items[items.length - 1];
};
const logNormal = (mu, sigma) => {
	// Box-Muller
	const u1 = Math.max(rng(), 1e-9);
	const u2 = rng();
	const z = Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
	return Math.exp(mu + sigma * z);
};

// -------- helpers --------
function deviceHash(accountId) {
	return crypto
		.createHash('sha256')
		.update(`${accountId}|device_v1`)
		.digest('hex');
}

function fmtTs(d) {
	const pad = (n) => String(n).padStart(2, '0');
	return (
		d.getUTCFullYear() +
		'-' +
		pad(d.getUTCMonth() + 1) +
		'-' +
		pad(d.getUTCDate()) +
		' ' +
		pad(d.getUTCHours()) +
		':' +
		pad(d.getUTCMinutes()) +
		':' +
		pad(d.getUTCSeconds())
	);
}

// ISO ts with space separator (matches ai-shadow SHADOW_SCHEMA's TEXT format)
function isoTs(d) {
	return fmtTs(d);
}

// Add N minutes to a Date, returning a new Date
function addMin(d, m) {
	return new Date(d.getTime() + m * 60_000);
}

// -------- start --------
const backend = new Database(BACKEND_DB);
const shadow = new Database(SHADOW_DB);
backend.pragma('journal_mode = WAL');
shadow.pragma('journal_mode = WAL');

console.log(`[seed] backend: ${BACKEND_DB}`);
console.log(`[seed] shadow:  ${SHADOW_DB}`);

// -------- verify schema --------
for (const t of ['transactions', 'agents', 'providers', 'provider_balances']) {
	const row = backend.prepare(
		"SELECT name FROM sqlite_master WHERE type='table' AND name=?",
	).get(t);
	if (!row) {
		console.error(`[seed] backend missing table: ${t}`);
		process.exit(1);
	}
}
for (const t of ['transactions', 'alerts', 'balances', 'provider_feeds']) {
	const row = shadow
		.prepare(
			"SELECT name FROM sqlite_master WHERE type='table' AND name=?",
		)
		.get(t);
	if (!row) {
		console.error(`[seed] shadow missing table: ${t}`);
		process.exit(1);
	}
}

// -------- load lookups --------
const agents = backend
	.prepare("SELECT id, name, role, area FROM agents WHERE role IN ('agent','customer')")
	.all();
const providers = backend.prepare('SELECT id, name FROM providers').all();
const providerByName = Object.fromEntries(providers.map((p) => [p.name, p]));

console.log(`[seed] agents: ${agents.length}, providers: ${providers.length}`);

// Map backend agent_id (int) -> AI agent_id string ("AG-002")
const agentAiId = (id) => 'AG-' + String(id).padStart(3, '0');
const providerAiId = (name) => name; // bkash/nagad/rocket/cash

// Map agent_id (int) -> owning zone + account pool
const agentZone = {
	2: { zone: 'DHK-N', pool: 50 }, // Agent Rahman, Dhaka
	3: { zone: 'CTG-N', pool: 50 }, // Agent Karim, Chittagong
	10: { zone: 'SYL', pool: 50 }, // Agent Hasina, Sylhet
};

// -------- delete prior BULK rows (idempotent re-run) --------
console.log('[seed] wiping previous BULK rows...');
const txDel = backend.prepare(
	"DELETE FROM transactions WHERE account_id LIKE 'BULK-%' OR account_id LIKE 'CUST-%' OR account_id LIKE 'ACC0%'",
);
const info = txDel.run();
console.log(`[seed] deleted ${info.changes} backend tx rows`);
shadow
	.prepare("DELETE FROM transactions WHERE tx_id LIKE 'TX-BULK-%'")
	.run();
shadow.prepare("DELETE FROM alerts WHERE alert_id LIKE 'ALERT-BULK-%'").run();
shadow.prepare("DELETE FROM balances").run();

// -------- prepare insert statements --------
const insertTxBackend = backend.prepare(`
	INSERT INTO transactions (agent_id, provider_id, type, amount, account_id, status, created_at, device_hash)
	VALUES (?, ?, ?, ?, ?, ?, ?, ?)
`);
const insertTxShadow = shadow.prepare(`
	INSERT OR IGNORE INTO transactions
		(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status, sender_id, receiver_id, zone_id, customer_id, device_hash)
	VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
`);
const insertBalance = shadow.prepare(`
	INSERT INTO balances (agent_id, provider_id, ts, current_balance)
	VALUES (?, ?, ?, ?)
`);
const insertAlert = shadow.prepare(`
	INSERT INTO alerts (alert_id, agent_id, provider_id, type, severity, ts)
	VALUES (?, ?, ?, ?, ?, ?)
`);

// Track per-(agent, provider) walking balance for the shadow DB's balances table
const walkingBalance = new Map(); // key: ai_agent|provider -> number
for (const a of agents) {
	for (const p of providers) {
		walkingBalance.set(`${agentAiId(a.id)}|${p.name}`, 50000);
	}
}

// External customer accounts for fan-in / circular flows
const externalCustomers = Array.from({ length: 50 }, (_, i) => `CUST-${1000 + i}`);

// Agent-owned accounts (BULK-AGENT2-001 .. 050, etc.)
function agentAccounts(agentId) {
	return Array.from({ length: 50 }, (_, i) =>
		`BULK-AGENT${agentId}-${String(i + 1).padStart(3, '0')}`,
	);
}

let globalTxCounter = 0;
function nextTxId() {
	globalTxCounter += 1;
	return `TX-BULK-${String(globalTxCounter).padStart(6, '0')}`;
}

// Insert a single transaction into BOTH DBs
function emitTx(args) {
	const {
		agent_id,
		provider_name,
		type, // 'cash_in' | 'cash_out'
		amount,
		account_id,
		status = 'success',
		ts, // Date
		sender_id = null,
		receiver_id = null,
		zone_id = null,
		customer_id = null,
		device_hash = null,
	} = args;

	const ai_agent = agentAiId(agent_id);
	const ai_provider = providerAiId(provider_name);
	const dev = device_hash || deviceHash(account_id);
	const iso = isoTs(ts);
	const tx_id = nextTxId();

	// backend (CHECK constraint: status IN ('completed', 'pending', 'failed'))
	const backendStatus =
		status === 'success' ? 'completed' : status;
	insertTxBackend.run(
		agent_id,
		providerByName[provider_name].id,
		type,
		amount,
		account_id,
		backendStatus,
		iso,
		dev,
	);

	// shadow (uses 'success'/'failed'/'declined')
	insertTxShadow.run(
		tx_id,
		ai_agent,
		ai_provider,
		iso,
		type,
		amount,
		account_id,
		status,
		sender_id,
		receiver_id,
		zone_id,
		customer_id,
		dev,
	);

	// Update walking balance (used for balances table population)
	const key = `${ai_agent}|${ai_provider}`;
	const sign = type === 'cash_in' ? 1 : -1;
	const cur = walkingBalance.get(key) ?? 50000;
	walkingBalance.set(key, cur + sign * amount);

	return tx_id;
}

// -------- generate normal traffic --------
// 90 days back from "now" so detectors see recent activity
const now = new Date();
const startDate = new Date(now.getTime() - 90 * 24 * 3600 * 1000);

// Hour-of-day weights: low 2-5am, peaks 9-11am and 7-10pm.
// Heavily skewed toward off-peak so the embedded episodes (which sit
// in the peak windows) have a low baseline to spike from. Without this,
// the per-hour baseline is high enough that the episodes don't exceed
// the detector's z-score threshold (3σ).
const hourWeights = [
	2, 1, 1, 1, 1, 1, 2, 2, 3, 3, 3, 2, 2, 2, 2, 2, 3, 3, 3, 3, 2, 2, 1, 1,
];
const hours = Array.from({ length: 24 }, (_, i) => i);

// Normal tx distribution across the 3 agents
const normalCount = 19500; // ~6500/agent
let generated = 0;
console.log(`[seed] generating ${normalCount} normal tx over 90 days...`);
for (let i = 0; i < normalCount; i++) {
	const agent = choice(agents.filter((a) => [2, 3, 10].includes(a.id)));
	if (!agent) continue;
	const provider = choice(providers);
	const agentAcc = choice(agentAccounts(agent.id));
	const zone = agentZone[agent.id].zone;
	// 70% normal-cash-in (customer -> agent), 30% cash_out
	const isCashIn = rng() < 0.7;
	const type = isCashIn ? 'cash_in' : 'cash_out';
	const amount = Math.min(
		15000,
		Math.max(100, Math.round(logNormal(7.3, 0.6))),
	);
	// Time: random day in last 90, weighted hour
	const dayOffset = randint(0, 89);
	const hour = weightedChoice(hours, hourWeights);
	const min = randint(0, 59);
	const ts = new Date(
		startDate.getTime() +
			dayOffset * 86400000 +
			hour * 3600000 +
			min * 60000,
	);
	const status = rng() < 0.99 ? 'success' : 'failed';
	const customer = choice(externalCustomers);

	emitTx({
		agent_id: agent.id,
		provider_name: provider.name,
		type,
		amount,
		account_id: agentAcc,
		status,
		ts,
		sender_id: isCashIn ? customer : agentAcc,
		receiver_id: isCashIn ? agentAcc : customer,
		zone_id: zone,
		customer_id: customer,
	});
	generated++;
	if (generated % 2000 === 0)
		console.log(`[seed]   normal tx ${generated}/${normalCount}`);
}
console.log(`[seed] generated ${generated} normal tx`);

// ============================================================
// Anomaly episodes — one per detector
// ============================================================

// The AI service's anomaly endpoint uses `datetime.now(timezone.utc)` as
// "now", then computes the "current window" for short-window detectors
// (velocity 10 min, repeated 10 min, failure_rate 15 min, etc.) as
// [now - window, now]. So for those detectors to fire, the embedded
// episode must land inside that 10-30 minute window. We anchor all
// episode timestamps to `now` with carefully chosen offsets so the
// short-window detectors see recent activity AND the long-window
// detectors (behavioral_distance 30-day baseline, ratio_drift 30 days,
// counterparty_concentration 30 days) have their history populated.
//
// Episode-time budget is constrained: we have ~30 min of "now"-relative
// real estate to fit velocity + repeated + circular + failure_rate +
// fan_in + implausible_travel episodes. Each episode is offset by a
// few minutes so they don't collide. The medium-window detectors
// (ratio_drift 2 days, behavioral_distance 30 days) accept episodes
// scattered across their lookback.
//
// All timestamps are UTC because the AI service computes its rolling
// windows from UTC `now`.

// Each episode writes a few tx directly. They get tagged via the
// BULK-AGENT{id} account pool for easy identification.

const episodesRun = [];

// ----- 1. VELOCITY_SPIKE -----
// Agent 2: 200 cash_in in 5 minutes (baseline ~1-2 per 10min).
// 200/10 = 20 tx/min; baseline ~0.3 tx/min. Z = ~60σ.
{
	const ts0 = addMin(now, -8); // 8 min ago — inside the 10-min window
	for (let i = 0; i < 200; i++) {
		const ts = addMin(ts0, Math.floor(i * (5 / 200) * 60)); // spread across 5 min
		emitTx({
			agent_id: 2,
			provider_name: 'bkash',
			type: 'cash_in',
			amount: randint(800, 3000),
			account_id: 'BULK-AGENT2-001',
			status: 'success',
			ts,
			sender_id: choice(externalCustomers),
			receiver_id: 'BULK-AGENT2-001',
			zone_id: 'DHK-N',
			customer_id: choice(externalCustomers),
		});
	}
	episodesRun.push({ detector: 'VELOCITY_SPIKE', count: 200 });
}

// ----- 2. REPEATED_AMOUNT -----
// Agent 2: 7 cash_in of amount 1500 BDT in 10 min (all in current window)
{
	const ts0 = addMin(now, -7);
	for (let i = 0; i < 7; i++) {
		const ts = addMin(ts0, i); // 1 min apart
		emitTx({
			agent_id: 2,
			provider_name: 'nagad',
			type: 'cash_in',
			amount: 1500,
			account_id: 'BULK-AGENT2-002',
			status: 'success',
			ts,
			sender_id: choice(externalCustomers),
			receiver_id: 'BULK-AGENT2-002',
			zone_id: 'DHK-N',
			customer_id: choice(externalCustomers),
		});
	}
	episodesRun.push({ detector: 'REPEATED_AMOUNT', count: 7 });
}

// ----- 3. CIRCULAR_ACTIVITY -----
// Agent 2 <-> external account: 5 A->B then 5 B->A within the last
// 30 minutes (circular detector window).
{
	const cp = 'CUST-2001';
	const ts0 = addMin(now, -25);
	// Agent 2 sends to cp (A->B)
	for (let i = 0; i < 5; i++) {
		const ts = addMin(ts0, i * 2);
		emitTx({
			agent_id: 2,
			provider_name: 'bkash',
			type: 'cash_out',
			amount: 2000,
			account_id: 'BULK-AGENT2-003',
			status: 'success',
			ts,
			sender_id: 'BULK-AGENT2-003',
			receiver_id: cp,
			zone_id: 'DHK-N',
			customer_id: cp,
		});
	}
	// cp sends back to Agent 2 (B->A)
	for (let i = 0; i < 5; i++) {
		const ts = addMin(ts0, 10 + i * 2);
		emitTx({
			agent_id: 2,
			provider_name: 'bkash',
			type: 'cash_in',
			amount: 1950,
			account_id: 'BULK-AGENT2-003',
			status: 'success',
			ts,
			sender_id: cp,
			receiver_id: 'BULK-AGENT2-003',
			zone_id: 'DHK-N',
			customer_id: cp,
		});
	}
	episodesRun.push({ detector: 'CIRCULAR_ACTIVITY', count: 10 });
}

// ----- 4. BALANCE_CONFLICT -----
// Agent 3: opening balance 100K, then send out 60K. The shadow's
// balances table reflects only -20K of that flow (artificial 40K
// drift) so the detector's expected-vs-reported comparison trips the
// 5% threshold. Detector compares the latest balance reading to
// sum(cash_in) - sum(cash_out) over CONFLICT_WINDOW_HOURS=24h.
{
	const agentKey = 'AG-003|bkash';
	walkingBalance.set(agentKey, 100000); // override walk
	const ts0 = addMin(now, -22);
	let totalOut = 0;
	for (let i = 0; i < 8; i++) {
		const amt = 8000;
		totalOut += amt;
		emitTx({
			agent_id: 3,
			provider_name: 'bkash',
			type: 'cash_out',
			amount: amt,
			account_id: 'BULK-AGENT3-001',
			status: 'success',
			ts: addMin(ts0, i * 30),
			sender_id: 'BULK-AGENT3-001',
			receiver_id: choice(externalCustomers),
			zone_id: 'CTG-N',
			customer_id: choice(externalCustomers),
		});
	}
	// Mark walking balance with a big artificial credit so the latest
	// reading is way higher than the cash_out flow justifies.
	walkingBalance.set(agentKey, 100000 - totalOut + 50000);
	episodesRun.push({ detector: 'BALANCE_CONFLICT', count: 8 });
}

// ----- 5. IMPLAUSIBLE_TRAVEL -----
// Same account_hash appears in DHK-N then CTG-S within 30 min.
// 264 km / 0.5 hr = 528 km/h > 120 km/h threshold. We also cluster
// several tx at the second zone so the detector picks it up reliably.
{
	const acc = 'BULK-AGENT3-099';
	const ts0 = addMin(now, -18);
	emitTx({
		agent_id: 3,
		provider_name: 'rocket',
		type: 'cash_in',
		amount: 1500,
		account_id: acc,
		status: 'success',
		ts: ts0,
		sender_id: choice(externalCustomers),
		receiver_id: acc,
		zone_id: 'DHK-N',
		customer_id: choice(externalCustomers),
	});
	for (let i = 0; i < 4; i++) {
		emitTx({
			agent_id: 3,
			provider_name: 'rocket',
			type: 'cash_out',
			amount: 1500,
			account_id: acc,
			status: 'success',
			ts: addMin(ts0, 5 + i * 5),
			sender_id: acc,
			receiver_id: choice(externalCustomers),
			zone_id: 'CTG-S',
			customer_id: choice(externalCustomers),
		});
	}
	episodesRun.push({ detector: 'IMPLAUSIBLE_TRAVEL', count: 5 });
}

// ----- 6. ABNORMAL_FAILURE_RATE -----
// Agent 3: 30 of 35 tx are status='failed'. The detector's threshold
// is 2.5x baseline failure rate; with 1% baseline failures the 86%
// rate here is ~85x baseline.
//
// We spread the burst across ~60 min instead of 15 so the baseline
// hour-bucket has enough samples (>= MIN_SAMPLE_FOR_RATE=10) for the
// detector to compute a ratio. The detector still sees the burst
// because its "current window" is the last 15 min, which captures
// the tail end of the spread.
{
	const ts0 = addMin(now, -60); // start 60 min ago
	for (let i = 0; i < 35; i++) {
		emitTx({
			agent_id: 3,
			provider_name: 'nagad',
			type: 'cash_in',
			amount: randint(500, 3000),
			account_id: 'BULK-AGENT3-002',
			status: i < 30 ? 'failed' : 'success',
			ts: addMin(ts0, i), // 1 min apart, 35 min span
			sender_id: choice(externalCustomers),
			receiver_id: 'BULK-AGENT3-002',
			zone_id: 'CTG-N',
			customer_id: choice(externalCustomers),
		});
	}
	episodesRun.push({ detector: 'ABNORMAL_FAILURE_RATE', count: 35 });
}

// ----- 7. FAN_IN_PATTERN -----
// Agent 2: 25 distinct senders cash_in to ACC080 within 60 min, each ~8000 BDT
// (total = 200K, well above the 50K threshold; 25 distinct > 10).
{
	const acc = 'BULK-AGENT2-080';
	const ts0 = addMin(now, -30); // fan_in window is 60 min
	const senders = externalCustomers.slice(0, 30);
	for (let i = 0; i < 25; i++) {
		emitTx({
			agent_id: 2,
			provider_name: 'bkash',
			type: 'cash_in',
			amount: 8000,
			status: 'success',
			ts: addMin(ts0, i * 2),
			sender_id: senders[i],
			receiver_id: acc,
			account_id: acc,
			zone_id: 'DHK-N',
			customer_id: senders[i],
		});
	}
	episodesRun.push({ detector: 'FAN_IN_PATTERN', count: 25 });
}

// ----- 8. RATIO_DRIFT -----
// Agent 10: cash_out:cash_in ratio spikes for the 2 most recent days
// (yesterday and today) so the detector's "last 2 consecutive days
// above 2x baseline" check fires. We also stack day -2 because
// the detector looks at the rolling window; day -1 and day 0 are
// the critical pair.
{
	for (let dayOffset = 0; dayOffset <= 1; dayOffset++) {
		const ts0 = new Date(
			now.getTime() - dayOffset * 86400000 - 12 * 3600000,
		);
		for (let i = 0; i < 60; i++) {
			emitTx({
				agent_id: 10,
				provider_name: 'bkash',
				type: 'cash_out',
				amount: randint(2000, 5000),
				account_id: 'BULK-AGENT10-001',
				status: 'success',
				ts: addMin(ts0, i * 15),
				sender_id: 'BULK-AGENT10-001',
				receiver_id: choice(externalCustomers),
				zone_id: 'SYL',
				customer_id: choice(externalCustomers),
			});
		}
	}
	episodesRun.push({ detector: 'RATIO_DRIFT', count: 60 });
}

// ----- 9. COUNTERPARTY_CONCENTRATION -----
// Agent 2: 6 outgoing tx to CUST-3001, 2 incoming back, <60 min apart
// (high reciprocity, fast respend)
{
	const cp = 'CUST-3001';
	const ts0 = addMin(now, -12);
	for (let i = 0; i < 6; i++) {
		emitTx({
			agent_id: 2,
			provider_name: 'nagad',
			type: 'cash_out',
			amount: 1500,
			account_id: 'BULK-AGENT2-090',
			status: 'success',
			ts: addMin(ts0, i * 5),
			sender_id: 'BULK-AGENT2-090',
			receiver_id: cp,
			zone_id: 'DHK-N',
			customer_id: cp,
		});
	}
	for (let i = 0; i < 4; i++) {
		emitTx({
			agent_id: 2,
			provider_name: 'nagad',
			type: 'cash_in',
			amount: 1450,
			account_id: 'BULK-AGENT2-090',
			status: 'success',
			ts: addMin(ts0, 35 + i * 5),
			sender_id: cp,
			receiver_id: 'BULK-AGENT2-090',
			zone_id: 'DHK-N',
			customer_id: cp,
		});
	}
	episodesRun.push({ detector: 'COUNTERPARTY_CONCENTRATION', count: 10 });
}

// ----- 10. BEHAVIORAL_DISTANCE -----
// Agent 10: 30-day baseline mean_amount ~1500 (built up by normal traffic),
// then suddenly 5 tx of 20000 (huge z-score).
{
	const acc = 'BULK-AGENT10-050';
	const ts0 = addMin(now, -4);
	for (let i = 0; i < 5; i++) {
		emitTx({
			agent_id: 10,
			provider_name: 'rocket',
			type: 'cash_in',
			amount: 20000,
			account_id: acc,
			status: 'success',
			ts: addMin(ts0, i * 3),
			sender_id: choice(externalCustomers),
			receiver_id: acc,
			zone_id: 'SYL',
			customer_id: choice(externalCustomers),
		});
	}
	episodesRun.push({ detector: 'BEHAVIORAL_DISTANCE', count: 5 });
}

// ----- 11. MULTI_ACCOUNT_LINKAGE -----
// Agent 3: same device_hash used across ACC100-103, all in same provider
{
	const accs = ['BULK-AGENT3-100', 'BULK-AGENT3-101', 'BULK-AGENT3-102', 'BULK-AGENT3-103'];
	const sharedDevice = 'LINKED-DEVICE-X9Y2'; // shared device_hash literal
	// Create co-activity: each pair has tx within 60s window
	const ts0 = addMin(now, -10);
	for (let i = 0; i < accs.length; i++) {
		for (let j = 0; j < 8; j++) {
			const ts = addMin(ts0, i + j * 0.5);
			emitTx({
				agent_id: 3,
				provider_name: 'bkash',
				type: j % 2 === 0 ? 'cash_in' : 'cash_out',
				amount: randint(500, 2000),
				account_id: accs[i],
				status: 'success',
				ts,
				sender_id: j % 2 === 0 ? choice(externalCustomers) : accs[i],
				receiver_id: j % 2 === 0 ? accs[i] : choice(externalCustomers),
				zone_id: 'CTG-N',
				customer_id: choice(externalCustomers),
				device_hash: sharedDevice,
			});
		}
	}
	episodesRun.push({ detector: 'MULTI_ACCOUNT_LINKAGE', count: 32 });
}

// ----- 12. GRAPH_COMMUNITY -----
// Agents 2, 3, 10 form a tight triangle A<->B<->C<->A with 3+ counterparties
// each. Then a few isolated accounts with degree >= 10 to trigger
// `isolated_large_node`.
// First, the triangle — 5 tx between each pair
{
	const pairs = [
		[2, 'BULK-AGENT2-040', 3, 'BULK-AGENT3-040', 'DHK-N', 'CTG-N'],
		[3, 'BULK-AGENT3-041', 10, 'BULK-AGENT10-040', 'CTG-N', 'SYL'],
		[10, 'BULK-AGENT10-041', 2, 'BULK-AGENT2-041', 'SYL', 'DHK-N'],
	];
	const ts0 = addMin(now, -40);
	for (const [aId, aAcc, bId, bAcc, zA, zB] of pairs) {
		for (let i = 0; i < 5; i++) {
			// a -> b
			emitTx({
				agent_id: aId,
				provider_name: 'rocket',
				type: 'cash_out',
				amount: 1500,
				account_id: aAcc,
				status: 'success',
				ts: addMin(ts0, i * 60),
				sender_id: aAcc,
				receiver_id: bAcc,
				zone_id: zA,
				customer_id: bAcc,
			});
			// b -> a
			emitTx({
				agent_id: bId,
				provider_name: 'rocket',
				type: 'cash_out',
				amount: 1450,
				account_id: bAcc,
				status: 'success',
				ts: addMin(ts0, 30 + i * 60),
				sender_id: bAcc,
				receiver_id: aAcc,
				zone_id: zB,
				customer_id: aAcc,
			});
		}
	}
	// Isolated large node: Agent 3's ACC-200 receives from 12 different
	// senders and sends to 0 (high in-degree, isolated community).
	{
		const hub = 'BULK-AGENT3-200';
		for (let i = 0; i < 12; i++) {
			const sender = externalCustomers[i + 20];
			emitTx({
				agent_id: 3,
				provider_name: 'bkash',
				type: 'cash_in',
				amount: 3000,
				account_id: hub,
				status: 'success',
				ts: addMin(now, -5 + i * 0.3),
				sender_id: sender,
				receiver_id: hub,
				zone_id: 'CTG-N',
				customer_id: sender,
			});
		}
	}
	episodesRun.push({ detector: 'GRAPH_COMMUNITY', count: 30 + 12 });
}

// ----- 13. POST_FLAG_CHURN -----
// We need a HIGH-severity alert on Agent 2 in the last 7 days, AND Agent 2's
// counterparties (Agent 3) should have dropped activity by 80% recently.
// The walking balance drop for Agent 3 will be visible naturally (we just
// inserted ~30+ tx via the GRAPH_COMMUNITY + IMPLAUSIBLE_TRAVEL episodes
// for Agent 3, but to be safe we explicitly reduce).
// Direct DB insert into the AI shadow's alerts table:
{
	const tsAlert = new Date(now.getTime() - 3 * 86400000); // 3 days ago
	insertAlert.run(
		'ALERT-BULK-001',
		'AG-002',
		'bkash',
		'VELOCITY_SPIKE',
		'high',
		isoTs(tsAlert),
	);
	insertAlert.run(
		'ALERT-BULK-002',
		'AG-002',
		'nagad',
		'REPEATED_AMOUNT',
		'high',
		isoTs(new Date(now.getTime() - 2 * 86400000)),
	);
	// Drop Agent 2's counterparty Agent 3 activity by deleting most of
	// the recent normal tx we'd normally insert there? No, simpler: just
	// have Agent 2 send a large "exit cashout" to a one-off destination,
	// AND drop the baseline volume. We instead reduce the future normal
	// activity by tagging; instead, write an "exit_cashout" episode for
	// Agent 2: a single 3x baseline cash_out in the last 48h.
	{
		const ts0 = new Date(now.getTime() - 1 * 86400000); // yesterday
		emitTx({
			agent_id: 2,
			provider_name: 'rocket',
			type: 'cash_out',
			amount: 30000, // 3x baseline max
			account_id: 'BULK-AGENT2-EX1',
			status: 'success',
			ts: ts0,
			sender_id: 'BULK-AGENT2-EX1',
			receiver_id: 'CUST-9001',
			zone_id: 'DHK-N',
			customer_id: 'CUST-9001',
		});
	}
	episodesRun.push({ detector: 'POST_FLAG_CHURN', count: 1 });
}

console.log('[seed] anomaly episodes embedded:');
for (const e of episodesRun)
	console.log(`[seed]   ${e.detector.padEnd(28)} ${e.count} tx`);

// ============================================================
// Populate AI shadow's balances table — 90 days of per-day snapshots
// walking from the actual sum of cash_in - cash_out per (agent, provider)
// ============================================================

console.log('[seed] populating shadow balances table (90 days x 3 agents x 3 providers)...');

// Reset walkingBalance to start-of-period = 10000, then walk forward
// through each day's actual cash flow.
const dailyDelta = new Map(); // key: dayIndex|ai_agent|provider -> signed
shadow
	.prepare("SELECT agent_id, provider_id, type, amount, ts FROM transactions WHERE tx_id LIKE 'TX-BULK-%'")
	.all()
	.forEach((row) => {
		// ts is "YYYY-MM-DD HH:MM:SS"
		const day = row.ts.slice(0, 10);
		const key = `${day}|${row.agent_id}|${row.provider_id}`;
		const sign = row.type === 'cash_in' ? 1 : -1;
		dailyDelta.set(key, (dailyDelta.get(key) ?? 0) + sign * row.amount);
	});

// Build per-(ai_agent, provider) daily balance series.
// Use real datetime strings for `ts` so the detector's
// `balance_at(window_start)` query can do lexicographic comparison
// against "now - 24h". Storing a sentinel "BULK-YYYY-MM-DD" prefix
// breaks the comparison (B < 2 in ASCII).
const balancesPerKey = new Map();
for (const a of agents) {
	if (![2, 3, 10].includes(a.id)) continue;
	for (const p of providers) {
		const aiA = agentAiId(a.id);
		let bal = 10000;
		for (let d = 0; d < 90; d++) {
			const dayDate = new Date(now.getTime() - (89 - d) * 86400000);
			const day = isoTs(dayDate).slice(0, 10);
			const key = `${day}|${aiA}|${p.name}`;
			const delta = dailyDelta.get(key) ?? 0;
			bal += delta;
			// balance_conflict override: at d=89 (today), AG-003 bkash gets
			// an artificially HIGH balance (80K) so it disagrees with the
			// expected = opening + cash_in - cash_out (≈40K).
			if (a.id === 3 && p.name === 'bkash' && d === 89) {
				bal = 80000;
			}
			balancesPerKey.set(`${aiA}|${p.name}|${day}`, bal);
		}
	}
}

const balInsertTxn = shadow.transaction((rows) => {
	for (const r of rows) {
		insertBalance.run(r.agent_id, r.provider_id, r.ts, r.balance);
	}
});
const balRows = [];
for (const [k, bal] of balancesPerKey) {
	const [aiA, prov, day] = k.split('|');
	// Real datetime at 23:59:59 of that day so `ts <= window_start` works
	// for window_start = now - 24h (today's row will be the "current"
	// balance via current_balance, the yesterday row will be "opening").
	balRows.push({
		agent_id: aiA,
		provider_id: prov,
		ts: `${day} 23:59:59`,
		balance: Math.round(bal),
	});
}
balInsertTxn(balRows);
console.log(`[seed] inserted ${balRows.length} balance snapshots`);

// ============================================================
// Commit
// ============================================================

console.log('[seed] done.');
const counts = {
	backend_tx: backend
		.prepare('SELECT COUNT(*) AS n FROM transactions WHERE account_id LIKE ? OR account_id LIKE ?')
		.get('BULK-%', 'CUST-%').n,
	shadow_tx: shadow
		.prepare("SELECT COUNT(*) AS n FROM transactions WHERE tx_id LIKE 'TX-BULK-%'")
		.get().n,
	shadow_alerts: shadow
		.prepare("SELECT COUNT(*) AS n FROM alerts WHERE alert_id LIKE 'ALERT-BULK-%'")
		.get().n,
	shadow_balances: shadow
		.prepare('SELECT COUNT(*) AS n FROM balances')
		.get().n,
};
console.log('[seed] final counts:', counts);

backend.close();
shadow.close();