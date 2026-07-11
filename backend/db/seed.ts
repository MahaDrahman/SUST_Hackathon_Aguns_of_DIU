import { init, getDb } from './index';
import colors from 'colors';
import bc from 'bcrypt';
import crypto from 'node:crypto';

// Deterministic device_hash fallback. In production this comes from the
// MFS mobile app; until then the seed/sync path derives one from account_id
// so the MULTI_ACCOUNT_LINKAGE detector has a stable, reproducible signal.
const deriveDeviceHash = (accountId: string | null | undefined): string =>
	crypto
		.createHash('sha256')
		.update(`${accountId ?? 'unknown'}|device_v1`)
		.digest('hex');

const seed = async () => {
	init();
	const db = getDb();

	const hash = await bc.hash('password123', 10);

	// Providers
	const providers = [
		{ name: 'bkash', display_name: 'bKash' },
		{ name: 'nagad', display_name: 'Nagad' },
		{ name: 'rocket', display_name: 'Rocket' },
	];
	const insertProvider = db.prepare('INSERT OR IGNORE INTO providers (name, display_name) VALUES (?, ?)');
	for (const p of providers) {
		insertProvider.run(p.name, p.display_name);
	}

	// Stakeholders
	const stakeholders = [
		{ name: 'Admin User', phone: 'admin', role: 'admin', area: 'Dhaka' },
		{ name: 'Agent Rahman', phone: '01710000001', role: 'agent', area: 'Dhaka' },
		{ name: 'Agent Karim', phone: '01710000002', role: 'agent', area: 'Chittagong' },
		{ name: 'Fatima Begum', phone: '01710000003', role: 'field_officer', area: 'Dhaka' },
		{ name: 'Hasan Ali', phone: '01710000004', role: 'area_manager', area: 'Dhaka' },
		{ name: 'Operations Team', phone: '01710000005', role: 'central_ops', area: null },
		{ name: 'Risk Analyst', phone: '01710000006', role: 'risk_analyst', area: null },
		{ name: 'Customer Shafiq', phone: '01710000007', role: 'customer', area: 'Dhaka' },
		{ name: 'Customer Nasima', phone: '01710000008', role: 'customer', area: 'Dhaka' },
		{ name: 'Agent Hasina', phone: '01710000009', role: 'agent', area: 'Sylhet' },
	];
	const insertAgent = db.prepare('INSERT OR IGNORE INTO agents (name, phone, password, role, area) VALUES (?, ?, ?, ?, ?)');
	for (const a of stakeholders) {
		insertAgent.run(a.name, a.phone, hash, a.role, a.area);
	}

	// Cash drawer for agents (agents are id 2,3,10)
	const insertDrawer = db.prepare('INSERT OR IGNORE INTO cash_drawer (agent_id, physical_cash) VALUES (?, ?)');
	insertDrawer.run(2, 50000);
	insertDrawer.run(3, 30000);
	insertDrawer.run(10, 20000);

	// Provider balances for agents
	const insertBal = db.prepare('INSERT OR IGNORE INTO provider_balances (agent_id, provider_id, e_money_balance) VALUES (?, ?, ?)');
	// Agent Rahman (id=2) -> bkash (1)=80000, nagad (2)=20000, rocket (3)=5000
	insertBal.run(2, 1, 80000);
	insertBal.run(2, 2, 20000);
	insertBal.run(2, 3, 5000);
	// Agent Karim (id=3) -> bkash=40000, nagad=10000
	insertBal.run(3, 1, 40000);
	insertBal.run(3, 2, 10000);
	// Agent Hasina (id=10) -> bkash=30000, nagad=15000, rocket=8000
	insertBal.run(10, 1, 30000);
	insertBal.run(10, 2, 15000);
	insertBal.run(10, 3, 8000);

	// Sample transactions for Agent Rahman (id=2)
	const insertTx = db.prepare('INSERT INTO transactions (agent_id, provider_id, type, amount, account_id, device_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)');
	const now = new Date();
	for (let i = 0; i < 20; i++) {
		const t = new Date(now.getTime() - i * 60000);
		const ts = t.toISOString().replace('T', ' ').substring(0, 19);
		// Mix of cash_out for bkash (most recent pressure)
		let accountId: string;
		if (i < 5) {
			// Recent repeated bkash cash-outs (simulating anomaly)
			accountId = 'ACC001';
			insertTx.run(2, 1, 'cash_out', 5000, accountId, deriveDeviceHash(accountId), ts);
		} else if (i < 10) {
			accountId = 'ACC00' + (i % 3 + 2);
			insertTx.run(2, 1, 'cash_out', 2000 + Math.floor(Math.random() * 3000), accountId, deriveDeviceHash(accountId), ts);
		} else if (i < 15) {
			accountId = 'ACC010';
			insertTx.run(2, 2, 'cash_out', 1000 + Math.floor(Math.random() * 1000), accountId, deriveDeviceHash(accountId), ts);
		} else {
			accountId = 'ACC020';
			insertTx.run(2, 1, 'cash_in', 5000 + Math.floor(Math.random() * 5000), accountId, deriveDeviceHash(accountId), ts);
		}
	}

	console.log(colors.green('Seed data inserted successfully'));
};

seed().catch(console.error);
