'use client';

import { useState } from 'react';
import { useAuth } from '@/lib/auth-context';
import { useRouter } from 'next/navigation';

export default function AdminLoginPage() {
  const { login } = useAuth();
  const router = useRouter();
  const [phone, setPhone] = useState('admin');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      await login(phone, password);
      router.replace('/admin');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Login failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex items-center justify-center min-h-[60vh] px-4">
      <form onSubmit={handleSubmit} className="w-full max-w-sm bg-white border rounded-xl p-8 shadow-sm">
        <h1 className="text-xl font-bold mb-6 text-center">Admin Login</h1>

        {error && (
          <div className="mb-4 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
            {error}
          </div>
        )}

        <div className="mb-4">
          <label className="text-sm font-medium text-zinc-600">Phone</label>
          <input
            type="text"
            value={phone}
            onChange={e => setPhone(e.target.value)}
            className="w-full border rounded-lg px-3 py-2 mt-1"
            placeholder="admin"
            required
          />
        </div>

        <div className="mb-6">
          <label className="text-sm font-medium text-zinc-600">Password</label>
          <input
            type="password"
            value={password}
            onChange={e => setPassword(e.target.value)}
            className="w-full border rounded-lg px-3 py-2 mt-1"
            placeholder="password123"
            required
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className="w-full bg-blue-600 text-white py-2 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-40"
        >
          {loading ? 'Logging in...' : 'Login'}
        </button>

        <p className="mt-4 text-xs text-zinc-400 text-center">
          Demo credentials: <span className="font-mono">admin</span> / <span className="font-mono">password123</span>
        </p>
      </form>
    </div>
  );
}
