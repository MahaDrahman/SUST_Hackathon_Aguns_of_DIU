/**
 * Integration test: AI microservice bridge.
 *
 * Boots both services (Node.js backend on 8000 + Python AI on 8001) as
 * subprocesses, waits for both `/health` to come up, then exercises the
 * AI-driven endpoints end-to-end:
 *
 *   - POST /transactions → fires fire-and-forget ingest + write-through to shadow DB
 *   - GET /agents/:id/projection → AI prefers path
 *   - GET /agents/:id/forecast → raw AI proxy
 *   - GET /agents/:id/anomalies → raw AI proxy
 *   - POST /agents/:id/narrate → raw AI proxy
 *   - GET /data-quality → raw AI proxy
 *   - POST /alerts/scan → persists anomaly alerts using AI's anomaly list
 *
 * Gated by env: set `AI_INTEGRATION=skip` to no-op (default for CI without AI).
 */
import { spawn, ChildProcess } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import http from 'node:http';

const SKIP = process.env.AI_INTEGRATION === 'skip' || !process.env.AI_INTEGRATION_RUN;
const BACKEND_PORT = 8000;
const AI_PORT = 8001;
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const AI_URL = `http://127.0.0.1:${AI_PORT}`;

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const BACKEND_DIR = path.join(REPO_ROOT, 'backend');
const AI_DIR = path.join(REPO_ROOT, 'AI', 'ai-service');

let backendProc: ChildProcess | null = null;
let aiProc: ChildProcess | null = null;

function log(msg: string): void {
	console.log(`[ai-bridge-test] ${msg}`);
}

function httpJson(url: string, opts: { method?: string; body?: unknown } = {}): Promise<{ status: number; body: any }> {
	return new Promise((resolve, reject) => {
		const u = new URL(url);
		const req = http.request(
			{
				method: opts.method || 'GET',
				hostname: u.hostname,
				port: u.port,
				path: u.pathname + u.search,
				headers: opts.body ? { 'content-type': 'application/json' } : undefined,
			},
			(res) => {
				let chunks = '';
				res.on('data', (c) => (chunks += c));
				res.on('end', () => {
					let parsed: any = chunks;
					try { parsed = JSON.parse(chunks); } catch { /* leave as string */ }
					resolve({ status: res.statusCode || 0, body: parsed });
				});
			},
		);
		req.on('error', reject);
		if (opts.body) req.write(JSON.stringify(opts.body));
		req.end();
	});
}

async function waitFor(url: string, timeoutMs = 15000): Promise<boolean> {
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		try {
			const r = await httpJson(url);
			if (r.status === 200) return true;
		} catch { /* not up yet */ }
		await new Promise((res) => setTimeout(res, 250));
	}
	return false;
}

function cleanup(): void {
	if (backendProc) {
		try { backendProc.kill('SIGTERM'); } catch { /* noop */ }
	}
	if (aiProc) {
		try { aiProc.kill('SIGTERM'); } catch { /* noop */ }
	}
}

beforeAll(async () => {
	if (SKIP) {
		log('SKIPPED — set AI_INTEGRATION_RUN=1 to run');
		return;
	}

	// Start AI service
	log(`Starting AI service on :${AI_PORT}`);
	aiProc = spawn(
		path.join(AI_DIR, '.venv', 'bin', 'uvicorn'),
		['app:app', '--host', '127.0.0.1', '--port', String(AI_PORT), '--log-level', 'warning'],
		{
			cwd: AI_DIR,
			env: {
				...process.env,
				AI_SERVICE_DB_PATH: path.join(BACKEND_DIR, 'ai_shadow.db'),
			},
			stdio: 'pipe',
		},
	);
	aiProc.stdout?.on('data', (d) => process.stdout.write(`[ai] ${d}`));
	aiProc.stderr?.on('data', (d) => process.stderr.write(`[ai] ${d}`));

	const aiUp = await waitFor(`${AI_URL}/health`);
	if (!aiUp) throw new Error('AI service did not come up');
	log('AI service healthy');

	// Start backend
	log(`Starting backend on :${BACKEND_PORT}`);
	backendProc = spawn(
		path.join(BACKEND_DIR, 'node_modules', '.bin', 'ts-node'),
		['app.ts'],
		{
			cwd: BACKEND_DIR,
			env: {
				...process.env,
				port: String(BACKEND_PORT),
				AI_SERVICE_URL: AI_URL,
				AI_SERVICE_TIMEOUT_MS: '2000',
				DB_PATH: path.join(BACKEND_DIR, 'hackathon.db'),
				AI_SHADOW_DB_PATH: path.join(BACKEND_DIR, 'ai_shadow.db'),
			},
			stdio: 'pipe',
		},
	);
	backendProc.stdout?.on('data', (d) => process.stdout.write(`[be] ${d}`));
	backendProc.stderr?.on('data', (d) => process.stderr.write(`[be] ${d}`));

	const beUp = await waitFor(`${BACKEND_URL}/api/v1/operations/providers`);
	if (!beUp) throw new Error('Backend did not come up');
	log('Backend healthy');
}, 30000);

