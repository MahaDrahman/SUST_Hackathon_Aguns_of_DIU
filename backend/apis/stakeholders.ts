import express from 'express';
import { BadRequest, NotFound } from 'http-errors';
import utils from '../utils';
import {
	getAllAgents, getAgentById, createAgent, updateAgent, deleteAgent,
} from '../schemas';

const list = async (_req: express.Request): Promise<object> => {
	const role = _req.query.role as string | undefined;
	return getAllAgents(role);
};

const get = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	const agent = getAgentById(id);
	if (!agent) throw new NotFound('Stakeholder not found');
	return agent;
};

const create = async (req: express.Request): Promise<object> => {
	const { name, phone, password, role, area } = req.body;
	if (!name || !phone || !password) throw new BadRequest('name, phone, password required');
	const hashedPassword = await utils.hashPassword(password);
	const id = createAgent(name, phone, hashedPassword, role || 'agent', area);
	return { id };
};

const update = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	const existing = getAgentById(id);
	if (!existing) throw new NotFound('Stakeholder not found');
	return updateAgent(id, req.body) || {};
};

const remove = async (req: express.Request): Promise<object> => {
	const id = parseInt(req.params.id);
	deleteAgent(id);
	return { deleted: true };
};

const stakeholdersApi = { list, get, create, update, remove };
export default stakeholdersApi;
