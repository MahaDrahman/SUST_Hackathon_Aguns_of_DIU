import express from 'express';
import createError from 'http-errors';
import colors from 'colors';
import bodyParser from 'body-parser';
import cors from 'cors';
import 'express-async-errors';
import * as process from 'node:process';
require('dotenv').config({ path: '.env' });

import indexRoute from './routes/index'
import operationRoutes from './routes/operations';

import errorHandler from './middlewares/error-handler';
import { init as initDb, getDb } from './db';
import { aiClient } from './apis/ai-client';
import { initAiShadow } from './apis/ai-shadow';
import { setDegraded, isDegraded } from './middlewares/degraded-mode';

const app = express();

app.use(cors());
app.use(bodyParser.urlencoded({ extended: true }));
app.use(bodyParser.json());

app.use('/', indexRoute.router);
app.use('/api/providers', operationRoutes.router);

app.use((_req: any, _res: any, next: (_arg0: any) => void) => {
	next(createError(404, 'Not found'));
});

app.use(errorHandler);

const PORT = process.env.port || 3000;

void (async () => {
	console.log(colors.yellow('Starting Backend...'));
	initDb();
	// Bring up the AI shadow DB (idempotent — applies schema and one-shot
	// backfill if it's the first boot). The shadow DB is the bridge that
	// translates backend's row schema into the schema the AI service expects.
	try {
		initAiShadow(getDb());
		console.log(colors.green('AI shadow DB ready'));
	} catch (e: any) {
		console.warn(colors.yellow('AI shadow DB init failed:'), e?.message || e);
	}
	// Probe the AI microservice and load provider ID maps. If the AI service
	// is unreachable, fall back to local math in all schema queries.
	try {
		await aiClient.loadIdMaps();
		const h = await aiClient.healthCheck();
		if (h) {
			setDegraded(!h.db_reachable);
			console.log(colors.green(`AI service reachable (db_reachable=${h.db_reachable}, providers=${h.known_providers.join(',')})`));
		} else {
			setDegraded(true);
			console.warn(colors.yellow('AI service unreachable — degraded mode active, local fallbacks will be used'));
		}
	} catch (e: any) {
		setDegraded(true);
		console.warn(colors.yellow('AI service health check threw — degraded mode active:'), e?.message || e);
	}
	app.listen(PORT, () => {
		console.log(colors.green(`Server started on port ${PORT} (ai=${isDegraded() ? 'down' : 'up'})`));
	});
})();

