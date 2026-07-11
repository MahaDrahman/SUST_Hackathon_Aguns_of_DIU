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
import { init as initDb } from './db';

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

app.listen(PORT, () => {
	console.log(colors.yellow('Starting Backend...'));
	initDb();
	console.log(colors.green(`Server started on port ${PORT}`));
});
