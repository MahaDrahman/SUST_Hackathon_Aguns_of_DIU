const BASE = '/api/v1';

async function request(path: string, opts?: RequestInit) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...opts?.headers },
    ...opts,
  });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || 'Request failed');
  return json.data;
}

// Re-export the AnomalyType union so consumers can type their props
// without having to import from two places.
export type { AnomalyType } from './anomaly-types';

export const api = {
  stakeholders: {
    list: () => request('/stakeholders'),
    get: (id: number) => request(`/stakeholders/${id}`),
    create: (body: any) => request('/stakeholders', { method: 'POST', body: JSON.stringify(body) }),
  },
  providers: {
    list: () => request('/operations/providers'),
  },
  drawer: {
    get: (agentId: number) => request(`/operations/agents/${agentId}/drawer`),
    set: (agentId: number, physical_cash: number) =>
      request(`/operations/agents/${agentId}/drawer`, { method: 'PUT', body: JSON.stringify({ physical_cash }) }),
  },
  balances: {
    list: (agentId: number) => request(`/operations/agents/${agentId}/balances`),
    set: (agentId: number, provider_id: number, e_money_balance: number) =>
      request(`/operations/agents/${agentId}/balances`, { method: 'PUT', body: JSON.stringify({ provider_id, e_money_balance }) }),
  },
  liquidity: {
    get: (agentId: number) => request(`/operations/agents/${agentId}/liquidity`),
  },
  projection: {
    get: (agentId: number) => request(`/operations/agents/${agentId}/projection`),
  },
  transactions: {
    list: (params?: Record<string, string>) => {
      const qs = params ? '?' + new URLSearchParams(params).toString() : '';
      return request(`/operations/transactions${qs}`);
    },
    create: (body: any) => request('/operations/transactions', { method: 'POST', body: JSON.stringify(body) }),
  },
  alerts: {
    list: (params?: Record<string, string>) => {
      const qs = params ? '?' + new URLSearchParams(params).toString() : '';
      return request(`/operations/alerts${qs}`);
    },
    create: (body: any) => request('/operations/alerts', { method: 'POST', body: JSON.stringify(body) }),
    update: (id: number, body: any) => request(`/operations/alerts/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
    history: (id: number) => request(`/operations/alerts/${id}/history`),
    scan: () => request('/operations/alerts/scan', { method: 'POST' }),
    markSeen: (id: number) => request(`/operations/alerts/${id}/seen`, { method: 'POST' }),
    // Phase-7: outcome resolution. POSTs the analyst's decision
    // (confirmed / false_positive / inconclusive) to the backend; the
    // audit row is the source of truth and AI forwarding is
    // fire-and-forget.
    resolve: (id: number, outcome: 'confirmed' | 'false_positive' | 'inconclusive', note?: string) =>
      request(`/operations/alerts/${id}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ outcome, note }),
      }),
  },
  // Phase-7: auto-calibration dashboard. Backend proxies the AI
  // service's /metrics/auto-calibration endpoint here. Read-only.
  calibration: {
    get: () => request('/operations/calibration'),
  },
  // §12 evidence: combined metrics for the Metrics page.
  metrics: {
    get: () => request('/operations/metrics'),
  },
  // AI per-agent narratives (bilingual template renderer).
  narrate: (agentId: number, template_key: string, vars: Record<string, unknown>) =>
    request(`/operations/agents/${agentId}/narrate`, {
      method: 'POST',
      body: JSON.stringify({ template_key, vars }),
    }),
  // AI per-agent anomaly list (the raw detector output).
  aiAnomalies: (agentId: number) => request(`/operations/agents/${agentId}/anomalies`),
  // AI per-agent liquidity forecast (24h projection).
  aiForecast: (agentId: number) => request(`/operations/agents/${agentId}/forecast`),
  // Data quality: feed freshness + balance conflicts.
  dataQuality: () => request('/operations/data-quality'),
  // Stakeholder CRUD (admin side).
  stakeholdersUpdate: (id: number, body: any) =>
    request(`/stakeholders/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  stakeholdersDelete: (id: number) =>
    request(`/stakeholders/${id}`, { method: 'DELETE' }),
};
