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

  useEffect(() => {
    api.stakeholders.list().then(d => {
      setAgents(d.filter((s: any) => s.role === 'agent'));
    });
    api.providers.list().then(setProviders);
    loadRecent();
  }, []);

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
    if (!selectedAgent || !selectedProvider || !amount) return;
    try {
      const res = await api.transactions.create({
        agent_id: Number(selectedAgent),
        provider_id: Number(selectedProvider),
        type,
        amount: Number(amount),
        account_id: accountId,
      });
      addLog(`${type === 'cash_out' ? 'Cash-out' : 'Cash-in'} ৳${amount} via agent ${selectedAgent} [tx#${res.id}]`);
      loadRecent();
    } catch (e: any) {
      addLog(`Error: ${e.message}`);
    }
  };

  const addLog = (msg: string) => setLog(prev => [msg, ...prev].slice(0, 20));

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

            <button
              onClick={sendTransaction}
              disabled={!selectedAgent || !selectedProvider || !amount}
              className="w-full bg-blue-600 text-white py-2 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-40"
            >
              Send Transaction
            </button>
          </div>
        </div>

        <div className="space-y-6">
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
                  {recentTxs.map((t: any) => (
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
