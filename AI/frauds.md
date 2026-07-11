# Implementation Guide: Anomaly Detection for bKash/SUST Liquidity Monitoring

This covers all 10 patterns: detection method, thresholds, synthetic data generation, and the false-positive/human-review documentation you need for the rubric. Structure is the same for each — **Signal → Detection Logic → Synthetic Data Generation → Tuning Notes → Documentation Line**.

---

## Shared foundation (build this once, before any pattern)

**Data schema** (keep it this minimal — every pattern below reuses it):

```
transaction: {id, timestamp, sender_id, receiver_id/agent_id, provider, amount, type (cash-in/cash-out/P2P), status (success/failed), location (lat/lon or zone_id)}
agent: {agent_id, provider, declared_balance, location, historical_avg_ratio}
```

**Baseline engine** — almost every rule below needs a "rolling baseline" for comparison. Build one shared utility:
- Rolling window aggregator: count/sum/avg of transactions grouped by (provider, agent, account) over sliding windows (5 min, 15 min, 1 hr, 24 hr).
- Store as simple in-memory dict/DataFrame groupby — no need for a real time-series DB at hackathon scale.
- This one component powers patterns 1, 2, 6, 7, 9, 10. Build it first; it's your highest-leverage piece of code.

**Detection method choice, overall**: Go rule-based for all Tier 1 (1–7). Judges can verify rule-based logic instantly in a live demo ("why was this flagged?" → you show the threshold), which matters more than ML sophistication for a 20% "data/analytical quality" score. Reserve ML (isolation forest / simple z-score) for exactly one pattern (recommend #1 or #9) as a "we also explored ML" talking point — this hits both rule-based rigor and ML awareness without over-scoping.

---

## Tier 1

### 1. Transaction velocity spike
**Detection**: For each (provider, agent), compute cash-out count and volume in trailing 10–15 min window. Compare against rolling baseline (mean + k×stddev over trailing 24 hr, same time-of-day if you have time for that refinement). Flag if current window > baseline_mean + 3×stddev, or a simpler ratio rule: current_15min_count > 4× the same agent's average 15-min count.
**Why both a stat rule and a ratio rule**: stddev-based catches gradual anomalies; ratio-based is more explainable to judges and works even with sparse baseline data (common in synthetic demos).
**Synthetic data generation**:
- Generate baseline "normal" traffic: Poisson-distributed transaction arrivals per agent (rate λ = agent's typical txn/hour), amounts drawn from a lognormal distribution (mimics real cash-out amount skew).
- Inject spike: for 2–3 chosen agents, in a 15-min window, multiply arrival rate by 5–10×.
- Label these injected windows as ground truth positives so you can report precision/recall live.
**Tuning for demo dataset size**: If your simulated dataset is small (e.g., a few thousand transactions), a 24-hr rolling baseline won't have enough samples — use a shorter baseline window (e.g., trailing 2 hours) or a fixed reference "normal rate per agent" you define in the generator itself, so detection isn't dependent on having accumulated enough history.
**False positive note for docs**: Legitimate spikes happen (e.g., salary day, local market day near an agent). Document this explicitly as a known FP source — it shows judges you understand real-world messiness.

### 2. Repeated/near-identical transaction amounts
**Detection**: Group transactions by (provider, small time window e.g. 1 hr) and bucket amounts into bins (e.g., round to nearest 500 or 1000 BDT). Flag any bucket where count ≥ threshold (e.g., ≥5 transactions within ±2% of the same amount) from a small set of distinct accounts (≤ some max, e.g., 10 accounts) — the "small set of accounts" clause is what separates this from ordinary clustering (lots of people naturally send round numbers like 500 or 1000).
**Synthetic data generation**:
- Normal traffic: amounts from lognormal/realistic distribution (not round numbers only).
- Injected pattern: pick 3–5 accounts, generate 6–10 transactions each at a near-identical amount (e.g., 4,950–5,050 BDT) within a short window.
**Tuning**: The ±2% tolerance band and the "small set of accounts" cap are your two knobs — demo with both a clean positive case and a borderline case (e.g., 4 accounts, amounts naturally at round numbers) to show you've thought about the FP boundary.
**FP note**: Round-number bias is extremely common in real cash transactions (people withdraw 500, 1000, 2000 BDT) — this is your single highest-FP-risk detector, say so explicitly in your writeup.

### 3. Transaction splitting / structuring
**Detection**: For each account (or small cluster of related accounts — see #4's clustering logic), sum transaction amounts in a short window (e.g., 1 hr). Flag if: (a) individual transactions are each below a "reporting threshold" you define (e.g., below 25,000 BDT, a plausible mobile-money reporting/limit threshold), AND (b) the sum across ≥3 transactions in that window exceeds a much larger threshold (e.g., >100,000 BDT).
**Synthetic data generation**:
- Pick a target total (e.g., 150,000 BDT), split into 5–8 sub-threshold chunks with some randomness in split sizes, spread across a tight window (10–40 min), optionally across 2–3 related accounts (see #4 relatedness).
- Normal traffic should include some accounts that legitimately make several small transactions (e.g., a shopkeeper) so your detector has to discriminate on total+threshold pattern, not just transaction count.
**Tuning**: The sub-threshold cutoff is the critical parameter — tie it explicitly to a stated (even if simulated/hypothetical) regulatory reporting limit in your docs; this makes the rule look grounded rather than arbitrary.
**FP note**: Small businesses/agents with genuinely high daily small-transaction volume are the main FP source — flag for review, don't auto-block.

### 4. Circular/repeated activity among a small account cluster
**Detection**: Build a simple transaction graph (nodes = accounts/agents, edges = transactions, weighted by count/volume in window). Flag clusters where: a small set of nodes (e.g., 3–6) shows edges going both directions (A→B and B→A) or repeatedly hitting the same agent, over a short time window, with total volume above a floor (to avoid flagging one-off reciprocal payments between friends).
**Simple implementation without graph libraries**: You don't need networkx-level sophistication — a dict of `{(sender, receiver): count}` plus a check for `(A,B) in dict and (B,A) in dict` within the window covers the bidirectional case. For "repeatedly hitting the same agent," just group by (agent, sender) and threshold on count.
**Synthetic data generation**:
- Pick 3–4 accounts, generate a back-and-forth sequence (A→B, B→C, C→A, repeat 2–3 cycles) within a short window, with moderate amounts.
- Ensure normal data has some organic bidirectional pairs (e.g., two shop owners who trade with each other occasionally) at low frequency, so the detector must discriminate on frequency/tightness of window, not existence of reciprocity.
**Tuning**: Window tightness (how "short" is short) is your main knob — wider windows catch more but with more FPs; state your chosen window and justify it in docs (e.g., "30 min chosen to reflect automated/scripted behavior vs. organic reciprocal commerce which typically spans hours/days").
**FP note**: This is your second-highest FP-risk detector — organic trading relationships (small shop networks) look identical at low frequency. Explicitly scope this as "flag for review, never auto-action."

### 5. Balance inconsistency / data-quality flag
**Detection**: For each agent, maintain a computed running balance = sum(cash-ins) − sum(cash-outs) from the transaction log. Compare against the provider-reported declared_balance. Flag if |reported − computed| > tolerance (e.g., >2% or a fixed BDT floor to avoid flagging rounding noise). This is also your **mandatory fallback for Scenario C** (missing/late/conflicting data) — if a provider's balance feed is missing/delayed for an agent, flag it as "data quality: stale/missing" rather than silently treating it as zero or ignoring it.
**Synthetic data generation**:
- Generate transaction log normally, compute true running balance.
- For "reported balance" feed, inject three cases: (a) matches (normal), (b) small random noise ±1% (normal, should NOT flag), (c) deliberate large mismatch (5–15% off) for a few agents (should flag), (d) missing/null reported balance for a couple of timestamps (tests the fallback path specifically).
**Tuning**: This is a two-threshold system — one for "genuine mismatch" and one for "missing/late data," and your fallback behavior when data is missing is graded directly (Scenario C requirement), so make sure your demo explicitly walks through the missing-data case, not just the mismatch case.
**FP note**: Timing lag between transaction settlement and balance feed update is the natural FP source — document a reasonable settlement-delay grace period (e.g., ignore mismatches within the last 2 minutes of feed lag).

### 6. Location or time anomaly
**Detection**: Two sub-checks:
- **Time-of-day**: build a per-agent (or per-account) histogram of normal active hours; flag transactions occurring outside that agent's typical active window (e.g., 2–5 AM if the agent's normal activity is 8 AM–10 PM).
- **Geographic implausibility**: for the same account, if two transactions occur at locations implying a travel speed that's physically impossible (distance/time_delta > plausible max speed, e.g., >120 km/h), flag as implausible succession.
**Synthetic data generation**:
- Assign each agent/account a "home zone" and normal active-hours window in the generator.
- Normal traffic: transactions sampled within that window/zone with small jitter.
- Inject: (a) a few transactions for an agent at 3 AM (odd-hour case), (b) one account with two transactions 10 minutes apart but assigned to zones 200km apart (impossible-travel case).
**Tuning**: For odd-hour detection, per-agent personalized baselines beat a single global "business hours" rule — an agent who normally operates late-night will otherwise generate constant FPs; make sure your generator gives some agents naturally different active-hour profiles so your detector has to actually learn per-agent, not apply one global rule.
**FP note**: Genuine night-shift agents /24-hr kiosks are the FP source for time anomaly; GPS/location noise or shared/family accounts are the FP source for geo anomaly — state both.

### 7. Abnormal failure/retry rate
**Detection**: Per (provider, agent) or per-account, compute failed-transaction rate in a trailing window (failures / total attempts). Flag if rate exceeds baseline by a fixed multiple (e.g., >3× the provider's normal failure rate) or an absolute ceiling (e.g., >30% failure rate over ≥5 attempts, to avoid flagging low-volume noise like 1 failure out of 2 attempts).
**Synthetic data generation**:
- Normal traffic: fixed background failure rate (e.g., 2–5%, reflecting realistic network/system failure noise) applied randomly across all transactions.
- Inject: for 1–2 accounts/agents, a burst of repeated failed attempts (e.g., 8 failures out of 10 attempts) within a short window — mimics probing or a system under stress.
**Tuning**: The "≥5 attempts" minimum-sample floor is important — without it you'll flag every account with 1 failed transaction out of 1 attempt (100% failure rate, meaningless at n=1). State this floor explicitly.
**FP note**: Genuine network/system outages spike failure rates for everyone simultaneously (not attack-specific) — a good discriminator to mention is "flag only if this agent's failure rate diverges from the provider-wide failure rate at the same time," so you don't flag every agent during a real outage.

---

## Tier 2 (optional, if time remains)

### 8. Fan-in pattern (many senders → one account/agent)
**Detection**: Compute in-degree per (receiver, window) = count of distinct senders. Flag if in-degree exceeds baseline by a large margin (e.g., >10 distinct senders to one agent within 1 hr, vs. that agent's typical 2–3).
**Synthetic data generation**: Pick one agent, generate transactions from 12–15 distinct synthetic sender IDs within a tight window, small-to-moderate amounts each.
**Tuning**: Pair with total volume — pure fan-in with tiny amounts (e.g., 15 people each depositing 200 BDT) is probably benign (a market day), fan-in with moderate-to-large amounts is more suspicious; use both dimensions in the flag reason string for your demo.
**FP note**: Agents in busy/central locations naturally have high fan-in — this needs a per-agent personalized baseline, not a global threshold, same lesson as #6.

### 9. Agent cash-out/cash-in ratio drift
**Detection**: Compute each agent's cash-out:cash-in ratio over a trailing window (e.g., daily), compare to that agent's own historical average ratio (not a global average). Flag sustained drift (e.g., ratio shifts by >2× from historical average, sustained over ≥2 consecutive windows, not a single blip).
**This is your ML-optional candidate**: a simple z-score or even a basic linear regression on ratio-over-time per agent works fine and lets you say "we used a lightweight statistical/ML approach here" — no need for anything heavier (isolation forest is overkill for a single-feature time series at hackathon scale, but mention it as a "next step" in your docs for extra credit on technical depth without having to actually implement it).
**Synthetic data generation**: Generate each agent with a stable historical ratio (e.g., 60% cash-out / 40% cash-in), then for 1–2 agents, shift the ratio sharply (e.g., to 90/10) starting at some point in the simulated timeline and hold it — ties into the "unusual activity causing liquidity shortage" narrative directly.
**FP note**: Legitimate demand shifts (e.g., start of month = more cash-out for bill payments) cause the same signature — document this as expected seasonal drift vs. the "sustained + sharp" pattern you're actually targeting.

### 10. Cross-provider timing correlation
**Detection**: For a set of synthetic "customer IDs" that exist across multiple providers (you'll need to simulate a shared identifier — see below), check if the same customer ID has cash-out activity at multiple providers within a tight window (e.g., <30 min) at the same or nearby agent location. Flag if count of such cross-provider co-occurrences for a customer exceeds a small threshold (e.g., ≥2 occurrences).
**Synthetic data generation**: This is the one pattern that needs a slightly different data model — you need a shared `customer_id` field that maps to accounts across ≥2 simulated providers (in reality these wouldn't share IDs, so document this as a simulation simplification / the "optional cross-provider" stretch goal). Generate 2–3 such customers, each with paired near-simultaneous cash-outs across two providers at the same agent location.
**Tuning**: Since this is explicitly optional/stretch in the brief, keep the threshold loose and lead your demo with "here's the interoperability insight — in production this needs a real shared identifier/KYC layer, which we've simulated here" — framing it honestly as a proof-of-concept will score better than pretending it's production-ready.
**FP note**: None needed in depth — just be upfront this pattern assumes an identity-resolution capability real interoperable systems don't yet have, which itself is a good "we understand the limits" line for judges.

---

## Cross-cutting build order (for your remaining hackathon time)

1. Shared data generator + baseline engine (schema above)
2. Patterns 1, 2, 5 (fastest to build, most directly map to the brief's own scenarios)
3. Patterns 3, 6, 7 (medium effort, still Tier 1)
4. Pattern 4 (needs the simple graph dict structure)
5. If time remains: 9 (your ML talking point), then 8, then 10 last (most stretch/optional)

## What to put in your "documentation" deliverable (this is directly graded per section 9)
For **every** pattern, have one line each on:
- What behavior is simulated (not detected from real fraud)
- What a flag means ("elevated risk of X, not confirmed fraud")
- Expected false-positive scenario (use the FP notes above)
- Human-review boundary ("flagged transactions are queued for manual review; system never auto-blocks or auto-reverses")

That last point — the explicit no-auto-action boundary — is worth restating in your final pitch/demo narration, since it directly addresses the "advisory only, not fraud-proof" constraint the brief calls out.
