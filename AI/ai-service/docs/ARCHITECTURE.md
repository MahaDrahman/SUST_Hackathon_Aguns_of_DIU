# Architecture — Multi-Provider Agent Decision Support

## High-level diagram

```mermaid
flowchart LR
  subgraph Browser [Browser - Agent/Operator UI]
    UI[Dashboard / Agent View / Ops View]
  end

  subgraph NodeBackend [Node.js Backend]
    Express[Express API]
    Cases[Case workflow + audit]
    WebSockets[WebSocket fanout]
  end

  subgraph AIService [AI Service - Python + FastAPI]
    Forecast[/forecast/]
    Anomalies[/anomalies/]
    DQ[/data-quality/]
    Narrate[/narrate/]
    Metrics[/metrics/]
  end

  subgraph DB [SQLite or MongoDB]
    Tables[(transactions, balances, alerts, provider_feeds)]
  end

  UI -->|HTTPS| Express
  Express -->|sync HTTP/REST| Forecast
  Express -->|sync HTTP/REST| Anomalies
  Express -->|sync HTTP/REST| DQ
  Express -->|sync HTTP/REST| Narrate
  Express <-->|read/write| Tables
  Express --> WebSockets
  WebSockets --> UI

  Forecast -. read-only .-> Tables
  Anomalies -. read-only .-> Tables
  DQ -. read-only .-> Tables

  Metrics -. reads .-> Tables
  Metrics --> MetricsResults[(metrics/results/*.json)]
  MetricsResults --> Metrics
```

## Boundaries

- **AI service is read-only.** It has no endpoints that write to the
  authoritative tables. The DB user has `SELECT` permission only.
- **AI service never decides workflow.** It returns anomalies with
  `recommendation`; the Node.js backend interprets the recommendation
  and drives the case workflow. Where appropriate, anomalies also
  carry a `FollowupActionEnum` *suggestion* (e.g. `escalate_area_manager`)
  via the response-map layer. The suggestion is advisory; the service
  never executes the action.
- **AI service is the single source of analytics truth.** Ten detectors
  + ensemble combiner + adaptive thresholds all live in one service.
- **Node.js is the source of state truth.** Cases, audit log, alerts
  table — all written by Node.js, read-only from the AI service side.

## Sync model

- All AI-service endpoints are synchronous HTTP/REST.
- The Node.js side has a 500ms timeout per request. If exceeded, the
  caller falls back to "stale data, confidence LOW" copy.
- The AI service runs as a single uvicorn worker for the demo. EWMA
  state is in-process; running with multiple workers would cause
  divergent state. (See `RESPONSIBLE_DESIGN.md`.)

## Data flow per scenario

### Scenario A — Hidden provider shortage

1. UI loads Agent View for AG-014.
2. Node.js fires in parallel: `GET /forecast/AG-014`,
   `GET /anomalies/AG-014`, `GET /data-quality/feed-freshness`.
3. AI service reads `transactions`, `balances`, `provider_feeds`.
4. AI service returns forecasts with all 5 transparency fields.
5. Node.js formats UI: total balance bignumber, bKash red ETA card.
6. UI displays `forecast_warning_provider` Bangla banner via
   `/narrate`.

### Scenario B — Composite anomaly

Same as A, but `/anomalies/AG-014` returns multiple anomalies on bKash.
The ensemble combiner attaches `composite_signal` to each. UI shows the
composite severity badge.

### Scenario C — Stale feed

`/data-quality/feed-freshness` returns `STALE` for nagad. Forecast
endpoint downgrades confidence for nagad's forecast. UI renders the
"data_quality_stale" Bangla banner via `/narrate`.

### Scenario D — Coordinated response

Triggered by any anomaly. AI service emits signal; Node.js writes the
alert to the alerts table and creates a case in the case_workflow table.
Audit log entries (created/assigned/acknowledged/escalated/resolved) are
written by Node.js, not by the AI service.

## Files

| Layer | File |
|---|---|
| Entry | `app.py` |
| Routers | `routers/{forecast,anomalies,data_quality,narrate}.py` |
| Services | `services/{forecaster,anomaly,data_quality,narrate,response_map,adaptive_thresholds,logging_config,middleware}.py` |
| Schemas | `models/{schemas,enums}.py` |
| Templates | `templates/{en,bn}_messages.json`, `templates/{response_map,followups}.json` |
| Data access | `data_access/{connection,repository,zones}.py` |
| Calendars | `calendars/bd_holidays.py` |
| Metrics | `metrics/{eval.py,routers/metrics.py,results/*.json}` |
| Tests | `tests/test_*.py` |

## Detectors (10 total)

| # | Type | Detection rule | DB columns needed |
|---|---|---|---|
| 1 | `VELOCITY_SPIKE` | Trailing 10-min tx count > adaptive threshold × z | base |
| 2 | `REPEATED_AMOUNT` | ≥5 same-amount txs to the same counterparty in 60 min | base |
| 3 | `STRUCTURING_PATTERN` | ≥3 sub-threshold txs from one account in 30 min | base |
| 4 | `CIRCULAR_ACTIVITY` | ≥3 round-trips between A↔B in 30 min | `sender_id`, `receiver_id` |
| 5 | `BALANCE_CONFLICT` | Reconciled balance disagrees with transaction-derived balance | base |
| 6a | `ODD_HOUR_ACTIVITY` | Recent activity in 0-occurrence hour-of-day | base (history) |
| 6b | `IMPLAUSIBLE_TRAVEL` | Speed > 120 km/h between two `zone_id`s | `zone_id` |
| 7 | `HIGH_FAILURE_RATE` | Failures > 30 % over a recent window | base |
| 8 | `FAN_IN_PATTERN` | ≥10 distinct senders + ≥50k BDT within 1 hr | `sender_id` |
| 9 | `RATIO_DRIFT` | Cash-out:cash-in ratio shifts ≥2× vs 14-day baseline for ≥2 days | base |
| 10 | `CROSS_PROVIDER_TIMING` | `customer_id` cash-out across ≥2 providers within 30 min, same `zone_id` | `customer_id`, `zone_id` |

See `docs/RESPONSIBLE_DESIGN.md` for per-detector false-positive
documentation and `tests/test_anomaly_*.py` for the seeded-fixture
tests.

## Response map

Every anomaly in the `/anomalies/*` response carries an `advisory` block:

```json
{
  "anomalies": [{
    "type": "VELOCITY_SPIKE",
    "severity": "HIGH",
    "recommendation": "requires_review",
    ...
    "advisory": {
      "narrative": {"en": "...", "bn": "..."},
      "followup": {
        "action": "escalate_area_manager",
        "label": {"en": "...", "bn": "..."},
        "instructions": {"en": "...", "bn": "..."},
        "estimated_response_minutes": 60
      }
    }
  }]
}
```

The lookup is `services/response_map.py`, which reads
`templates/response_map.json` (type×severity×recommendation cells) and
`templates/followups.json` (action → bilingual label/instructions +
ETA). Both JSON files are covered by the same forbidden-words
pre-commit hook as the legacy `en_messages.json` / `bn_messages.json`.
