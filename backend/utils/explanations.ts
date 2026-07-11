/**
 * Hardcoded bilingual explanation templates for liquidity & anomaly alerts.
 * No translation library / model — just string formatting, per the
 * "Without AI" plan in the hackathon doc.
 *
 * Each alert row stores `evidence_json` (raw evidence) and these templates
 * are applied at render time so we keep audit data structured while still
 * showing friendly localised copy to non-technical users.
 */

export type Locale = 'en' | 'bn' | 'banglish';

export interface LiquidityEvidence {
	shared_cash?: number;
	provider?: string;
	e_money_balance?: number;
	exhaustion_minutes?: number | null;
	confidence?: number;
	reason?: string;
}

export interface AnomalyEvidence {
	rule: string;
	label: string;
	metric: number;
	sample: {
		transaction_ids?: number[];
		amounts?: number[];
		account_ids?: string[];
		window_minutes?: number;
	};
}

const formatMinutes = (mins: number | null | undefined): string => {
	if (mins === null || mins === undefined) return '—';
	if (mins < 1) return 'less than a minute';
	const rounded = Math.round(mins);
	return `${rounded} minute${rounded === 1 ? '' : 's'}`;
};

const formatMinutesBn = (mins: number | null | undefined): string => {
	if (mins === null || mins === undefined) return '—';
	const rounded = Math.round(mins);
	return `${rounded} মিনিট`;
};

const formatConfidence = (conf: number | undefined): string => {
	if (conf === undefined) return '';
	const pct = Math.round(conf * 100);
	return ` (confidence ${pct}%)`;
};

const formatConfidenceBn = (conf: number | undefined): string => {
	if (conf === undefined) return '';
	const pct = Math.round(conf * 100);
	return ` (আত্মবিশ্বাস ${pct}%)`;
};

const formatCurrency = (n: number | undefined): string => {
	if (n === undefined) return '—';
	return `৳${Math.round(n).toLocaleString()}`;
};

// --- Liquidity (shared cash) ---

export const explainLiquiditySharedCash = (
	ev: LiquidityEvidence,
	locale: Locale
): string => {
	const mins = formatMinutes(ev.exhaustion_minutes ?? null);
	const conf = locale === 'bn'
		? formatConfidenceBn(ev.confidence)
		: formatConfidence(ev.confidence);
	const cash = formatCurrency(ev.shared_cash);

	if (locale === 'bn') {
		if ((ev.shared_cash ?? 1) <= 0) {
			return `নগদ টাকার ড্রয়ার খালি।${conf ? conf : ''} এখনই নগদ টাকা যোগান দরকার।`;
		}
		if ((ev.exhaustion_minutes ?? Infinity) < 30) {
			return `বর্তমান লেনদেনের ধারা অনুযায়ী ${formatMinutesBn(ev.exhaustion_minutes)} এর মধ্যে আপনার নগদ টাকা শেষ হয়ে যেতে পারে।${conf ? conf : ''} নিরাপদভাবে সেবা চালু রাখতে কমপক্ষে ২০,০০০ টাকা অতিরিক্ত নগদ ব্যবস্থা করার পরামর্শ দেওয়া হচ্ছে।`;
		}
		if ((ev.exhaustion_minutes ?? Infinity) < 60) {
			return `নগদ টাকার বর্তমান পরিমাণ ${cash} এবং লেনদেনের গতিতে ${mins} এর মধ্যে শেষ হতে পারে।${conf ? conf : ''} শিঘ্রই নগদ টাকা পুনরায় সরবরাহের পরিকল্পনা করুন।`;
		}
		return `নগদ টাকার বর্তমান পরিমাণ ${cash}। পূর্বাভাস অনুযায়ী ${mins} পর্যাপ্ত থাকবে।${conf ? conf : ''}`;
	}

	if (locale === 'banglish') {
		if ((ev.shared_cash ?? 1) <= 0) {
			return `Cash drawer khali.${conf ? conf : ''} Ekhoni cash replenishment dorkar.`;
		}
		if ((ev.exhaustion_minutes ?? Infinity) < 30) {
			return `Current rate e ${mins} er moddhe apnar cash shes hoye jete pare.${conf ? conf : ''} Service chalu rakhte至少 ৳20,000 extra cash arrange korar poramorsha deoa hocche.`;
		}
		return `Cash: ${cash}. Projection onujayi ${mins} porjonto cholbe.${conf ? conf : ''}`;
	}

	// English default
	if ((ev.shared_cash ?? 1) <= 0) {
		return `Cash drawer is empty.${conf ? conf : ''} Immediate physical cash replenishment required.`;
	}
	if ((ev.exhaustion_minutes ?? Infinity) < 30) {
		return `At current outflow rate, shared cash may run out within ${mins}.${conf ? conf : ''} Recommended: arrange at least ৳20,000 in additional physical cash before continuing to serve customers.`;
	}
	return `Shared cash is ${cash}; projected to last ${mins}.${conf ? conf : ''}`;
};

