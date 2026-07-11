# Frontend Dockerfile.
#
# Three stages:
#   1. `deps`   — install all deps (incl. dev) for the build.
#   2. `build`  — run `next build` and emit `.next/standalone` (the
#                 Next.js self-contained bundle enabled in next.config.ts).
#   3. `runtime`— slim image with only the standalone bundle + static assets.
#
# Why: dev deps (tailwind, eslint, typescript) ship only inside the
# build stage. The runtime image carries the prebuilt standalone output
# so the container starts in <1s — no node_modules, no dev tooling.

# ---------- deps ----------
FROM node:22-bookworm-slim AS deps

WORKDIR /build

COPY package.json package-lock.json ./
RUN npm ci

# ---------- build ----------
FROM deps AS build

WORKDIR /build

COPY next.config.ts tsconfig.json postcss.config.mjs eslint.config.mjs ./
COPY next-env.d.ts ./
COPY public ./public
COPY src ./src

# BACKEND_URL is read at runtime by the rewrite handler. We pass it
# through to the build so dead-code-elimination doesn't strip it.
ARG BACKEND_URL=http://backend:8000
ENV NEXT_TELEMETRY_DISABLED=1
ENV BACKEND_URL=${BACKEND_URL}

RUN npx next build

# ---------- runtime ----------
FROM node:22-bookworm-slim AS runtime

WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME=0.0.0.0

# Standalone bundle: Next traces only the modules it loads at runtime and
# ships them inside `.next/standalone`. Server.js is the entrypoint.
COPY --from=build /build/.next/standalone ./
# Static assets: served by Next's standalone server, but it doesn't bundle
# `public/` or `.next/static/` so we copy those across explicitly.
COPY --from=build /build/public ./public
COPY --from=build /build/.next/static ./.next/static

# Backend URL is fixed at compose-network DNS name `backend`. Override
# at runtime with `-e BACKEND_URL=...` if running outside compose.
ARG BACKEND_URL=http://backend:8000
ENV BACKEND_URL=${BACKEND_URL}

EXPOSE 3000

ENTRYPOINT ["node", "server.js"]