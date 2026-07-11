import colors from 'colors';
import * as jwt from 'jsonwebtoken';
import { NotFound, Unauthorized, BadRequest, InternalServerError } from 'http-errors';
import express from 'express';

import utils from '../utils';
import { getDb } from '../db';

const login = async (req: express.Request): Promise<object> => {
	const db = getDb();

	try {
		const phone = req.body.phoneNumber || req.body.phone;
		const user = db.prepare('SELECT * FROM agents WHERE phone = ?').get(phone) as any;

		if (!user) {
			throw new NotFound('User not found');
		}

		const isPasswordValid = await utils.comparePassword(req.body.password, user.password);

		if (!isPasswordValid) {
			throw new Unauthorized('Invalid password');
		}

		const secret = process.env.secret;

		if (secret == null) {
			throw new Error('Secret not found');
		}

		const payload = { id: user.id, phone: user.phone, role: user.role };
		const token: string = jwt.sign(payload, secret, { expiresIn: '1d' });

		if (!token) {
			throw new InternalServerError('Failed to generate token');
		}

		return {
			token,
			user: {
				id: user.id,
				name: user.name,
				phone: user.phone,
				role: user.role,
				area: user.area,
			},
		};
	} catch (e) {
		console.error(colors.red('Failed to login'), e);
		throw e;
	}
};

const register = async (req: express.Request): Promise<object> => {
	const db = getDb();

	const existing = db.prepare('SELECT id FROM agents WHERE phone = ?').get(req.body.phoneNumber);
	if (existing) {
		throw new BadRequest('User already exists');
	}

	const hashedPassword: string = await utils.hashPassword(req.body.password);
	const role: string = req.body.role || 'agent';
	const result = db.prepare(
		'INSERT INTO agents (name, phone, password, role) VALUES (?, ?, ?, ?)'
	).run(req.body.name, req.body.phoneNumber, hashedPassword, role);

	return { id: result.lastInsertRowid };
};

const userApi = {
	login,
	register,
};

export default userApi;