// --- Liquidity (per provider) ---

export const explainLiquidityProvider = (
	ev: LiquidityEvidence,
	locale: Locale
): string => {
	const mins = formatMinutes(ev.exhaustion_minutes ?? null);
	const conf = locale === 'bn' ? formatConfidenceBn(ev.confidence) : formatConfidence(ev.confidence);
	const provider = ev.provider || 'this provider';
	const balance = formatCurrency(ev.e_money_balance);

	if (locale === 'bn') {
		if ((ev.e_money_balance ?? 1) <= 0) {
			return `${provider} এর ই-মানি ব্যালেন্স শেষ।${conf ? conf : ''} এখনই রিফিল প্রয়োজন।`;
		}
		if ((ev.exhaustion_minutes ?? Infinity) < 30) {
			return `${provider} এর ই-মানি ব্যালেন্স (${balance}) ${formatMinutesBn(ev.exhaustion_minutes)} এর মধ্যে শেষ হতে পারে।${conf ? conf : ''} রিফিলের জন্য নিরাপদ চ্যানেলে যোগাযোগ করুন।`;
		}
		return `${provider} এর বর্তমান ব্যালেন্স ${balance}, পূর্বাভাস: ${mins}।${conf ? conf : ''}`;
	}

	if (locale === 'banglish') {
		if ((ev.e_money_balance ?? 1) <= 0) {
			return `${provider} er e-money balance shesh.${conf ? conf : ''} Ekhoni refill lagbe.`;
		}
		return `${provider} balance ${balance}, projection: ${mins}.${conf ? conf : ''}`;
	}

	if ((ev.e_money_balance ?? 1) <= 0) {
		return `${provider} e-money balance is empty.${conf ? conf : ''} Immediate refill required through the provider's approved channel.`;
	}
	if ((ev.exhaustion_minutes ?? Infinity) < 30) {
		return `${provider} e-money balance (${balance}) may exhaust in ${mins}.${conf ? conf : ''} Contact ${provider} operations via the approved channel to arrange a refill.`;
	}
	return `${provider} current balance: ${balance}; projected to last ${mins}.${conf ? conf : ''}`;
};

// --- Anomaly (template) ---

