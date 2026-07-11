#!/bin/sh
#
# Backend docker entrypoint.
#
# 1. If the agents table is empty (fresh DB volume), run the compiled
#    seed script so the demo logins (admin / password123, etc.) work
#    without manual intervention.
# 2. exec the server CMD. tini is the entrypoint so SIGTERM is
#    forwarded to the Node process for clean shutdowns.
#
# The seed is idempotent (INSERT OR IGNORE) so this is safe to run on
# every boot. On a populated volume the agents table is non-empty and
# we skip the seed.

set -e

DB_PATH="${DB_PATH:-/data/hackathon.db}"

if [ ! -f "$DB_PATH" ]; then
	echo "[entrypoint] No DB at $DB_PATH yet — will create + seed on first request"
else
	# Count rows in agents table. If zero, run the seed.
	COUNT=$(node -e "
		const Database = require('better-sqlite3');
		const db = new Database(process.env.DB_PATH, { readonly: true });
		const row = db.prepare('SELECT COUNT(*) AS n FROM agents').get();
		process.stdout.write(String(row.n));
		db.close();
	" 2>/dev/null || echo "0")

	if [ "$COUNT" = "0" ]; then
		echo "[entrypoint] agents table empty — running seed"
		node dist/db/seed.js
	else
		echo "[entrypoint] agents table has $COUNT rows — skipping seed"
	fi
fi

# Run whatever CMD was set (e.g. `node dist/app.js`).
exec "$@"