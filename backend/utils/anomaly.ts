/**
 * Rule-based anomaly detection (no ML).
 *
 * Each detector takes recent transaction data for one (agent, provider)
 * and returns either `null` (no anomaly) or an evidence object describing
 * the trigger. Pure functions so they're easy to unit-test and to call
 * from either auto-scan or on-demand routes.
 *
 * Detectors implemented (per the "Without AI" fallback column):
 *   - z-score: single-amount cash-out > 3 std-devs from rolling mean
 *   - velocity: cash-out volume in last 30 min > 3x prior window
 *   - identical amounts: ≥ 5 cash-outs in 30 min share identical amount
 *   - near-identical amounts: many txns within ±1% of a common value
 *   - few-accounts cluster: top 3 accounts drive ≥70% of recent cash-outs
 *
 * NOTE: this is the rule-based fallback. Detectors are intentionally
 * transparent so an analyst can read the exact rule that fired.
 */

export interface AnomalyEvidence {
	/** Rule key e.g. "velocity", "repeated_amount" */
	rule: string;
	/** Short human-readable label of what was flagged */
	label: string;
	/** Z-score / multiplier / count used to trigger the rule */
	metric: number;
	/** Sample evidence used in templated explanation */
	sample: {
		transaction_ids?: number[];
		amounts?: number[];
		account_ids?: string[];
		window_minutes?: number;
	};
}

export interface TransactionSample {
	id: number;
	amount: number;
	type: 'cash_in' | 'cash_out';
	account_id: string | null;
	created_at: string;
}

const WINDOW_MINUTES = 30;

const WINDOW_MS = WINDOW_MINUTES * 60 * 1000;

const nowMs = (s: TransactionSample) => new Date(s.created_at + 'Z').getTime();

/**
 * Z-score detector: a single cash-out whose amount is more than 3 standard
 * deviations from the rolling-window mean of recent cash-outs is flagged.
 */
export const detectZScore = (samples: TransactionSample[]): AnomalyEvidence | null => {
	const now = Date.now();
	const cutoff = now - WINDOW_MS;
	const recent = samples.filter(t => t.type === 'cash_out' && nowMs(t) >= cutoff);
	if (recent.length < 5) return null;

	const amounts = recent.map(t => t.amount);
	const mean = amounts.reduce((s, n) => s + n, 0) / amounts.length;
	const variance = amounts.reduce((s, n) => s + (n - mean) ** 2, 0) / amounts.length;
	const std = Math.sqrt(variance);
	if (std === 0) return null; // all identical → would be flagged by repeated_amount

	const maxTx = recent.reduce((a, b) => (b.amount > a.amount ? b : a));
	const z = (maxTx.amount - mean) / std;
	if (z < 3) return null;

	return {
		rule: 'z_score',
		label: `Cash-out ৳${maxTx.amount} is ${z.toFixed(2)} std-dev above the 30-min mean (৳${Math.round(mean).toLocaleString()})`,
		metric: Math.round(z * 100) / 100,
		sample: {
			transaction_ids: [maxTx.id],
			amounts: [maxTx.amount],
			window_minutes: WINDOW_MINUTES,
		},
	};
};

/**
 * Velocity check: cash-out volume in the last WINDOW_MINUTES exceeds 3x the
 * rolling average of the previous window. Pure math — no model.
 */
export const detectVelocitySpike = (
	samples: TransactionSample[]
): AnomalyEvidence | null => {
	const now = Date.now();
	const priorCutoff = now - 2 * WINDOW_MS;

	let recentOut = 0;
	let priorOut = 0;
	let recentCount = 0;

	for (const t of samples) {
		if (t.type !== 'cash_out') continue;
		const tMs = nowMs(t);
		if (tMs >= priorCutoff) {
			recentOut += t.amount;
			recentCount += 1;
		}
	}

	if (recentCount < 5) return null;          // too few to compare

	const recentWindowStart = now - WINDOW_MS;
	const priorWindowStart = now - 2 * WINDOW_MS;
	let recentVol = 0;
	let priorVol = 0;
	for (const t of samples) {
		if (t.type !== 'cash_out') continue;
		const tMs = nowMs(t);
		if (tMs >= recentWindowStart) recentVol += t.amount;
		else if (tMs >= priorWindowStart) priorVol += t.amount;
	}

	if (priorVol <= 0) return null;            // no baseline

	const ratio = recentVol / priorVol;
	if (ratio < 3) return null;

	return {
		rule: 'velocity',
		label: `Cash-out in last ${WINDOW_MINUTES} min is ${ratio.toFixed(2)}x the prior window`,
		metric: Math.round(ratio * 100) / 100,
		sample: {
			window_minutes: WINDOW_MINUTES,
		},
	};
};

