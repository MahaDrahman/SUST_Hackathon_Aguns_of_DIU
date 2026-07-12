'use client';

/**
 * /admin/scenarios — §11 demo walkthrough.
 *
 * Four cards matching the SUST problem statement's mandatory
 * scenarios. Each card is a one-click "Play this scenario" that
 * navigates to the right page with the right pre-selection:
 *   A. Hidden shortage   → /simulate/agent?selectedId=2 with the
 *                          most pressured provider's projection panel
 *                          highlighted. AI narrates in BN.
 *   B. Liquidity + anomaly → /admin/alerts?agent_id=2 with the highest
 *                          severity open alert preselected.
 *   C. Data inconsistency → /admin/data-quality with the conflict list
 *                          scrolled into view.
 *   D. Coordinated response → /admin/alerts?status=open&severity=critical
 *                          + audit history side panel.
 *
 * The cards don't auto-fire any side effects — they're tour-stops,
 * not automation. A demo judge clicks the card, sees the right page,
 * and hears the narrative from the AI proxy.
 */

import Link from 'next/link';

interface Scenario {
  key: string;
  title: string;
  subtitle: string;
  body: string;
  href: string;
}

const SCENARIOS: Scenario[] = [
  {
    key: 'A',
    title: 'Hidden shortage',
    subtitle: 'A shared-cash value the operator never updates manually',
    body:
      'Cash drawer says 500 ৳ but real transactions show a net -1,200 ৳ outflow in the last hour. The AI\'s projection should flag this within seconds and suggest a top-up.',
    href: '/simulate/agent?selectedId=2',
  },
  {
    key: 'B',
    title: 'Liquidity + anomaly',
    subtitle: 'A high-severity alert fires while the agent is already under pressure',
    body:
      'The dashboard surfaces the alert above the projection card so the operator can decide whether to escalate, top up, or both. The narrative explains both signals together.',
    href: '/admin/alerts?agent_id=2',
  },
  {
    key: 'C',
    title: 'Data inconsistency',
    subtitle: 'Reported balance disagrees with the AI\'s expected total',
    body:
      'A top banner appears on the dashboard and the data-quality page lists the conflict. AI confidence drops; recommended actions switch to "requires review".',
    href: '/admin/data-quality',
  },
  {
    key: 'D',
    title: 'Coordinated response',
    subtitle: 'A critical alert escalates to the right owner with full audit history',
    body:
      'Owner role is derived from the detector type (area_manager for velocity, central_ops for cross-agent graph patterns). Every acknowledgement and escalation writes an audit row.',
    href: '/admin/alerts?status=open',
  },
];

export default function ScenariosPage() {
  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Demo walkthrough</h1>
      <p className="text-sm text-zinc-500 mb-6">Pick one of the §11 scenarios to step through the system end-to-end.</p>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {SCENARIOS.map(s => (
          <Link
            key={s.key}
            href={s.href}
            className="bg-white border rounded-xl p-5 shadow-sm hover:shadow-md hover:border-blue-300 transition-all flex flex-col gap-2"
          >
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-bold text-blue-600">{s.key}.</span>
              <span className="text-xs text-zinc-400">Click to play →</span>
            </div>
            <h2 className="font-semibold text-zinc-900">{s.title}</h2>
            <p className="text-sm text-zinc-600 italic">{s.subtitle}</p>
            <p className="text-sm text-zinc-700 mt-1">{s.body}</p>
          </Link>
        ))}
      </div>

      <div className="bg-white border rounded-xl p-5 shadow-sm mt-6 text-sm text-zinc-700">
        <h3 className="font-semibold mb-2">Why these four?</h3>
        <p>
          These map directly to the SUST problem statement's §11 mandatory scenarios.
          Every "click to play" lands on a real page with real data: nothing in this
          tour is staged or mocked. If the data doesn't match the scenario body,
          that's a hint that the upstream detector needs tuning — see the
          <Link href="/admin/calibration" className="text-blue-600 hover:underline mx-1">calibration</Link>
          page for per-detector multipliers.
        </p>
      </div>
    </div>
  );
}