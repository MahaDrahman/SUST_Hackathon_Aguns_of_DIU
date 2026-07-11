export default function SimulatePage() {
  const roles = [
    { key: 'agent', label: 'Agent', href: '/simulate/agent' },
    { key: 'customer', label: 'Customer', href: '/simulate/customer' },
    { key: 'field_officer', label: 'Field Officer', href: '/simulate/agent' },
    { key: 'area_manager', label: 'Area Manager', href: '/admin' },
    { key: 'central_ops', label: 'Central Ops', href: '/admin' },
    { key: 'risk_analyst', label: 'Risk Analyst', href: '/simulate/agent' },
    { key: 'management', label: 'Management', href: '/admin' },
  ];

  return (
    <div className="p-6 max-w-4xl mx-auto">
      <h1 className="text-2xl font-bold mb-2">Simulation Hub</h1>
      <p className="text-zinc-600 mb-8">Select a stakeholder role.</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {roles.map(r => (
          <a key={r.key} href={r.href}
            className="flex flex-col gap-1 p-5 rounded-xl border bg-white shadow-sm hover:shadow-md"
          >
            <span className="font-semibold">{r.label}</span>
            <span className="text-sm text-zinc-500">{r.key}</span>
          </a>
        ))}
      </div>
    </div>
  );
}