/**
 * Repeated-amount check: ≥ 5 cash-outs within WINDOW_MINUTES share an identical
 * amount. Easy to detect without ML — group by amount, count, threshold.
 */
export const detectRepeatedAmounts = (
	samples: TransactionSample[]
): AnomalyEvidence | null => {
	const now = Date.now();
	const cutoff = now - WINDOW_MS;

	const byAmount = new Map<number, TransactionSample[]>();
	for (const t of samples) {
		if (t.type !== 'cash_out') continue;
		const tMs = nowMs(t);
		if (tMs < cutoff) continue;
		const arr = byAmount.get(t.amount) || [];
		arr.push(t);
		byAmount.set(t.amount, arr);
	}

	for (const [amount, txs] of byAmount) {
		if (txs.length >= 5) {
			return {
				rule: 'repeated_amount',
				label: `${txs.length} identical cash-outs of ৳${amount} in ${WINDOW_MINUTES} min`,
				metric: txs.length,
				sample: {
					transaction_ids: txs.slice(0, 10).map(t => t.id),
					amounts: [amount],
					window_minutes: WINDOW_MINUTES,
				},
			};
		}
	}

	return null;
};

/**
 * Near-identical amount check: many transactions within ±1% of a common value.
 * Catches structured withdrawals that vary by tiny rounding-style amounts.
 */
export const detectNearIdenticalAmounts = (
	samples: TransactionSample[]
): AnomalyEvidence | null => {
	const now = Date.now();
	const cutoff = now - WINDOW_MS;

	const recent = samples.filter(t => t.type === 'cash_out' && nowMs(t) >= cutoff);
	if (recent.length < 5) return null;

	// Bucket amounts by 1% band (nearest 100 BDT bucket)
	const buckets = new Map<number, TransactionSample[]>();
	for (const t of recent) {
		const bucket = Math.round(t.amount / 100);
		const arr = buckets.get(bucket) || [];
		arr.push(t);
		buckets.set(bucket, arr);
	}
	for (const [bucket, txs] of buckets) {
		if (txs.length >= 5) {
			const amounts = txs.map(t => t.amount);
			const min = Math.min(...amounts);
			const max = Math.max(...amounts);
			return {
				rule: 'near_identical_amount',
				label: `${txs.length} cash-outs clustered around ৳${bucket * 100} (range ৳${min}–৳${max})`,
				metric: txs.length,
				sample: {
					transaction_ids: txs.slice(0, 10).map(t => t.id),
					amounts,
					window_minutes: WINDOW_MINUTES,
				},
			};
		}
	}
	return null;
};

/**
 * Few-accounts cluster: most of the recent cash-outs come from a small set
 * of accounts. Captures potential coordinated / repeat withdrawal behaviour.
 */
export const detectFewAccountsCluster = (
	samples: TransactionSample[]
): AnomalyEvidence | null => {
	const now = Date.now();
	const cutoff = now - WINDOW_MS;

	const recent = samples.filter(t => t.type === 'cash_out' && nowMs(t) >= cutoff);
	if (recent.length < 5) return null;

	const accounts = new Map<string, number>();
	for (const t of recent) {
		const k = t.account_id || 'unknown';
		accounts.set(k, (accounts.get(k) || 0) + 1);
	}
	const sorted = [...accounts.entries()].sort((a, b) => b[1] - a[1]);
	const top3 = sorted.slice(0, 3);
	const top3Sum = top3.reduce((s, [, c]) => s + c, 0);
	if (top3.length < 2) return null;
	const ratio = top3Sum / recent.length;
	if (ratio < 0.7) return null;       // 70%+ concentration in ≤3 accounts

	return {
		rule: 'few_accounts',
		label: `${top3.length} accounts drove ${Math.round(ratio * 100)}% of recent cash-outs`,
		metric: Math.round(ratio * 100) / 100,
		sample: {
			account_ids: top3.map(([id]) => id),
			amounts: recent.map(t => t.amount),
			window_minutes: WINDOW_MINUTES,
		},
	};
};

/**
 * Run all detectors and return every triggered anomaly. Anomaly alerts are
 * intentionally additive: a single window can trigger multiple rules.
 */
export const detectAll = (
	samples: TransactionSample[]
): AnomalyEvidence[] => {
	const results: AnomalyEvidence[] = [];
	for (const fn of [
		detectZScore,
		detectVelocitySpike,
		detectRepeatedAmounts,
		detectNearIdenticalAmounts,
		detectFewAccountsCluster,
	]) {
		const r = fn(samples);
		if (r) results.push(r);
	}
	return results;
};