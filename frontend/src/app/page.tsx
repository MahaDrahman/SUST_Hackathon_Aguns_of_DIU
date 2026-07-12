import Link from 'next/link';

export default function Home() {
  const cards = [
    { href: '/admin', icon: '⚙', label: 'Admin Panel', desc: 'View all system data' },
    { href: '/simulate', icon: '🎮', label: 'Simulation', desc: 'Act as a stakeholder' },
    { href: '/admin/metrics', icon: '📊', label: 'Metrics', desc: '§12 evidence dashboard' },
    { href: '/admin/scenarios', icon: '🎬', label: 'Scenarios', desc: '§11 demo walkthrough' },
  ];
  return (
    <div className="flex flex-col items-center justify-center py-24 px-4">
      <h1 className="text-4xl font-bold text-center mb-4">Multi-Provider Agent Dashboard</h1>
      <p className="text-lg text-zinc-600 text-center max-w-xl mb-12">
        A decision-support prototype for multi-provider super agents to manage liquidity,
        detect unusual activity, and coordinate responses across providers.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6 w-full max-w-3xl">
        {cards.map(c => (
          <Link key={c.href} href={c.href} className="flex flex-col items-center gap-2 p-8 rounded-xl border bg-white shadow hover:shadow-md transition-shadow">
            <span className="text-3xl" aria-hidden>{c.icon}</span>
            <span className="font-semibold text-lg">{c.label}</span>
            <span className="text-sm text-zinc-500 text-center">{c.desc}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