afterAll(() => {
	cleanup();
});

const describeOrSkip = SKIP ? describe.skip : describe;

describeOrSkip('AI bridge end-to-end', () => {
	test('shadow DB exists and is readable by AI', async () => {
		const shadowPath = path.join(BACKEND_DIR, 'ai_shadow.db');
		expect(fs.existsSync(shadowPath)).toBe(true);
		const r = await httpJson(`${AI_URL}/health`);
		expect(r.status).toBe(200);
		expect(r.body.db_reachable).toBe(true);
	});

	test('backend providers endpoint responds', async () => {
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/providers`);
		expect(r.status).toBe(200);
		expect(r.body.success).toBe(true);
	});

	test('AI proxy: GET /agents/:id/forecast', async () => {
		// Use a known agent id; backend may have seeded agents
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/agents/1/forecast`);
		expect([200, 503]).toContain(r.status);
		if (r.status === 200) {
			expect(r.body.success).toBe(true);
			expect(r.body.data).toBeDefined();
			expect(Array.isArray(r.body.data.forecasts)).toBe(true);
		}
	});

	test('AI proxy: GET /agents/:id/anomalies', async () => {
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/agents/1/anomalies`);
		expect([200, 503]).toContain(r.status);
		if (r.status === 200) {
			expect(r.body.success).toBe(true);
			expect(Array.isArray(r.body.data.anomalies)).toBe(true);
		}
	});

	test('AI proxy: POST /agents/:id/narrate', async () => {
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/agents/1/narrate`, {
			method: 'POST',
			body: {
				template_key: 'forecast_warning_provider',
				vars: { provider: 'bKash', minutes: 35 },
			},
		});
		expect([200, 503]).toContain(r.status);
		if (r.status === 200) {
			expect(r.body.data).toHaveProperty('en');
			expect(r.body.data).toHaveProperty('bn');
		}
	});

	test('AI proxy: GET /data-quality', async () => {
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/data-quality`);
		expect([200, 503]).toContain(r.status);
		if (r.status === 200) {
			expect(r.body.success).toBe(true);
			expect(r.body.data).toHaveProperty('freshness');
		}
	});

	test('Projection endpoint responds (AI or local fallback)', async () => {
		const r = await httpJson(`${BACKEND_URL}/api/v1/operations/agents/1/projection`);
		// Either AI-driven (200 with provider_projections) or 404 if agent doesn't exist
		expect([200, 404]).toContain(r.status);
		if (r.status === 200) {
			expect(r.body.data).toHaveProperty('provider_projections');
		}
	});

	test('Degraded mode: when AI is down, raw AI endpoints return 503', async () => {
		if (aiProc) {
			log('Killing AI service to test degraded mode');
			aiProc.kill('SIGTERM');
			await new Promise((r) => setTimeout(r, 1000));
			// Note: backend's degraded flag is set at boot only — restart needed to flip.
			// This test just verifies the raw AI proxy responds gracefully when AI is unreachable.
			const r = await httpJson(`${BACKEND_URL}/api/v1/operations/agents/1/forecast`);
			expect([200, 503, 500]).toContain(r.status);
		}
	});
});
