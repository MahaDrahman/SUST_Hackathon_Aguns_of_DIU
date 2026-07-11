import express from 'express';
const router = express.Router();
import controllers from '../controllers';
import { authenticate, requireAdmin } from '../middlewares/auth';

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

const operationRoutes = { router };
export default operationRoutes;