export const explainAnomaly = (
	ev: AnomalyEvidence,
	locale: Locale
): string => {
	const win = ev.sample.window_minutes ?? 30;
	const accounts = ev.sample.account_ids?.join(', ') || '';
	const amounts = ev.sample.amounts ? [...new Set(ev.sample.amounts)].slice(0, 5).map(a => `৳${a}`).join(', ') : '';

	if (locale === 'bn') {
		switch (ev.rule) {
			case 'velocity':
				return `গত ${win} মিনিটে স্বাভাবিকের তুলনায় অনেক বেশি ক্যাশ-আউট হয়েছে (${ev.metric}x)। এটি ঈদ-পূর্ব স্বাভাবিক চাহিদাও হতে পারে, তবে বড় অঙ্কের নগদ পুনরায় সরবরাহের আগে লেনদেনগুলো পর্যালোচনা করা প্রয়োজন।`;
			case 'z_score':
				return `একটি ক্যাশ-আউট (${amounts}) সাম্প্রতিক গড় থেকে ${ev.metric} স্ট্যান্ডার্ড ডেভিয়েশন বেশি। এটি ব্যতিক্রমী; পর্যালোচনা প্রয়োজন।`;
			case 'repeated_amount':
				return `${win} মিনিটে একই পরিমাণ (${amounts}) বারবার ক্যাশ-আউট হয়েছে (${ev.metric} বার)। এটি স্বাভাবিক প্যাটার্ন হতে পারে, তবে পর্যালোচনা প্রয়োজন।`;
			case 'near_identical_amount':
				return `${win} মিনিটে প্রায় একই পরিমাণের (${amounts}) ${ev.metric} টি ক্যাশ-আউট হয়েছে। পর্যালোচনা প্রয়োজন।`;
			case 'few_accounts':
				return `সাম্প্রতিক ক্যাশ-আউটগুলোর বেশিরভাগ (${Math.round(ev.metric * 100)}%) অল্প কয়েকটি অ্যাকাউন্ট (${accounts}) থেকে এসেছে। এটি স্বাভাবিক চাহিদাও হতে পারে, তবে পর্যালোচনা প্রয়োজন।`;
			case 'high_value_burst':
				return `${win} মিনিটে ${ev.metric} টি বড় অঙ্কের (≥ ৳২০,০০০) ক্যাশ-আউট হয়েছে। ঝুঁকি পর্যালোচনা প্রয়োজন।`;
			default:
				return `অস্বাভাবিক লেনদেনের ধরন শনাক্ত হয়েছে: ${ev.label}। পর্যালোচনা প্রয়োজন।`;
		}
	}

	if (locale === 'banglish') {
		switch (ev.rule) {
			case 'velocity':
				return `Last ${win} min e cash-out ${ev.metric}x beshi hoyeche. Eid demand o hote pare, kintu review dorkar.`;
			case 'z_score':
				return `Ekti cash-out (${amounts}) recent mean theke ${ev.metric} std-dev beshi. Eta exceptional; review dorkar.`;
			case 'repeated_amount':
				return `${win} min e same amount (${amounts}) ${ev.metric} bar cash-out hoyeche. Review dorkar.`;
			case 'near_identical_amount':
				return `${win} min e ${ev.metric} ta cash-out nearly same amount er (${amounts}). Review dorkar.`;
			case 'few_accounts':
				return `Recent cash-out er ${Math.round(ev.metric * 100)}% ashchilo ${accounts} theke. Review dorkar.`;
			case 'high_value_burst':
				return `${win} min e ${ev.metric} ti bodo amount er cash-out. Risk review dorkar.`;
			default:
				return `Unusual pattern: ${ev.label}. Review dorkar.`;
		}
	}

	// English default
	switch (ev.rule) {
		case 'velocity':
			return `Cash-out volume in the last ${win} minutes is ${ev.metric}x the prior window. This may be normal Eid demand, but review is recommended before large cash replenishment.`;
		case 'z_score':
			return `A cash-out of ${amounts} is ${ev.metric} standard deviations above the recent mean. This is exceptional; review is required.`;
		case 'repeated_amount':
			return `${ev.metric} identical cash-outs of ${amounts} in the last ${win} minutes. Requires review.`;
		case 'near_identical_amount':
			return `${ev.metric} near-identical cash-outs clustered around ${amounts} in the last ${win} minutes. Requires review.`;
		case 'few_accounts':
			return `${Math.round(ev.metric * 100)}% of recent cash-outs came from a small set of accounts (${accounts}). Requires review.`;
		case 'high_value_burst':
			return `${ev.metric} high-value (≥ ৳20,000) cash-outs in the last ${win} minutes. Requires review.`;
		default:
			return `Unusual activity detected: ${ev.label}. Requires review.`;
	}
};

// --- Data issue ---

export const explainDataStale = (locale: Locale, minutesSinceLastTx: number | null): string => {
	const mins = minutesSinceLastTx === null ? 'unknown' : `${Math.round(minutesSinceLastTx)} minute${minutesSinceLastTx === 1 ? '' : 's'}`;
	if (locale === 'bn') return `লেনদেনের ডেটা পুরনো বা অনুপস্থিত (শেষ লেনদেন ${mins} আগে)। পূর্বাভাস নির্ভরযোগ্য নাও হতে পারে।`;
	if (locale === 'banglish') return `Transaction data purano ba missing (last tx ${mins} ago). Projection bishwasjoggo nao hote pare.`;
	return `Transaction data is stale or missing (last tx ${mins} ago). Projection may be unreliable.`;
};