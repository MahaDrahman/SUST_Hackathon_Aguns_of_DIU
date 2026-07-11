# Fardin's Prompts - Session 8

1. "/home/fardin/hackathon.md" — based on the document, i'm trying to complete "Without AI, pure logic, math" part. i have completed the first 4 so far. complete rest of the features; both backend and frontend as well as integration

   (during implementation) skip rule based anomaly

2. document all the prompts of this session into LLM_Prompt_History -> fardin.md file then commit the changes

# Fardin's Prompts - Session 7

1. "/home/fardin/hackathon.md" — i was having issue on alert system. suppose i had no cash. i wouldve get an alert. then i cash in. then again cash out. but i won't get any error then. can you check the bug in backend and fix

2. i want to store all the alerts in the DB but show only the recent/unseen — is it done in this way? if no then implement it. also, i cash out 90% of cash and i'm seeing: anomaly — Check if agent is still active. Recent transaction data is needed for reliable projection. [open]

3. document the prompts into LLM_History -> fardin.md and commit the changes

# Fardin's Prompts - Session 6

1. What did we do so far?

2. And is the data coming from DB? You are calculating the depletion rate and remaining time from transactions, right?

3. In the agent dashboard, I should be able to see data for all the agents, not just one. The dropdown is there but nothing is there to choose. Seed some agent data with transactions if needed.

4. Move the LLM_Prompt_History.md into a folder: "LLM History" and create a file for me: "fardin.md". Current LLM history contains only my prompts. Add my this session's prompt into the file then commit the changes.
# LLM Prompt History

## Session 1: Initial Setup & Schema Migration
- Migrated from MongoDB to SQLite (better-sqlite3)
- Created schemas: agents, providers, cash_drawer, provider_balances, transactions, alerts, alert_history
- Fixed agents table: added password and role columns with migrations for existing DBs
- Fixed register API to actually store hashed passwords

## Session 2: Backend CRUD APIs
- Created stakeholders API (CRUD for agents/users with roles)
- Created operations API (providers, drawer, balances, transactions, alerts)
- Created seed script with 10 stakeholders, 3 providers, sample transactions
- Added alert_history for audit trail
- Wired up all routes: /api/v1/users, /api/v1/stakeholders, /api/v1/operations

## Session 3: Admin JWT Auth
- Added secret to .env configuration
- Updated login to return user info (id, name, role) alongside JWT token
- Created auth middleware (authenticate, requireAdmin)
- Protected routes: stakeholder mutations, provider creation, alert status updates, user registration
- Added admin-only guard for operations routes

## Session 4: Frontend Scaffold (Next.js 16)
- Created Next.js App Router project with Tailwind v4
- Landing page with navigation to Admin and Simulation sections
- Admin panel page with data viewer tabs
- Simulation hub with role selector
- Agent dashboard with cash drawer, balances, alerts, transactions
- Customer page with send money/cash-out form
- Auth context with login/logout, localStorage persistence, Bearer token injection
- Admin login page at /admin/login
- Admin layout with sidebar navigation and auth guard
- Admin dashboard with summary cards and data tables

## Session 5: Backend Liquidity & Frontend Auth Fix
- Added getLiquidity() and getAllAgentLiquidity() schema queries
- Added liquidity endpoints: GET /agents/liquidity, GET /agents/:agentId/liquidity
- Moved operations routes under blanket authenticate + requireAdmin middleware
- Frontend: Added liquidity API client method
- Frontend: Admin dashboard with liquidity portfolio view
- Fixed: Operations routes locked behind admin auth, breaking simulation pages

## Session 6: Agent dropdown data + LLM history folder migration
- Seeded multiple agents (Rahman, Karim, Hasina, Jamal, Shamim) with fresh transactions so the agent dropdown has options
- Moved LLM prompt history into `LLM History/fardin.md`

## Session 7: Alert system bugs fixed
- Fixed: alert not regenerating after refill — autoGenerateAlerts now re-creates alerts when conditions return (previously stayed "resolved")
- Fixed: false-positive "stale data" anomaly on active low-volume agents — gate on real staleness (no tx in 30+ min), not raw confidence < 0.4
- Added `seen`/`seen_at` columns + `markAlertSeen` endpoint + UI toggle so alerts are stored forever but the active view filters unseen by default
- Audit history rows logged for every status change and every mark-seen

## Session 8: "Without AI" remaining features wired end-to-end
- Added `utils/explanations.ts` — Bengali/Banglish/English templates for liquidity + stale-data alerts (pure string formatting)
- Added `utils/alert-decorator.ts` — decorates every alert row with `explanation_en`/`explanation_bn`/`explanation_banglish`
- Strengthened alert state machine: `VALID_TRANSITIONS` whitelist in schemas; `updateAlertStatus` rejects invalid transitions with 400
- Added `getAlertById`; new route `GET /operations/alerts/:id`
- Alerts list now supports filter params (`severity`, `type`, `provider_id`, `area`) + `prioritized=true` computed priority sort
- Surfaced `minutes_since_last_tx` in projection + anomaly evidence so the bn text says "140 minutes ago" not "unknown"
- Frontend: `lib/locale-context.tsx` + `components/LocaleToggle.tsx` (EN/বাং/Bgl) wired into the root layout
- Frontend: new `/admin/alerts` page with filters, prioritized sort, detail modal (bilingual explanation, raw evidence JSON, coordination workflow with only-valid transitions, full audit history timeline)
- Frontend: `simulate/agent` page now renders locale-aware alert explanation + priority
- E2E test script (`/tmp/e2e.js`) walks the full flow and passes, including a rejected invalid state transition
