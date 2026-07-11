import { init, getDb } from './index';
import colors from 'colors';
import bc from 'bcrypt';

const reseed = async () => {
	init();
	const db = getDb();

	// Clear existing data (child tables first to avoid FK violations)
	db.exec('PRAGMA foreign_keys = OFF');
	db.exec('DELETE FROM transactions');
	db.exec('DELETE FROM alert_history');
	db.exec('DELETE FROM alerts');
	db.exec('DELETE FROM provider_balances');
	db.exec('DELETE FROM cash_drawer');
	db.exec('DELETE FROM agents');
	db.exec('DELETE FROM providers');
	db.exec('DELETE FROM sqlite_sequence');
	db.exec('PRAGMA foreign_keys = ON');

	const hash = await bc.hash('password123', 10);

	// Providers
	db.prepare('INSERT INTO providers (name, display_name) VALUES (?, ?)').run('bkash', 'bKash');
	db.prepare('INSERT INTO providers (name, display_name) VALUES (?, ?)').run('nagad', 'Nagad');
	db.prepare('INSERT INTO providers (name, display_name) VALUES (?, ?)').run('rocket', 'Rocket');

	// Stakeholders
	const insertAgent = db.prepare('INSERT INTO agents (name, phone, password, role, area) VALUES (?, ?, ?, ?, ?)');
	insertAgent.run('Admin User', 'admin', hash, 'admin', 'Dhaka');
	insertAgent.run('Rahman Store', '01710000001', hash, 'agent', 'Mirpur, Dhaka');
	insertAgent.run('Karim Enterprise', '01710000002', hash, 'agent', 'Agrabad, Chittagong');
	insertAgent.run('Hasina Digital', '01710000009', hash, 'agent', 'Sylhet City');
	insertAgent.run('Jamal Brothers', '01710000010', hash, 'agent', 'Uttara, Dhaka');
	insertAgent.run('Shamim Traders', '01710000011', hash, 'agent', 'Kushtia');
	insertAgent.run('Fatima Begum', '01710000003', hash, 'field_officer', 'Dhaka');
	insertAgent.run('Hasan Ali', '01710000004', hash, 'area_manager', 'Dhaka');
	insertAgent.run('Operations Team', '01710000005', hash, 'central_ops', null);
	insertAgent.run('Risk Analyst', '01710000006', hash, 'risk_analyst', null);
	insertAgent.run('Customer Shafiq', '01710000007', hash, 'customer', 'Dhaka');
	insertAgent.run('Customer Nasima', '01710000008', hash, 'customer', 'Dhaka');

	// Cash drawer for agents (ids 2-6)
	const insertDrawer = db.prepare('INSERT OR IGNORE INTO cash_drawer (agent_id, physical_cash) VALUES (?, ?)');
	insertDrawer.run(2, 50000);  // Rahman
	insertDrawer.run(3, 30000);  // Karim
	insertDrawer.run(4, 20000);  // Hasina
	insertDrawer.run(5, 75000);  // Jamal
	insertDrawer.run(6, 15000);  // Shamim

	// Provider balances
	const insertBal = db.prepare('INSERT OR IGNORE INTO provider_balances (agent_id, provider_id, e_money_balance) VALUES (?, ?, ?)');
	insertBal.run(2, 1, 80000); insertBal.run(2, 2, 20000); insertBal.run(2, 3, 5000);
	insertBal.run(3, 1, 40000); insertBal.run(3, 2, 10000);
	insertBal.run(4, 1, 30000); insertBal.run(4, 2, 15000); insertBal.run(4, 3, 8000);
	insertBal.run(5, 1, 120000); insertBal.run(5, 2, 45000); insertBal.run(5, 3, 20000);
	insertBal.run(6, 1, 10000); insertBal.run(6, 2, 5000);

	// Fresh transactions for last hour — to make projections work now
	const insertTx = db.prepare('INSERT INTO transactions (agent_id, provider_id, type, amount, account_id, created_at) VALUES (?, ?, ?, ?, ?, ?)');
	const now = Date.now();

	// Agent 2 (Rahman) — heavy bKash cash-out pressure with some cash-in
	for (let i = 0; i < 8; i++) {
		const t = new Date(now - i * 300000); // every 5 min
		const ts = t.toISOString().replace('T', ' ').substring(0, 19);
		insertTx.run(2, 1, 'cash_out', 4000 + Math.floor(Math.random() * 2000), 'ACC' + String(100 + i), ts);
	}
	insertTx.run(2, 1, 'cash_in', 15000, 'ACC200', new Date(now - 2 * 60000).toISOString().replace('T', ' ').substring(0, 19));
	insertTx.run(2, 2, 'cash_out', 1000, 'ACC300', new Date(now - 10 * 60000).toISOString().replace('T', ' ').substring(0, 19));

	// Agent 3 (Karim) — moderate activity
	for (let i = 0; i < 4; i++) {
		const t = new Date(now - i * 600000);
		insertTx.run(3, 1, 'cash_out', 3000 + Math.floor(Math.random() * 1000), 'ACC' + String(400 + i), t.toISOString().replace('T', ' ').substring(0, 19));
	}

	// Agent 4 (Hasina) — low activity
	insertTx.run(4, 1, 'cash_out', 2000, 'ACC500', new Date(now - 20 * 60000).toISOString().replace('T', ' ').substring(0, 19));
	insertTx.run(4, 2, 'cash_in', 5000, 'ACC501', new Date(now - 15 * 60000).toISOString().replace('T', ' ').substring(0, 19));

	// Agent 5 (Jamal) — high volume
	for (let i = 0; i < 12; i++) {
		const t = new Date(now - i * 300000);
		const ts = t.toISOString().replace('T', ' ').substring(0, 19);
		insertTx.run(5, 1, 'cash_out', 5000 + Math.floor(Math.random() * 5000), 'ACC' + String(600 + i), ts);
	}
	insertTx.run(5, 2, 'cash_out', 3000, 'ACC700', new Date(now - 5 * 60000).toISOString().replace('T', ' ').substring(0, 19));
	insertTx.run(5, 3, 'cash_in', 20000, 'ACC701', new Date(now - 3 * 60000).toISOString().replace('T', ' ').substring(0, 19));

	// Agent 6 (Shamim) — very low
	insertTx.run(6, 1, 'cash_out', 1000, 'ACC800', new Date(now - 45 * 60000).toISOString().replace('T', ' ').substring(0, 19));

	// Seed sample alerts so the dashboard isn't empty on first load
	const insertAlert = db.prepare('INSERT INTO alerts (agent_id, provider_id, type, severity, status, owner_role, evidence_json, recommended_action, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)');
	const ago = (min: number) => new Date(now - min * 60000).toISOString().replace('T', ' ').substring(0, 19);

	const ev1 = JSON.stringify({ shared_cash: 50000, exhaustion_minutes: 26.2, confidence: 0.9 });
	insertAlert.run(2, null, 'liquidity', 'high', 'open', 'field_officer', ev1, 'Schedule physical cash replenishment — projected exhaustion in ~26 minutes', ago(5));

	const ev2 = JSON.stringify({ provider: 'bKash', e_money_balance: 1000, exhaustion_minutes: 2.7, confidence: 0.85 });
	insertAlert.run(2, 1, 'liquidity', 'critical', 'acknowledged', 'field_officer', ev2, 'bKash e-money projected to exhaust in ~3 minutes. Request bKash refill.', ago(10));

	const ev3 = JSON.stringify({ shared_cash: 75000, exhaustion_minutes: 12.4, confidence: 0.95 });
	insertAlert.run(5, null, 'liquidity', 'critical', 'open', 'field_officer', ev3, 'Immediate cash replenishment needed — projected exhaustion in ~12 minutes', ago(3));

	const ev4 = JSON.stringify({ reason: 'Repeated near-identical amounts from small account set', tx_count: 6, avg_amount: 7200 });
	insertAlert.run(5, 1, 'anomaly', 'medium', 'escalated', 'risk_analyst', ev4, 'Review recent bKash transactions before authorizing large cash replenishment', ago(15));

	console.log(colors.green('Reseeded with 5 agents + fresh transactions + sample alerts'));
};

reseed().catch(console.error);
