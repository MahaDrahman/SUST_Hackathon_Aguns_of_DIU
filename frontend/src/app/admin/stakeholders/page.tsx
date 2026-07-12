'use client';

/**
 * /admin/stakeholders — list + CRUD for agents/officers/managers.
 *
 * Replaces the previously-404 sidebar link. Renders one row per
 * stakeholder with role filter chips. Click a row → /admin/stakeholders/[id].
 * The "Add" form posts via api.stakeholders.create and refreshes the list.
 */

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

interface Stakeholder {
  id: number;
  name: string;
  phone: string;
  role: string;
  area: string | null;
  created_at?: string;
}

const ROLES = ['all', 'admin', 'agent', 'field_officer', 'area_manager', 'central_ops', 'risk_analyst', 'customer'];

export default function StakeholdersPage() {
  const [stakeholders, setStakeholders] = useState<Stakeholder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<string>('all');
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ name: '', phone: '', password: '', role: 'agent', area: '' });
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const refresh = () => {
    setLoading(true);
    api.stakeholders.list()
      .then(d => setStakeholders(d as Stakeholder[]))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(refresh, []);

  const filtered = stakeholders.filter(s => filter === 'all' || s.role === filter);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError('');
    setSubmitting(true);
    try {
      await api.stakeholders.create({
        name: form.name.trim(),
        phone: form.phone.trim(),
        password: form.password,
        role: form.role,
        area: form.area.trim() || undefined,
      });
      setForm({ name: '', phone: '', password: '', role: 'agent', area: '' });
      setShowForm(false);
      refresh();
    } catch (err: any) {
      setSubmitError(err.message ?? 'failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Stakeholders</h1>
      <p className="text-sm text-zinc-500 mb-6">All users across roles. Click a row to open the agent profile.</p>

      {/* Filter chips */}
      <div className="flex gap-2 flex-wrap mb-4">
        {ROLES.map(r => {
          const count = r === 'all' ? stakeholders.length : stakeholders.filter(s => s.role === r).length;
          return (
            <button
              key={r}
              onClick={() => setFilter(r)}
              className={`px-3 py-1.5 rounded-full text-xs border transition-colors ${
                filter === r ? 'bg-blue-600 text-white border-blue-600' : 'bg-white text-zinc-700 border-zinc-200 hover:border-zinc-400'
              }`}
            >
              {r} <span className="opacity-60">({count})</span>
            </button>
          );
        })}
        <button
          onClick={() => setShowForm(v => !v)}
          className="ml-auto px-3 py-1.5 rounded-full text-xs bg-zinc-900 text-white hover:bg-zinc-700"
        >
          {showForm ? 'Cancel' : '+ Add stakeholder'}
        </button>
      </div>

      {showForm && (
        <form onSubmit={submit} className="bg-white border rounded-xl p-4 shadow-sm mb-4 grid grid-cols-1 md:grid-cols-5 gap-3 text-sm">
          <input required placeholder="Name" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} className="border rounded px-2 py-1.5" />
          <input required placeholder="Phone (login)" value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value })} className="border rounded px-2 py-1.5" />
          <input required type="password" placeholder="Password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} className="border rounded px-2 py-1.5" />
          <select value={form.role} onChange={e => setForm({ ...form, role: e.target.value })} className="border rounded px-2 py-1.5 bg-white">
            {ROLES.filter(r => r !== 'all').map(r => <option key={r} value={r}>{r}</option>)}
          </select>
          <input placeholder="Area (optional)" value={form.area} onChange={e => setForm({ ...form, area: e.target.value })} className="border rounded px-2 py-1.5" />
          <div className="md:col-span-5 flex items-center gap-3">
            <button disabled={submitting} className="px-4 py-1.5 rounded bg-blue-600 text-white text-sm disabled:opacity-50 hover:bg-blue-700">{submitting ? 'Saving…' : 'Save'}</button>
            {submitError && <span className="text-red-600 text-xs">{submitError}</span>}
          </div>
        </form>
      )}

      <div className="bg-white border rounded-xl shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-zinc-50 text-xs text-zinc-500 uppercase tracking-wide">
            <tr>
              <th className="text-left px-3 py-2">Name</th>
              <th className="text-left px-3 py-2">Phone</th>
              <th className="text-left px-3 py-2">Role</th>
              <th className="text-left px-3 py-2">Area</th>
              <th className="text-left px-3 py-2">Since</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={5} className="px-3 py-8 text-center text-zinc-400">Loading…</td></tr>
            ) : error ? (
              <tr><td colSpan={5} className="px-3 py-8 text-center text-red-600">{error}</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={5} className="px-3 py-8 text-center text-zinc-400">No stakeholders match the filter.</td></tr>
            ) : filtered.map(s => (
              <tr key={s.id} className="border-t border-zinc-100 hover:bg-zinc-50">
                <td className="px-3 py-2">
                  <Link href={`/admin/stakeholders/${s.id}`} className="text-blue-700 hover:underline font-medium">
                    {s.name}
                  </Link>
                </td>
                <td className="px-3 py-2 text-zinc-700 tabular-nums">{s.phone}</td>
                <td className="px-3 py-2">
                  <span className="text-xs px-2 py-0.5 rounded bg-zinc-100 text-zinc-700 capitalize">{s.role}</span>
                </td>
                <td className="px-3 py-2 text-zinc-700">{s.area ?? '—'}</td>
                <td className="px-3 py-2 text-zinc-500 text-xs">{s.created_at ? new Date(s.created_at).toLocaleDateString() : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
