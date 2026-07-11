import { NextFunction, Request, Response } from 'express';
import * as jwt from 'jsonwebtoken';

export interface AuthPayload {
	id: number;
	phone: string;
	role: string;
}

declare global {
	namespace Express {
		interface Request {
			user?: AuthPayload;
		}
	}
}

const authenticate = (req: Request, _res: Response, next: NextFunction): void => {
	const header = req.headers.authorization;
	if (!header || !header.startsWith('Bearer ')) {
		_res.status(401).json({ success: false, error: 'Authentication required' });
		return;
	}

	const token = header.split(' ')[1];
	const secret = process.env.secret;
	if (!secret) {
		_res.status(500).json({ success: false, error: 'Server misconfigured' });
		return;
	}

	try {
		const decoded = jwt.verify(token, secret) as AuthPayload;
		req.user = decoded;
		next();
	} catch {
		_res.status(401).json({ success: false, error: 'Invalid or expired token' });
	}
};

const requireAdmin = (req: Request, _res: Response, next: NextFunction): void => {
	if (!req.user) {
		_res.status(401).json({ success: false, error: 'Authentication required' });
		return;
	}

	if (req.user.role !== 'admin') {
		_res.status(403).json({ success: false, error: 'Admin access required' });
		return;
	}

	next();
};

export { authenticate, requireAdmin };
