import { Request, Response } from 'express';

import api from '../apis/index';


const resetConnection = (res: { connection: { end: () => void } }): void => {
	res.connection.end();
};

const ping = (res: Response) : void => {
	res.status(200).send('pong!');
};

const login = (req: Request) : Promise<object> => {
	return api.user.login(req);
};

const register = (req: Request) : Promise<object> => {
	return api.user.register(req);
};

// Stakeholders
const listStakeholders = (req: Request): Promise<object> => api.stakeholders.list(req);
const getStakeholder = (req: Request): Promise<object> => api.stakeholders.get(req);
const createStakeholder = (req: Request): Promise<object> => api.stakeholders.create(req);
const updateStakeholder = (req: Request): Promise<object> => api.stakeholders.update(req);
const deleteStakeholder = (req: Request): Promise<object> => api.stakeholders.remove(req);

// Operations
const listProviders = (req: Request): Promise<object> => api.operations.listProviders(req);
const addProvider = (req: Request): Promise<object> => api.operations.addProvider(req);
const getDrawer = (req: Request): Promise<object> => api.operations.getDrawer(req);
const setDrawer = (req: Request): Promise<object> => api.operations.setDrawer(req);
const listBalances = (req: Request): Promise<object> => api.operations.listBalances(req);
const showLiquidity = (req: Request): Promise<object> => api.operations.showLiquidity(req);
const listAgentLiquidity = (req: Request): Promise<object> => api.operations.listAgentLiquidity(req);
const getProjection = (req: Request): Promise<object> => api.operations.getProjection(req);
const setBalance = (req: Request): Promise<object> => api.operations.setBalance(req);
const sendTransaction = (req: Request): Promise<object> => api.operations.sendTransaction(req);
const listTransactions = (req: Request): Promise<object> => api.operations.listTransactions(req);
const listAlerts = (req: Request): Promise<object> => api.operations.listAlerts(req);
const getAlert = (req: Request): Promise<object> => api.operations.getAlert(req);
const createNewAlert = (req: Request): Promise<object> => api.operations.createNewAlert(req);
const updateAlert = (req: Request): Promise<object> => api.operations.updateAlert(req);
const getAlertAudit = (req: Request): Promise<object> => api.operations.getAlertAudit(req);
const scanAlerts = (req: Request): Promise<object> => api.operations.scanAlerts(req);
const markAlertSeen = (req: Request): Promise<object> => api.operations.markAlertSeen(req);
const listCrossProviderAccounts = (req: Request): Promise<object> => api.operations.listCrossProviderAccounts(req);
const whatIf = (req: Request): Promise<object> => api.operations.whatIf(req);
const listHotspots = (req: Request): Promise<object> => api.operations.listHotspots(req);

const controllers = {
	resetConnection,
	ping,
	login,
	register,
	listStakeholders, getStakeholder, createStakeholder, updateStakeholder, deleteStakeholder,
	listProviders, addProvider,
	getDrawer, setDrawer,
	listBalances, showLiquidity, listAgentLiquidity, getProjection, setBalance,
	sendTransaction, listTransactions,
	listAlerts, getAlert, createNewAlert, updateAlert, getAlertAudit, scanAlerts, markAlertSeen,
	listCrossProviderAccounts, whatIf, listHotspots,
};

export default controllers;
