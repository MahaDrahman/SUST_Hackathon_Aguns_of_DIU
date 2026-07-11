export default function Home() {
  return (
    <div className="flex flex-col items-center justify-center py-24 px-4">
      <h1 className="text-4xl font-bold text-center mb-4">Multi-Provider Agent Dashboard</h1>
      <p className="text-lg text-zinc-600 text-center max-w-xl mb-12">
        A decision-support prototype for multi-provider super agents to manage liquidity,
        detect unusual activity, and coordinate responses across providers.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 w-full max-w-lg">
        <a href="/admin" className="flex flex-col items-center gap-2 p-8 rounded-xl border bg-white shadow hover:shadow-md">
          <span className="text-3xl">&#9881;</span>
          <span className="font-semibold text-lg">Admin Panel</span>
          <span className="text-sm text-zinc-500 text-center">View all system data</span>
        </a>
        <a href="/simulate" className="flex flex-col items-center gap-2 p-8 rounded-xl border bg-white shadow hover:shadow-md">
          <span className="text-3xl">&#127918;</span>
          <span className="font-semibold text-lg">Simulation</span>
          <span className="text-sm text-zinc-500 text-center">Act as a stakeholder</span>
        </a>
      </div>
    </div>
  );
}
