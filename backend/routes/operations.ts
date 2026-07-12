import express from 'express';
const router = express.Router();
import controllers from '../controllers';
import { authenticate, requireAdmin, requireRole } from '../middlewares/auth';

// --- Public simulation routes (no auth) ---

// Providers
router.get('/providers', async (_req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listProviders(_req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Cash Drawer (read + write for simulation)
router.get('/agents/:agentId/drawer', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getDrawer(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.put('/agents/:agentId/drawer', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.setDrawer(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Provider Balances (read + write for simulation)
router.get('/agents/:agentId/balances', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listBalances(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.put('/agents/:agentId/balances', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.setBalance(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Projection (forward-looking liquidity)
router.get('/agents/:agentId/projection', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getProjection(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// --- AI proxy endpoints ---
// Return the raw AI service response. 503 with code=AI_DOWN when AI is degraded.

router.get('/agents/:agentId/forecast', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getForecast(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		if (e.body) {
			res.status(e.status || 503).json(e.body);
			return;
		}
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

router.get('/agents/:agentId/anomalies', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getAnomalies(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		if (e.body) {
			res.status(e.status || 503).json(e.body);
			return;
		}
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

router.post('/agents/:agentId/narrate', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.narrate(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		if (e.body) {
			res.status(e.status || 503).json(e.body);
			return;
		}
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

router.get('/data-quality', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getDataQuality(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		if (e.body) {
			res.status(e.status || 503).json(e.body);
			return;
		}
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// Phase-7: proxy for the AI service's auto-calibration dashboard. The
// AI service exposes this read-only; we just forward the JSON.
router.get('/calibration', async (_req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getAutoCalibration(_req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		if (e.body) {
			res.status(e.status || 503).json(e.body);
			return;
		}
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// §12 metrics bundle — see backend/schemas.getMetrics. Public like
// /calibration: it's a read-only aggregated dashboard, no PII.
router.get('/metrics', async (_req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getMetrics(_req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// Liquidity (read for simulation + admin)
router.get('/agents/liquidity', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listAgentLiquidity(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

router.get('/agents/:agentId/liquidity', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.showLiquidity(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// Transactions (write for customer simulation, read for all)
router.post('/transactions', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.sendTransaction(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.get('/transactions', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listTransactions(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Alerts (read for all)
router.get('/alerts', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listAlerts(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.get('/alerts/:id/history', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getAlertAudit(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.post('/alerts/scan', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.scanAlerts(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.post('/alerts/:id/seen', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.markAlertSeen(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(e.status || 400).json({ success: false, error: e.message });
	}
});

// --- Admin-only routes ---

router.post('/providers', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.addProvider(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.post('/alerts', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.createNewAlert(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.put('/alerts/:id', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.updateAlert(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Phase-7: outcome resolution endpoint. Reachable by both `admin` and
// `risk_analyst` (the latter is the primary user — they review alerts and
// mark them as confirmed / false_positive / inconclusive). The audit row
// is the source of truth; AI forwarding is fire-and-forget.
router.post(
	'/alerts/:id/resolve',
	authenticate,
	requireRole('admin', 'risk_analyst'),
	async (req: express.Request, res: express.Response) => {
		try {
			const result = await controllers.resolveAlert(req);
			res.json({ success: true, data: result });
		} catch (e: any) {
			res.status(e.status || 400).json({ success: false, error: e.message });
		}
	}
);

const operationRoutes = { router };
export default operationRoutes;
