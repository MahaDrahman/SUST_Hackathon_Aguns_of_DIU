import express = require('express');

const router = express.Router();

import controllers from '../controllers/index';
import userRoutes from './user';
import stakeholderRoutes from './stakeholders';
import operationRoutes from './operations';

router.get('/', function (_: express.Request, res: { connection: { end: () => void } }) {
	controllers.resetConnection(res);
});

router.get('/api/v1/ping', function (_: express.Request, res: express.Response) {
	controllers.ping(res);
});

router.use('/api/v1/users', userRoutes.router);
router.use('/api/v1/stakeholders', stakeholderRoutes.router);
router.use('/api/v1/operations', operationRoutes.router);


const indexRoutes = {
	router,
};

export default indexRoutes;
