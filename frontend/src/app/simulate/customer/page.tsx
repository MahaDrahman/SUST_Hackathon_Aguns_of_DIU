'use client';

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

export default function CustomerPage() {
  const [agents, setAgents] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [recentAccounts, setRecentAccounts] = useState<string[]>([]);
  const [selectedAgent, setSelectedAgent] = useState('');
  const [selectedProvider, setSelectedProvider] = useState('');
  const [amount, setAmount] = useState('');
  const [type, setType] = useState<'cash_in' | 'cash_out'>('cash_out');
  const [accountId, setAccountId] = useState('');
  const [log, setLog] = useState<string[]>([]);
  const [recentTxs, setRecentTxs] = useState<any[]>([]);
  // The latest agent state — used to show "what the AI saw after my
  // transaction" the moment the user submits, so a successful send has
  // visible consequences (refreshed balances + the most recent alert
  // title). Loaded on first agent selection + after every send.
  const [agentLiquidity, setAgentLiquidity] = useState<any | null>(null);
  const [agentAlerts, setAgentAlerts] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api.stakeholders.list()
      .then(d => {
        const ag = d.filter((s: any) => s.role === 'agent');
        setAgents(ag);
        // Default the first agent so the page isn't empty on load. The
        // user can override via the dropdown.
        if (ag.length > 0) setSelectedAgent(String(ag[0].id));
      });
    api.providers.list()
      .then(p => {
        setProviders(p);
        if (p.length > 0) setSelectedProvider(String(p[0].id));
      });
    loadRecent();
  }, []);

  // Whenever the selected agent changes, fetch its current liquidity
  // and open-alerts snapshot so the right pane is always populated.
  useEffect(() => {
    if (!selectedAgent) {
      setAgentLiquidity(null);
      setAgentAlerts([]);
      return;
    }
    const id = Number(selectedAgent);
    api.liquidity.get(id).then(setAgentLiquidity).catch(() => setAgentLiquidity(null));
    api.alerts.list({ agent_id: String(id), limit: '5' }).then(setAgentAlerts).catch(() => setAgentAlerts([]));
  }, [selectedAgent]);

  const loadRecent = () => {
    api.transactions.list({ limit: '50' })
      .then(d => {
        setRecentTxs(d);
        // Pull distinct account_ids from the recent tx pool so the user
        // can pick one rather than typing from scratch. The pool grows
        // each tx; this keeps the dropdown fresh.
        const ids = Array.from(new Set((d as any[]).map((t: any) => t.account_id).filter(Boolean))) as string[];
        setRecentAccounts(ids.slice(0, 50));
        if (!accountId && ids.length > 0) setAccountId(ids[0]);
      })
      .catch(() => {});
  };

  const sendTransaction = async () => {
    setError('');
    const amt = parseFloat(amount);
    if (!selectedAgent || !selectedProvider || !amount) {
      setError('Pick an agent, provider, and amount first.');
      return;
    }
    if (isNaN(amt) || amt <= 0) {
      setError('Amount must be a positive number.');
      return;
    }
    setBusy(true);
    try {
      const res = await api.transactions.create({
        agent_id: Number(selectedAgent),
        provider_id: Number(selectedProvider),
        type,
        amount: amt,
        account_id: accountId || undefined,
      });
      addLog(`${type === 'cash_out' ? 'Cash-out' : 'Cash-in'} ৳${amt} via agent ${selectedAgent} [tx#${res.id}]`);
      loadRecent();
      // Refresh the right-side snapshot so the user immediately sees
      // the new balance + the most recent alert (if any).
      const id = Number(selectedAgent);
      api.liquidity.get(id).then(setAgentLiquidity).catch(() => {});
      api.alerts.list({ agent_id: String(id), limit: '5' }).then(setAgentAlerts).catch(() => {});
    } catch (e: any) {
      const msg = e?.message || 'Transaction failed';
      setError(msg);
      addLog(`Error: ${msg}`);
    } finally {
      setBusy(false);
    }
  };

  const addLog = (msg: string) => setLog(prev => [msg, ...prev].slice(0, 20));

  // Tiny KPI bar — what the customer-impact number *is* right now for
  // the selected agent. We surface total balance + open-alert count so
  // it ties back to the alerts page without forcing the user to leave
  // the simulation.
  const totalBalance = (() => {
    if (!agentLiquidity) return null;
    const bal = (agentLiquidity.balances || []).reduce(
      (s: number, b: any) => s + (b.e_money_balance ?? 0),
      0,
    );
    return (agentLiquidity.shared_cash ?? 0) + bal;
  })();

  return (
    <div className="p-6 max-w-4xl mx-auto">
      <h1 className="text-2xl font-bold mb-2">Customer Simulation</h1>
      <p className="text-zinc-600 mb-6">Send money or request cash-out from an agent.</p>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border rounded-xl p-6 shadow-sm">
          <h2 className="font-semibold mb-4">New Transaction</h2>
          <div className="space-y-4">
            <div>
              <label className="text-sm font-medium text-zinc-600">Transaction Type</label>
              <div className="flex gap-2 mt-1">
                <button
                  onClick={() => setType('cash_out')}
                  className={`px-4 py-2 rounded-lg text-sm font-medium ${type === 'cash_out' ? 'bg-red-600 text-white' : 'bg-zinc-100'}`}
                >
                  Cash Out
                </button>
                <button
                  onClick={() => setType('cash_in')}
                  className={`px-4 py-2 rounded-lg text-sm font-medium ${type === 'cash_in' ? 'bg-green-600 text-white' : 'bg-zinc-100'}`}
                >
                  Cash In
                </button>
              </div>
            </div>

            <div>
              <label className="text-sm font-medium text-zinc-600">Agent</label>
              <select
                className="w-full border rounded-lg px-3 py-2 mt-1"
                value={selectedAgent}
                onChange={e => setSelectedAgent(e.target.value)}
              >
                <option value="">Select agent...</option>
                {agents.map((a: any) => (
                  <option key={a.id} value={a.id}>{a.name} ({a.area})</option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-sm font-medium text-zinc-600">Provider</label>
              <select
                className="w-full border rounded-lg px-3 py-2 mt-1"
                value={selectedProvider}
                onChange={e => setSelectedProvider(e.target.value)}
              >
                <option value="">Select provider...</option>
                {providers.map((p: any) => (
                  <option key={p.id} value={p.id}>{p.display_name}</option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-sm font-medium text-zinc-600">Amount (BDT)</label>
              <input
                type="number"
                min={1}
                className="w-full border rounded-lg px-3 py-2 mt-1"
                value={amount}
                onChange={e => setAmount(e.target.value)}
                placeholder="e.g. 5000"
              />
            </div>

            <div>
              <label className="text-sm font-medium text-zinc-600">Account ID</label>
              <div className="flex gap-2 mt-1">
                <input
                  list="recent-accounts"
                  type="text"
                  className="flex-1 border rounded-lg px-3 py-2"
                  value={accountId}
                  onChange={e => setAccountId(e.target.value)}
                  placeholder="pick or type an account id"
                />
                <datalist id="recent-accounts">
                  {recentAccounts.map(a => <option key={a} value={a} />)}
                </datalist>
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                {recentAccounts.length > 0
                  ? `Recent account pool (${recentAccounts.length}): ${recentAccounts.slice(0, 3).join(', ')}…`
                  : 'No recent accounts — type one in.'}
              </p>
            </div>

            {error && (
              <div className="bg-red-50 border border-red-200 text-red-800 rounded-lg p-2 text-xs">
                {error}
              </div>
            )}

            <button
              onClick={sendTransaction}
              disabled={busy || !selectedAgent || !selectedProvider || !amount}
              className="w-full bg-blue-600 text-white py-2 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-40"
            >
              {busy ? 'Sending…' : 'Send Transaction'}
            </button>
          </div>
        </div>

        <div className="space-y-6">
          {/* Live snapshot — what the AI/agent sees right now for this
              agent. Surfaces immediately after the user sends so the
              "simulation" has visible consequences. */}
          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <h2 className="font-semibold mb-3">After my transaction</h2>
            {selectedAgent && agentLiquidity ? (
              <>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div className="bg-zinc-50 rounded-lg p-3">
                    <div className="text-xs text-zinc-500">Total balance</div>
                    <div className="text-lg font-bold tabular-nums">
                      ৳{(totalBalance ?? 0).toLocaleString()}
                    </div>
                  </div>
                  <div className="bg-zinc-50 rounded-lg p-3">
                    <div className="text-xs text-zinc-500">Open alerts</div>
                    <div className="text-lg font-bold tabular-nums">{agentAlerts.length}</div>
                  </div>
                </div>
                <div className="mt-3">
                  <div className="text-xs font-medium text-zinc-500 uppercase mb-1">
                    Last 5 alerts on this agent
                  </div>
                  {agentAlerts.length === 0 ? (
                    <p className="text-xs text-zinc-400">No alerts yet — AI hasn&apos;t flagged this agent.</p>
                  ) : (
                    <ul className="text-xs space-y-1">
                      {agentAlerts.map((a: any) => (
                        <li key={a.id} className="border-b last:border-0 py-1 flex gap-2">
                          <span className="text-zinc-500 tabular-nums">{a.created_at?.slice(11, 19)}</span>
                          <span className="font-mono">{a.ai_type ?? a.type}</span>
                          <span className="text-zinc-500 truncate flex-1">
                            {a.recommended_action || a.status}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </>
            ) : (
              <p className="text-sm text-zinc-400">Pick an agent to see live state.</p>
            )}
          </div>

          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <h2 className="font-semibold mb-3">Action Log</h2>
            <div className="max-h-48 overflow-auto text-sm">
              {log.map((msg, i) => (
                <div key={i} className="py-1 border-b text-zinc-600">{msg}</div>
              ))}
              {log.length === 0 && <p className="text-zinc-400">No transactions yet</p>}
            </div>
          </div>

          <div className="bg-white border rounded-xl p-5 shadow-sm">
            <h2 className="font-semibold mb-3">Recent Transactions</h2>
            <div className="max-h-48 overflow-auto text-sm">
              <table className="w-full">
                <thead><tr className="text-left text-zinc-500"><th>Type</th><th>Provider</th><th>Amount</th><th>Account</th><th>Time</th></tr></thead>
                <tbody>
                  {recentTxs.slice(0, 10).map((t: any) => (
                    <tr key={t.id} className="border-t">
                      <td className={t.type === 'cash_out' ? 'text-red-600' : 'text-green-600'}>{t.type}</td>
                      <td>{t.display_name}</td>
                      <td>৳{t.amount}</td>
                      <td className="text-xs">{t.account_id}</td>
                      <td className="text-xs">{t.created_at?.slice(11, 19)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
