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
