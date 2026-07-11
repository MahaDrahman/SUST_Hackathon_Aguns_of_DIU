import express from 'express';
import { BadRequest, NotFound } from 'http-errors';
import {
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, createAlert, updateAlertStatus, getAlertHistory, autoGenerateAlerts,
	getAgentById, getProjection,
} from '../schemas';

// --- Providers ---

const listProviders = async (_req: express.Request): Promise<object> => {
	return getAllProviders();
};

const addProvider = async (req: express.Request): Promise<object> => {
	const { name, display_name } = req.body;
	if (!name || !display_name) throw new BadRequest('name and display_name required');
	createProvider(name, display_name);
	return { success: true };
};

// --- Cash Drawer ---

const getDrawer = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const drawer = getCashDrawer(agent_id);
	return drawer || { agent_id, physical_cash: 0 };
};

const setDrawer = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const { physical_cash } = req.body;
	if (physical_cash == null) throw new BadRequest('physical_cash required');
	upsertCashDrawer(agent_id, physical_cash);
	return { success: true };
};

// --- Provider Balances ---

const listBalances = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	return getProviderBalances(agent_id);
};

const showLiquidity = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const liquidity = getLiquidity(agent_id);
	if (!liquidity) throw new NotFound('Agent not found');
	return liquidity;
};

const listAgentLiquidity = async (_req: express.Request): Promise<object> => {
	return getAllAgentLiquidity();
};

const setBalance = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const { provider_id, e_money_balance } = req.body;
	if (!provider_id || e_money_balance == null) throw new BadRequest('provider_id and e_money_balance required');
	upsertProviderBalance(agent_id, provider_id, e_money_balance);
	return { success: true };
};

// --- Transactions ---

const sendTransaction = async (req: express.Request): Promise<object> => {
	const { agent_id, provider_id, type, amount, account_id } = req.body;
	if (!agent_id || !provider_id || !type || !amount) throw new BadRequest('agent_id, provider_id, type, amount required');
	const id = createTransaction(agent_id, provider_id, type, amount, account_id);
	autoGenerateAlerts();
	return { id };
};

const listTransactions = async (req: express.Request): Promise<object> => {
	const agent_id = req.query.agent_id ? parseInt(req.query.agent_id as string) : undefined;
	const provider_id = req.query.provider_id ? parseInt(req.query.provider_id as string) : undefined;
	const limit = req.query.limit ? parseInt(req.query.limit as string) : 50;
	return getTransactions(agent_id, provider_id, limit);
};

// --- Alerts ---

const listAlerts = async (req: express.Request): Promise<object> => {
	const status = req.query.status as string | undefined;
	const agent_id = req.query.agent_id ? parseInt(req.query.agent_id as string) : undefined;
	return getAlerts(status, agent_id);
};

const createNewAlert = async (req: express.Request): Promise<object> => {
	const { agent_id, provider_id, type, severity, evidence_json, recommended_action } = req.body;
	if (!agent_id || !type || !severity) throw new BadRequest('agent_id, type, severity required');
	const agent = getAgentById(agent_id);
	if (!agent) throw new NotFound('Agent not found');
	const id = createAlert({ agent_id, provider_id, type, severity, evidence_json, recommended_action } as any);
	return { id };
};

const updateAlert = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	const { status, note, actor_role, actor_name } = req.body;
	if (!status) throw new BadRequest('status required');
	updateAlertStatus(id, status, note, actor_role, actor_name);
	return { success: true };
};

const getAlertAudit = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	return getAlertHistory(id);
};

const scanAlerts = async (_req: express.Request): Promise<object> => {
	const count = autoGenerateAlerts();
	return { created: count };
};

const getProjectionHandler = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const projection = getProjection(agent_id);
	if (!projection) throw new NotFound('Agent not found');
	return projection;
};

const operationsApi = {
	listProviders, addProvider,
	getDrawer, setDrawer,
	listBalances, showLiquidity, listAgentLiquidity, setBalance,
	sendTransaction, listTransactions,
	listAlerts, createNewAlert, updateAlert, getAlertAudit, scanAlerts,
	getProjection: getProjectionHandler,
};
export default operationsApi;
