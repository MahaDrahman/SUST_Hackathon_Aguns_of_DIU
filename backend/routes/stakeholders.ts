import express from 'express';
const router = express.Router();
import controllers from '../controllers';
import { authenticate, requireAdmin } from '../middlewares/auth';

// Public read
router.get('/', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.listStakeholders(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.get('/:id', async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.getStakeholder(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

// Admin-only write
router.post('/', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.createStakeholder(req);
		res.status(201).json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.put('/:id', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.updateStakeholder(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

router.delete('/:id', authenticate, requireAdmin, async (req: express.Request, res: express.Response) => {
	try {
		const result = await controllers.deleteStakeholder(req);
		res.json({ success: true, data: result });
	} catch (e: any) {
		res.status(400).json({ success: false, error: e.message });
	}
});

const stakeholderRoutes = { router };
export default stakeholderRoutes;
