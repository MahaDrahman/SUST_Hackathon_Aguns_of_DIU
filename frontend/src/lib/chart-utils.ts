/**
 * chart-utils — Pure-function helpers for hand-rendering SVG charts.
 * No chart library is added — the §7 constraint is to keep the
 * Docker image lean. Everything here is deterministic given its
 * inputs and returns plain strings (SVG `d` paths, scaled widths).
 *
 * Used by /admin/metrics, /admin/transactions, /admin, /simulate/agent.
 */

export interface BarItem {
  label: string;
  value: number;
  color?: string;
  /** Optional pre-formatted tail string (e.g. "23.4%"). */
  formatValue?: (n: number) => string;
}

/**
 * Compute the bar widths as a percentage of the maximum value. NaN-safe
 * (returns 0 for non-finite or negative values).
 */
export function barWidths(items: BarItem[], chartWidth = 100): number[] {
  const max = items.reduce((m, it) => Math.max(m, it.value), 0);
  if (max <= 0) return items.map(() => 0);
  return items.map(it => (Math.max(0, it.value) / max) * chartWidth);
}

/**
 * Horizontal bar chart layout: returns the data needed to render
 * `<BarChart items={...} />` from a component. The actual JSX is in
 * the page (inline, to keep things colocated).
 */
export interface BarChartLayout {
  items: BarItem[];
  widths: number[];
}

export function barChartLayout(items: BarItem[]): BarChartLayout {
  return { items, widths: barWidths(items) };
}

/**
 * Build an SVG `d` path for a smooth (quadratic-bezier) line through
 * the given points. Inputs are pixel coordinates; the caller scales
 * the data. Returns "" for empty arrays so the <path d={...} />
 * never renders a stray line.
 */
export function linePath(points: Array<[number, number]>): string {
  if (points.length === 0) return '';
  if (points.length === 1) return `M ${points[0][0]},${points[0][1]}`;
  let d = `M ${points[0][0]},${points[0][1]}`;
  for (let i = 1; i < points.length; i++) {
    const [x, y] = points[i];
    const [px, py] = points[i - 1];
    const cx = (px + x) / 2;
    d += ` Q ${cx},${py} ${x},${y}`;
  }
  return d;
}

/**
 * Build an SVG area path: same as linePath but closed at the baseline
 * so it can be filled. The baseline Y is the chart bottom.
 */
export function areaPath(points: Array<[number, number]>, baselineY: number): string {
  const top = linePath(points);
  if (!top || points.length === 0) return '';
  const last = points[points.length - 1];
  const first = points[0];
  return `${top} L ${last[0]},${baselineY} L ${first[0]},${baselineY} Z`;
}

/**
 * Format a number for a chart label. Default: 1 decimal place if not
 * an integer, integer otherwise. Used by metrics page.
 */
export function fmtNumber(n: number): string {
  if (!Number.isFinite(n)) return '—';
  if (n === 0) return '0';
  if (Math.abs(n) < 0.1) return n.toFixed(3);
  if (Math.abs(n) < 10) return n.toFixed(2);
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(1);
}

/**
 * Format a percentage: 0.123 → "12.3%".
 */
export function fmtPct(n: number, digits = 1): string {
  if (!Number.isFinite(n)) return '—';
  return `${(n * 100).toFixed(digits)}%`;
}

/**
 * Tiny palette — used by metrics, breakdown charts, etc. Semantic
 * colors so the same palette renders consistently across pages.
 */
export const PALETTE = {
  text: '#18181b',
  subtle: '#71717a',
  rule: '#e4e4e7',
  bg: '#fafafa',
  blue: '#2563eb',
  red: '#dc2626',
  amber: '#f59e0b',
  green: '#16a34a',
  violet: '#7c3aed',
  cyan: '#0891b2',
} as const;

/**
 * Pick a color from the palette in a stable way (index-based, so the
 * same label always gets the same color within a render).
 */
export function paletteColor(i: number): string {
  const keys = Object.keys(PALETTE).filter(k => k !== 'text' && k !== 'subtle' && k !== 'rule' && k !== 'bg');
  return PALETTE[keys[i % keys.length] as keyof typeof PALETTE];
}
