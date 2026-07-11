# Demo Script — SUST CSE Carnival 2026

Duration target: **5 minutes** of guided walkthrough + 3 minutes of
Q&A buffer. Rehearse the order twice before the live demo.

## Setup before clicking anything

1. AI service running: `uvicorn app:app --reload --port 8001`. Visit
   `localhost:8001/docs` to confirm it's alive.
2. Node.js backend running on its default port, pointing at the same
   simulation DB.
3. Browser on the Agent View with AG-014 loaded and the bKash row
   highlighted red.
4. `pre-commit run --all-files` is clean.
5. `VALIDATION.md` is up to date and the team has a printed copy of
   `RESPONSIBLE_DESIGN.md`.
6. `metrics/results/*.json` exists so `/metrics/*` endpoints return
   real numbers.

## Scenario A — Hidden provider shortage (≈ 90 s)

What we show: the AI service flags a hidden shortage when bKash is
running out despite a healthy total.

Steps:
1. Open Agent View for **AG-014**.
2. Point at the bKash card — ETA bar shows "6.7 min remaining".
3. Hover the confidence pill — co-efficient-of-variation explanation:
   "band width 0.28× median — tight, reliable estimate."
4. Click the Bangla banner — show the rendered Bengali.

If a judge asks "why is this HIGH confidence with such a short ETA?":
> Confidence is derived from the p10–p90 quantile band, not a separate
> rule. The band is narrow here because bKash's recent burn rate has
> been stable.

If they ask "what if it gets noisier?": click the VOLATILE regime
example in the demo data.

If they ask about the **Coefficient of Variation**:
> It's `(p90−p10)/(2·p50)`. The band-derived confidence label uses
> this number. We don't have a separate rule table that could silently
> disagree with the math.

## Scenario B — Composite anomaly (≈ 90 s)

What we show: two distinct anomaly types co-occur on bKash with
composite evidence stronger than either alone.

Steps:
1. Open Agent View for **AG-014** (the dataset is the same; just
   scroll to the bKash anomaly badge).
2. Click the badge — Case Detail panel opens with two anomalies
   visible.
3. Each anomaly carries a `composite_signal` block listing the
   co-occurring types and a `composite_score` of ~0.91.
4. Show the Bangla composite banner.

If they ask "what's the math?":
> Noisy-OR combination: `1 - ∏(1 - pᵢ)`. With p=0.6 and 0.7,
> the composite is `1 - 0.4 × 0.3 = 0.88`. Standard in evidence
> combination; it saturates correctly and rewards having more
> independent signals.

If they ask "why is HIGH severity different from HIGH detector severity?":
> `composite_severity` reflects "is there something actually going on?";
> detector severity reflects "is this specific signal strong by itself?"
> The composite is evidence across signals, not just a max of severities.

If they ask "is this fraud?":
> No. Point at the `advisory_banner`: "Advisory signal — not a fraud
> determination." Point at `RESPONSIBLE_DESIGN.md`.

## Scenario C — Stale feed (≈ 60 s)

What we show: a stale Nagad feed lowers the recommended confidence cap
and the forecast warns the operator.

Steps:
1. Open Data Quality View — Nagad shows STALE.
2. Show the `typical_interval_minutes` (~4 min) and the actual
   `age_minutes` (~47 min) — the 3×-interval adaptive threshold is
   clearly exceeded.
3. Back to Agent View — Nagad card shows confidence LOW.
4. Click the warning banner.

If they ask "why adaptive and not fixed?":
> A provider that posts every 2 minutes going quiet for 5 minutes is a
> very different signal from one that posts every 10 minutes doing the
> same. The 3× factor is a well-known "if it's still 3× its usual
> cadence late, something is wrong" rule. The 5-minute floor prevents
> runaway tight thresholds for fast-posting providers.

## Scenario D — Coordinated response (≈ 60 s)

What we show: how the AI service signals into the Node.js case
workflow without owning it.

Steps:
1. From Case Detail → click "Acknowledge" (Node.js action). Audit log
   gets one new entry: `acknowledged by field_officer_42`.
2. Click "Escalate" → audit log shows `escalated to area_manager_7`.
3. Resolve → audit log final entry.

The key thing to **say** during this scenario:
> The AI service emits the anomaly. Node.js creates the case, manages
> the workflow, writes the audit log. The AI service is not involved in
> any of those workflow steps. That's the clean separation judges are
> told to look for in §13.3 of the problem statement.

## Optional: Show a Metrics endpoint (≈ 30 s)

Pick one — `/metrics/calibration` or `/metrics/ablation` — and walk
through the JSON.

If asked "is the model honest?":
> `metrics/calibration` measures actual coverage vs. claimed coverage of
> the [p10, p90] band. A well-calibrated model has actual ≈ 0.80 in
> every bucket. If it doesn't, the validation file says so — we don't
> hide bad news.

If asked "is the complex model worth it?":
> `metrics/ablation` shows three rows: naive, EWMA-only, full model.
> The full model has the lowest lead time on regime-shift-like
> periods. The numbers are published in `VALIDATION.md` regardless of
> which way it came out — if the full model loses to naive on this
> dataset, that finding is there too.

## Worst-case Q&A prep

| They ask... | We say... |
|---|---|
| "Are you claiming fraud?" | "No. The `advisory_banner` is always visible. The `recommendation` field is a Pydantic Enum; 'block' is not a value. Pre-commit hook forbids the word in code and templates." |
| "What if bKash goes down at 2am?" | "Detector E (abnormal failure rate) fires within 15 minutes. The case template suggests routing to provider operations, not agent review. Same `advisory_only` invariant applies." |
| "Why 5 detectors and not 3?" | "The problem statement names 'unusual velocity, repeated/near-identical amounts, splitting, circular activity, balance inconsistencies, location/time anomalies, abnormal failure rates.' We cover 5 of those. Each detector is closed-form statistics, so the marginal cost is low." |
| "Why Python and not a real ML model?" | "Closed-form statistics beat ML on this dataset. We measured it — see `metrics/ablation`. An LSTM would overfit the synthetic data. The plan (chunk 04) considered ARIMA/Prophet/LSTM/Holt-Winters and rejected each with reasons." |
| "Can this scale to 1M agents?" | "Production deployment needs a real DB (MongoDB or Postgres), an external EWMA-state store, and re-running the ablation on real data. The current single-worker uvicorn is for demo. The cost per request is bounded at O(1) for the forecaster and O(N log N) for the anomaly combiner — see `docs/ARCHITECTURE.md`." |
| "How do you know this doesn't make decisions for humans?" | "Every `recommendation` field is one of {unusual, requires_review, verify, monitor, investigate}. None say 'block' or 'deny.' The case workflow is Node.js. Operators always see evidence and review." |

## After the demo

- Tag the submission commit (see Phase 11 below).
- File any post-demo feedback in `POST_DEMO_NOTES.md` for next time.