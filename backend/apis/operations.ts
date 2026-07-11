import express from 'express';
import { BadRequest, NotFound } from 'http-errors';
import {
	getAllProviders, createProvider,
	getCashDrawer, upsertCashDrawer,
	getProviderBalances, getLiquidity, getAllAgentLiquidity, upsertProviderBalance,
	createTransaction, getTransactions,
	getAlerts, getAlertById, createAlert, updateAlertStatus, markAlertSeen, getAlertHistory, autoGenerateAlerts,
	getAgentById, getProjection, getCrossProviderAccounts, getWhatIfProjection, getHotspotAreas,
} from '../schemas';
import { decorateAlertWithExplanations } from '../utils/alert-decorator';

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

/**
 * Priority score used to sort the alert list when the caller asks for
 * prioritized ordering. Pure math on already-stored fields — no model.
 *
 * Severity contributes the most weight; escalated alerts jump above
 * acknowledged/open; resolution status deprioritises; unseen gives a
 * small bump so the most important unread things surface first.
 */
const computePriority = (a: any): number => {
	const sev: Record<string, number> = { critical: 100, high: 75, medium: 50, low: 25 };
	let score = sev[a.severity] ?? 0;
	if (a.status === 'escalated') score += 30;
	if (a.status === 'acknowledged') score += 10;
	if (a.status === 'resolved') score -= 50;
	if (a.seen === 0) score += 5;
	return score;
};

const decorateList = (rows: any[]) => rows.map(r => ({
	...decorateAlertWithExplanations(r),
	priority: computePriority(r),
}));

const listAlerts = async (req: express.Request): Promise<object> => {
	const status = req.query.status as string | undefined;
	const agent_id = req.query.agent_id ? parseInt(req.query.agent_id as string) : undefined;
	const severity = req.query.severity as string | undefined;
	const provider_id = req.query.provider_id ? parseInt(req.query.provider_id as string) : undefined;
	const type = req.query.type as string | undefined;
	const area = req.query.area as string | undefined;
	const unseen = req.query.unseen === 'true' || req.query.unseen === '1';
	const since = req.query.since as string | undefined;
	const limitRaw = req.query.limit as string | undefined;
	const limit = limitRaw ? parseInt(limitRaw) : undefined;
	const prioritized = req.query.prioritized === 'true' || req.query.prioritized === '1';

	const rows = getAlerts(status, agent_id, {
		unseen,
		since,
		severity,
		provider_id,
		type,
		limit: Number.isFinite(limit as number) ? (limit as number) : undefined,
	}) as any[];

	// Area filter is applied after the SQL fetch — agents joined via the row
	// already. Cheap enough for the prototype data volume.
	const filtered = area
		? rows.filter(r => (r as any).agent_area === area)
		: rows;

	const decorated = decorateList(filtered);
	if (prioritized) {
		decorated.sort((a, b) => b.priority - a.priority);
	}
	return decorated;
};

const getAlertHandler = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	const row = getAlertById(id) as any;
	if (!row) throw new NotFound('Alert not found');
	return decorateAlertWithExplanations({ ...row, priority: computePriority(row) });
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
	try {
		updateAlertStatus(id, status, note, actor_role, actor_name);
	} catch (e: any) {
		if (e && e.name === 'InvalidTransitionError') {
			throw new BadRequest(e.message);
		}
		throw e;
	}
	return { success: true };
};

const getAlertAudit = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	const history = getAlertHistory(id);
	const alert = getAlertById(id);
	if (!alert) throw new NotFound('Alert not found');
	return { alert: decorateAlertWithExplanations({ ...alert, priority: computePriority(alert) }), history };
};

const scanAlerts = async (_req: express.Request): Promise<object> => {
	const count = autoGenerateAlerts();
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
	const projection = getProjection(agent_id);
	if (!projection) throw new NotFound('Agent not found');
	return projection;
};

const listCrossProviderAccounts = async (req: express.Request): Promise<object> => {
	const minProviders = req.query.minProviders ? parseInt(req.query.minProviders as string) : undefined;
	const since = req.query.since as string | undefined;
	const limit = req.query.limit ? parseInt(req.query.limit as string) : undefined;
	return getCrossProviderAccounts({ minProviders, since, limit });
};

const whatIfHandler = async (req: express.Request): Promise<object> => {
	const agent_id = parseInt(req.params.agentId);
	const body = (req.body || {}) as { shared_cash?: number; provider?: Record<number, number> };
	const result = getWhatIfProjection(agent_id, body);
	if (!result) throw new NotFound('Agent not found');
	return result;
};

const listHotspots = async (req: express.Request): Promise<object> => {
	const since = req.query.since as string | undefined;
	return getHotspotAreas({ since });
};

const operationsApi = {
	listProviders, addProvider,
	getDrawer, setDrawer,
	listBalances, showLiquidity, listAgentLiquidity, setBalance,
	sendTransaction, listTransactions,
	listAlerts, getAlert: getAlertHandler, createNewAlert, updateAlert, getAlertAudit, scanAlerts, markAlertSeen: markAlertSeenHandler,
	getProjection: getProjectionHandler,
	listCrossProviderAccounts, whatIf: whatIfHandler, listHotspots,
};
export default operationsApi;
