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

/**
 * Generic role guard — accepts an arbitrary list of allowed roles. Use
 * this instead of requireAdmin when an endpoint should also be reachable
 * by non-admin privileged roles (e.g. `risk_analyst` for outcome
 * actions on alerts).
 *
 * Behaviour matches requireAdmin: 401 if unauthenticated, 403 if the
 * user's role isn't in the allowed set.
 */
const requireRole = (...allowedRoles: string[]) => {
	return (req: Request, _res: Response, next: NextFunction): void => {
		if (!req.user) {
			_res.status(401).json({ success: false, error: 'Authentication required' });
			return;
		}

		if (!allowedRoles.includes(req.user.role)) {
			_res.status(403).json({
				success: false,
				error: `Access required: one of ${allowedRoles.join(', ')}`,
			});
			return;
		}

		next();
	};
};

export { authenticate, requireAdmin, requireRole };
