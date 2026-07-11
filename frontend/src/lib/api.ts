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
    get: (id: number) => request(`/operations/alerts/${id}`),
    create: (body: any) => request('/operations/alerts', { method: 'POST', body: JSON.stringify(body) }),
    update: (id: number, body: any) => request(`/operations/alerts/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
    history: (id: number) => request(`/operations/alerts/${id}/history`),
    scan: () => request('/operations/alerts/scan', { method: 'POST' }),
    markSeen: (id: number) => request(`/operations/alerts/${id}/seen`, { method: 'POST' }),
  },
  insights: {
    crossProvider: (params?: Record<string, string>) => {
      const qs = params ? '?' + new URLSearchParams(params).toString() : '';
      return request(`/operations/insights/cross-provider${qs}`);
    },
    hotspots: (params?: Record<string, string>) => {
      const qs = params ? '?' + new URLSearchParams(params).toString() : '';
      return request(`/operations/insights/hotspots${qs}`);
    },
    whatIf: (agentId: number, body: { shared_cash?: number; provider?: Record<string, number> }) =>
      request(`/operations/agents/${agentId}/what-if`, { method: 'POST', body: JSON.stringify(body) }),
  },
};
