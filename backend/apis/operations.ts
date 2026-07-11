import express from 'express';
import { BadRequest, NotFound, ServiceUnavailable } from 'http-errors';
import {
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, createAlert, updateAlertStatus, markAlertSeen, getAlertHistory, autoGenerateAlerts,
	getAgentById, getProjection,
} from '../schemas';
import { aiClient } from './ai-client';
import { isDegraded } from '../middlewares/degraded-mode';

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
	let id: number;
	try {
		id = createTransaction(agent_id, provider_id, type, amount, account_id);
	} catch (e: any) {
		// InsufficientBalanceError (or invalid amount) — surface as 400 to the
		// customer/agent so the alert system doesn't silently swallow overdrafts.
		if (e && (e.name === 'InsufficientBalanceError' || /amount must be/i.test(e.message || ''))) {
			throw new BadRequest(e.message);
		}
		throw e;
	}
	await autoGenerateAlerts();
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
	const unseen = req.query.unseen === 'true' || req.query.unseen === '1';
	const since = req.query.since as string | undefined;
	const limitRaw = req.query.limit as string | undefined;
	const limit = limitRaw ? parseInt(limitRaw) : undefined;
	return getAlerts(status, agent_id, {
		unseen,
		since,
		limit: Number.isFinite(limit as number) ? (limit as number) : undefined,
	});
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
	const count = await autoGenerateAlerts();
	return { created: count };
};

const markAlertSeenHandler = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	if (!Number.isFinite(id)) throw new BadRequest('invalid alert id');
	const actor_role = (req.body && req.body.actor_role) as string | undefined;
	const actor_name = (req.body && req.body.actor_name) as string | undefined;
	const result = markAlertSeen(id, actor_role, actor_name);
	if (result.reason === 'not_found') throw new NotFound('Alert not found');
	return result;
};

const getProjectionHandler = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const projection = await getProjection(agent_id);
	if (!projection) throw new NotFound('Agent not found');
	return projection;
};

// --- AI Service proxy endpoints ---
// These expose the raw AI service responses so the frontend can render the
// transparency fields (confidence bands, evidence, advisory followup actions).
// Each handler returns 503 with a clear error code when AI is degraded.

const aiUnavailable = (): Error => {
	const err = new ServiceUnavailable('AI microservice unavailable');
	(err as any).code = 'AI_DOWN';
	(err as any).body = {
		success: false,
		error: 'ai_service_unavailable',
		code: 'AI_DOWN',
		degraded: true,
	};
	return err;
};

const getForecastHandler = async (req: express.Request): Promise<object> => {
	if (isDegraded()) throw aiUnavailable();
	const agent_id = parseInt(req.params.agentId);
	if (!Number.isFinite(agent_id)) throw new BadRequest('invalid agentId');
	const provider_id = req.query.provider_id ? parseInt(req.query.provider_id as string) : undefined;
	const result = await aiClient.getForecast(agent_id, provider_id);
	if (!result) throw aiUnavailable();
	return result;
};

const getAnomaliesHandler = async (req: express.Request): Promise<object> => {
	if (isDegraded()) throw aiUnavailable();
	const agent_id = parseInt(req.params.agentId);
	if (!Number.isFinite(agent_id)) throw new BadRequest('invalid agentId');
	const provider_id = req.query.provider_id ? parseInt(req.query.provider_id as string) : undefined;
	const result = await aiClient.getAnomalies(agent_id, provider_id);
	if (!result) throw aiUnavailable();
	return result;
};

const narrateHandler = async (req: express.Request): Promise<object> => {
	if (isDegraded()) throw aiUnavailable();
	const { template_key, vars } = req.body || {};
	if (!template_key) throw new BadRequest('template_key required');
	const result = await aiClient.narrate(template_key, vars || {});
	if (!result) throw aiUnavailable();
	return result;
};

const getDataQualityHandler = async (_req: express.Request): Promise<object> => {
	if (isDegraded()) throw aiUnavailable();
	const result = await aiClient.getDataQuality();
	if (!result.freshness && !result.conflicts) throw aiUnavailable();
	return result;
};

const operationsApi = {
	listProviders, addProvider,
	getDrawer, setDrawer,
	listBalances, showLiquidity, listAgentLiquidity, setBalance,
	sendTransaction, listTransactions,
	listAlerts, createNewAlert, updateAlert, getAlertAudit, scanAlerts, markAlertSeen: markAlertSeenHandler,
	getProjection: getProjectionHandler,
	// AI proxy endpoints
	getForecast: getForecastHandler,
	getAnomalies: getAnomaliesHandler,
	narrate: narrateHandler,
	getDataQuality: getDataQualityHandler,
};
export default operationsApi;
