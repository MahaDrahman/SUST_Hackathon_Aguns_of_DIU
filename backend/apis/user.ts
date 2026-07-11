import colors from 'colors';
import * as jwt from 'jsonwebtoken';
import { NotFound, Unauthorized, BadRequest, InternalServerError } from 'http-errors';
import express from 'express';

import utils from '../utils';
import { getDb } from '../db';

const login = async (req: express.Request): Promise<object> => {
	const db = getDb();

	try {
		const user = db.prepare('SELECT * FROM agents WHERE phone = ?').get(req.body.phoneNumber) as any;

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

		const sign: string = jwt.sign({ username: user.phone }, secret, { expiresIn: '1d' });

		if (!sign) {
			throw new InternalServerError('Failed to generate token');
		}

		return { token: sign };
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

	const password: string = await utils.hashPassword(req.body.password);
	const result = db.prepare(
		'INSERT INTO agents (name, phone) VALUES (?, ?)'
	).run(req.body.name, req.body.phoneNumber);

	return { id: result.lastInsertRowid };
};

const userApi = {
	login,
	register,
};

export default userApi;
