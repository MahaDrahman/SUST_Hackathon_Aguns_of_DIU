# Agun Frontend

Next.js admin dashboard for the multi-provider agent MFS prototype
bKash SUST CSE Carnival 2026.

## What this is

A decision-support UI for super agents that manage liquidity across
multiple mobile money providers (bKash, Nagad, Rocket, …), detect
unusual activity, and coordinate responses. The frontend talks to
two backend services (see `backend/README.md`):

- **Backend** (`localhost:8000`) — owns the source-of-truth database,
  exposes REST endpoints under `/api/v1/*`.
- **AI service** (`localhost:8001`) — read-only detector fleet that
  scores transactions on a shadow copy of the database. The backend
  proxies AI endpoints under `/api/v1/operations/{forecast,
  anomalies, narrate, data-quality, calibration, metrics}`.

## Pages

| Route | What it shows | API endpoints used |
|---|---|---|
| `/` | 4-card landing: Admin, Simulation, Metrics, Scenarios | — |
| `/admin/login` | Login form. Demo: `admin` / `password123` | `POST /users/login` |
| `/admin` | KPI strip + detector volume bar + 24h tx sparkline + agent liquidity table + recent alerts feed | `/stakeholders`, `/operations/providers`, `/operations/transactions`, `/operations/alerts`, `/operations/agents/liquidity`, `/operations/alerts/scan` |
| `/admin/alerts` | Full alerts table with the 13-detector filter chips + breakdown panel + audit history timeline; language toggle EN/BN | `/operations/alerts`, `/operations/alerts/{id}/history`, `/operations/alerts/{id}/{seen,resolve}` |
| `/admin/metrics` | §12 evidence dashboard: detector volume bars + FPR + explanation coverage ring + latency p50/p95 | `/operations/metrics` |
| `/admin/transactions` | Tx browser + 24h pure-SVG area chart | `/operations/transactions` |
| `/admin/stakeholders` | User list with role filter chips + inline Add form | `/stakeholders`, `POST /stakeholders` |
| `/admin/stakeholders/[id]` | Profile: header + liquidity card + open alerts list + recent tx + audit timeline | `/stakeholders/{id}`, `/operations/agents/{id}/liquidity`, `/operations/alerts?agent_id=`, `/operations/transactions?agent_id=` |
| `/admin/providers` | Provider card grid (display name, e-money, open alerts, top detector, 24h sparkline) | `/operations/providers`, `/operations/transactions`, `/operations/alerts` |
| `/admin/data-quality` | Feed freshness table + balance conflicts table; LOW-confidence banner when data is degraded | `/operations/data-quality` (AI proxy) |
| `/admin/calibration` | Per-detector multiplier gauges from the auto-tuner | `/operations/calibration` (AI proxy) |
| `/admin/scenarios` | 4-card §11 demo walkthrough (Hidden shortage, Liquidity+anomaly, Data inconsistency, Coordinated response) | links to other pages |
| `/simulate` | Hub of role-based entry points; dynamic cards from the live stakeholder list | `/stakeholders` |
| `/simulate/agent?selectedId=N` | Agent dashboard: drawer + balances + projection + recent alerts + narrative pill | many, including AI `/forecast`, `/anomalies`, `/narrate` |
| `/simulate/customer` | New-transaction form with live datalist of recent account_ids from the tx pool | `/stakeholders`, `/operations/providers`, `/operations/transactions` |

## Architecture

- **Framework**: Next.js 16 App Router with `'use client'` directives
  on every page that uses hooks (effectively all of them).
- **Auth**: `lib/auth-context.tsx` keeps the JWT and user in
  `localStorage` (`agun_admin`), provides `useAuth()` returning
  `{ user, authedApi, login, logout }`. `authedApi` is a thin
  wrapper around `fetch` that adds the `Authorization: Bearer`
  header and surfaces JSON error messages.
- **i18n**: `lib/locale-context.tsx` exposes `useLocale()` returning
  `{ lang, setLang, isBn, t }`. Currently EN-only labels in the
  dictionary; Bengali support is via the AI's `ai_explanation_bn`
  field which renders with `lang="bn"`.
- **Charts**: `lib/chart-utils.ts` exposes `barWidths`, `linePath`,
  `areaPath`, `PALETTE`, `paletteColor`. All charts in the app are
  composed inline from these primitives — no chart library.
- **Fonts**: `next/font/google` loads `Inter` (Latin) and
  `Noto Sans Bengali` so Bengali explanation strings render correctly.
- **Styling**: Tailwind via `@import "tailwindcss";` in `globals.css`.

## Why no chart library

The SUST problem statement's deploy constraint is a small Docker
image. The handbook cuts we identified: pulling recharts or
chart.js would add ~200 KB and a runtime dependency for charts
that are 80% horizontal bars + 20% area charts. A 200-line helper
file (`lib/chart-utils.ts`) covers everything we need.

## Local development

The frontend expects both backend services running. Easiest is
`docker compose up -d` from the repo root — see the top-level
`README.md`. Frontend only:

```bash
npm install
npm run dev   # http://localhost:3000
```

If the backend is unreachable, pages render their error states
gracefully (banner with the failing URL).

## Environment

The frontend talks to the backend via a relative URL
(`/api/v1/...`) so no env var is needed in development — Next.js's
built-in proxy forwards to `http://localhost:8000`. In production,
the deployment must preserve that proxy (Caddy / nginx / Next.js
rewrites).

## Build verification

```bash
npx tsc --noEmit     # exit 0
npx next build       # 17 routes prerendered, exit 0
```

## Why each page exists

Every page closes one or more gaps from the SUST problem statement
(`~/Downloads/sust_hackathon_problem_statement.md`):

| §7/§11/§12 gap | Closed by |
|---|---|
| Shared cash + separate provider balances | `/admin` liquidity table, `/admin/stakeholders/[id]` |
| Liquidity shortage detection with evidence + uncertainty | `/simulate/agent`, `/admin/alerts` panels |
| Anomaly detection with reason + evidence | `/admin/alerts` AnomalyDetailPanel |
| Careful "unusual / requires review" language | All alerts UI; LOW banner on data quality |
| Alert routing, ownership, ack/escalation/resolve | Owner column + audit timeline + resolve buttons on `/admin/alerts` |
| Filter by provider/agent/area/time | `/admin/transactions`, `/admin/alerts` chips |
| Evidence + history | audit_history timeline per alert |
| Bengali / Banglish narrative | `ai_explanation_bn` rendered with `lang="bn"` + Noto Sans Bengali font |
| Per-provider stats | `/admin/providers` |
| §11 scenarios | `/admin/scenarios` 4-card walkthrough |
| §12 metrics (precision/recall, FPR, coverage, latency) | `/admin/metrics` |

## Out of scope (post-hackathon)

- Graph-of-accounts visualization for multi-account linkage.
- Real-time WebSocket push (currently polling on refresh).
- Per-tenant theming.
- E2E test suite.
