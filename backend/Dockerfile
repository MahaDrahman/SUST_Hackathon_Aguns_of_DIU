# Backend Dockerfile.
#
# Two-stage build:
#   1. `builder`  — install all deps (incl. dev) and compile TypeScript.
#   2. `runtime`  — production-only deps, runs `node dist/app.js`.
#
# Why: ts-node is dev-only and slow. The compiled `dist/` is what we ship.
# Native better-sqlite3 is built once in the builder stage and the binary
# is copied across (multi-stage copy), avoiding a second npm rebuild in
# the slim runtime image.

# ---------- builder ----------
FROM node:22-bookworm-slim AS builder

WORKDIR /build

# Install build tools needed for better-sqlite3's native compilation.
# Slim base lacks them; using a smaller list keeps the image cacheable.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 make g++ ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Copy manifests first so npm install is cacheable across source-only changes.
COPY package.json package-lock.json ./
RUN npm ci --include=dev

# Copy source and compile.
COPY tsconfig.json ./
COPY apis ./apis
COPY controllers ./controllers
COPY db ./db
COPY middlewares ./middlewares
COPY routes ./routes
COPY schemas ./schemas
COPY utils ./utils
COPY app.ts ./
RUN npx tsc

# Drop dev deps to keep the runtime image slim even within the builder.
RUN npm prune --omit=dev

# ---------- runtime ----------
FROM node:22-bookworm-slim AS runtime

WORKDIR /app

# Tini gives us proper signal handling for `docker stop` (SIGTERM → exit 0).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tini ca-certificates \
 && rm -rf /var/lib/apt/lists/*

ENV NODE_ENV=production

# Pull in the compiled output and prod-only node_modules from the builder.
COPY --from=builder /build/package.json /build/package-lock.json ./
COPY --from=builder /build/node_modules ./node_modules
COPY --from=builder /build/dist ./dist
# app.ts is needed only when starting; we run from dist so it stays in.

# Shared data volume: the backend writes both hackathon.db (authoritative)
# and ai_shadow.db (write-through mirror for the AI service) here. The
# AI service reads only the shadow DB. Mounted via docker-compose.
RUN mkdir -p /data
ENV DB_PATH=/data/hackathon.db
ENV AI_SHADOW_DB_PATH=/data/ai_shadow.db

EXPOSE 8000

# Auto-seed wrapper: probes the agents table and runs dist/db/seed.js
# if empty (fresh volume), then execs the server. This makes
# `docker compose down -v && docker compose up --build` a one-command
# demo bootstrap — logins work without manual intervention.
#
# The seed itself uses INSERT OR IGNORE, so re-running on a populated
# DB is a no-op. If you wipe the agents table by hand, restart the
# backend and the seed repopulates.
COPY --chmod=755 docker-entrypoint.sh /usr/local/bin/
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["node", "dist/app.js"]