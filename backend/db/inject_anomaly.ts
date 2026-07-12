/**
 * Inject synthetic anomaly patterns for Agent 2 / bKash so the rule-based
 * detectors have something to fire on. Used only by the e2e/integration
 * check — does NOT run automatically.
 */
import { init, getDb } from './index';
import colors from 'colors';

const seed = async () => {
	init();
	const db = getDb();
	const agentId = 2;          // Rahman Store
	const providerId = 1;       // bKash
	const now = Date.now();

	const insert = db.prepare(`
		INSERT INTO transactions (agent_id, provider_id, type, amount, account_id, created_at)
		VALUES (?, ?, ?, ?, ?, ?)
	`);

	// 6 identical cash-outs of ৳4,500 from 3 accounts in the last 28 min.
	// Triggers BOTH repeated_amount AND few_accounts cluster.
	for (let i = 0; i < 6; i++) {
		const t = new Date(now - (i * 4) * 60 * 1000);
		const ts = t.toISOString().replace('T', ' ').substring(0, 19);
		const acct = ['ACC_A', 'ACC_B', 'ACC_C'][i % 3];
		insert.run(agentId, providerId, 'cash_out', 4500, acct, ts);
	}

	// 1 very high cash-out to also fire z_score (mean ~ 4500, this is 19000).
	const t = new Date(now - 2 * 60 * 1000);
	insert.run(agentId, providerId, 'cash_out', 19000, 'ACC_OUTLIER', t.toISOString().replace('T', ' ').substring(0, 19));

	console.log(colors.green('Anomaly seed inserted for agent 2 / bKash'));
};

seed().catch(console.error);