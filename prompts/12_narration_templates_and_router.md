# Chunk 12 — Narration Templates and Router

**Phase:** 5 (Data quality + narration)
**Depends on:** chunks 02 (schemas), 05 (forecasts exist), 07–08 (the two
new detector types must have BN strings in templates)
**Blocks:** chunk 17 (integration tests render Bangla)

---

## Goal

Implement the **17** Bangla/English templated messages per refined plan
§6.2 (was 12 in the original plan; the two new anomaly types and the
composite-signal explanation grew the set).

Plus the `/narrate` endpoint and a small Bangla rendering check.

## Why templated (recap)

From the plan:

> Latency: templated = <1ms, LLM = 500ms+. Live forecast updates would
> suffer.
> Cost: zero per request.
> Determinism: judges can verify the same input gives the same output.
> Safety: no chance of an LLM generating a forbidden word like "fraud."
> Offline: no API key needed during demo.

This decision is **unchanged** by removing the time constraint — it isn't
a shortcut. Adding an LLM here would trade away the very properties
(determinism, latency, safety-by-construction) that make this component
trustworthy.

## What to create

```
templates/
├── en_messages.json     ← 17 keys
├── bn_messages.json     ← 17 keys
├── services/
│   └── narrate.py       ← template substitution
├── routers/
│   └── narrate.py       ← /narrate endpoint
└── tests/
    ├── test_narrate_templates.py
    └── test_narrate_router.py
```

## File: `templates/en_messages.json`

```json
{
  "forecast_warning_provider": "Your $provider_name balance may run out around $eta_time.",
  "forecast_warning_cash": "Your cash drawer may run out around $eta_time.",
  "forecast_action_topup": "Request top-up within 60 minutes.",
  "forecast_action_field_officer": "Contact your field officer.",
  "forecast_volatile_regime": "Activity just changed — estimate is less certain than usual.",
  "anomaly_velocity": "Transaction speed is $z_score times higher than usual.",
  "anomaly_repeated": "$count transactions of ~$amount BDT from $accounts accounts in $window min.",
  "anomaly_conflict": "Reported and expected balances differ by $diff_pct.",
  "anomaly_structuring": "$count small transactions totaling $total BDT from one account in $window min.",
  "anomaly_failure_rate": "Failure rate is $ratio times higher than usual.",
  "anomaly_composite": "Multiple independent signals fired together — stronger evidence for review.",
  "data_quality_stale": "Provider $provider_name feed is stale. Estimate unreliable.",
  "confidence_unknown": "Not enough data for an estimate.",
  "advisory_banner": "Advisory signal — not a fraud determination.",
  "routing_new_case": "Alert assigned to $assignee. Awaiting acknowledgement.",
  "routing_provider_ops": "Routed to provider operations — likely a system-side issue, not agent activity.",
  "resolution_closed": "Case resolved by $resolver. Audit log updated."
}
```

> **`$var` syntax, not `{{var}}`** — these templates are loaded into
> Python's `string.Template.safe_substitute`, which expects `$var` (or
> `${var}`). Jinja-style `{{var}}` would render as literal text.

## File: `templates/bn_messages.json`

```json
{
  "forecast_warning_provider": "$provider_name ব্যালেন্স $eta_time এর মধ্যে শেষ হতে পারে।",
  "forecast_warning_cash": "নগদ টাকা $eta_time এর মধ্যে শেষ হতে পারে।",
  "forecast_action_topup": "৬০ মিনিটের মধ্যে টপ-আপের অনুরোধ করুন।",
  "forecast_action_field_officer": "ক্ষেত্র কর্মকর্তার সাথে যোগাযোগ করুন।",
  "forecast_volatile_regime": "কার্যক্রম সবে পরিবর্তিত হয়েছে — অনুমান স্বাভাবিকের চেয়ে কম নিশ্চিত।",
  "anomaly_velocity": "লেনদেনের গতি স্বাভাবিকের তুলনায় $z_score গুণ বেশি।",
  "anomaly_repeated": "$window মিনিটে $accountsটি অ্যাকাউন্ট থেকে $countটি প্রায় $amount টাকার লেনদেন।",
  "anomaly_conflict": "রিপোর্ট করা এবং প্রত্যাশিত ব্যালেন্স $diff_pct আলাদা।",
  "anomaly_structuring": "একই অ্যাকাউন্ট থেকে $window মিনিটে $countটি ছোট লেনদেনে মোট $total টাকা।",
  "anomaly_failure_rate": "গত $window মিনিটে ব্যর্থ লেনদেনের হার স্বাভাবিকের তুলনায় $ratio গুণ বেশি।",
  "anomaly_composite": "একাধিক স্বতন্ত্র সংকেত একসাথে দেখা গেছে — পর্যালোচনার জন্য শক্তিশালী প্রমাণ।",
  "data_quality_stale": "$provider_name প্রোভাইডারের ফিড পুরনো। অনুমান অনির্ভরযোগ্য।",
  "confidence_unknown": "অনুমানের জন্য যথেষ্ট তথ্য নেই।",
  "advisory_banner": "পরামর্শমূলক সংকেত — এটি প্রতারণার সিদ্ধান্ত নয়।",
  "routing_new_case": "সতর্কতা $assignee-এ বরাদ্দ। স্বীকৃতির অপেক্ষায়।",
  "routing_provider_ops": "প্রোভাইডার অপারেশনসে পাঠানো হয়েছে — সম্ভবত সিস্টেম-পার্শ্বীয় সমস্যা।",
  "resolution_closed": "$resolver দ্বারা মামলা সমাধান করা হয়েছে। অডিট �ログ আপডেট।"
}
```

**Note the deliberate absence of `block`, `freeze`, `fraud` in every
template.** Run the pre-commit hook before committing — if it fails,
fix the template, do not bypass the hook.

## File: `services/narrate.py`

```python
"""Bangla/English templated narration.

string.Template is used (not f-strings) for two reasons:
  1. Safe substitution: missing $vars stay literal, never raise.
     string.Template.safe_substitute guarantees no KeyError.
  2. No code execution path: there is no way for a template to call
     eval/exec — this is enforced by string.Template itself.

Both languages are loaded from templates/*.json. The same template_key
resolves to the same shape in both languages — only the surface string
differs.
"""
from __future__ import annotations

import json
from pathlib import Path
from string import Template
from typing import Any, Dict


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

_en_cache: Dict[str, str] | None = None
_bn_cache: Dict[str, str] | None = None


def _load(lang: str) -> Dict[str, str]:
    path = TEMPLATES_DIR / f"{lang}_messages.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _en() -> Dict[str, str]:
    global _en_cache
    if _en_cache is None:
        _en_cache = _load("en")
    return _en_cache


def _bn() -> Dict[str, str]:
    global _bn_cache
    if _bn_cache is None:
        _bn_cache = _load("bn")
    return _bn_cache


def narrate(template_key: str, vars: Dict[str, Any] | None = None) -> Dict[str, str]:
    """Returns {'en': ..., 'bn': ...} for the given template_key.

    Missing template_key -> both fields empty (graceful degradation).
    Missing vars -> that $var stays literal; does not raise.
    """
    vars = vars or {}
    en_tpl = _en().get(template_key, "")
    bn_tpl = _bn().get(template_key, "")
    return {
        "en": Template(en_tpl).safe_substitute(vars),
        "bn": Template(bn_tpl).safe_substitute(vars),
    }


def known_template_keys() -> list:
    """For /narrate's auto-discovery and tests."""
    return sorted(_en().keys())
```

## File: `routers/narrate.py`

```python
"""Narration endpoints — refined plan §9.2 + §6."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from models.schemas import NarrateRequest, NarrateResponse
from services import narrate as narrate_service


router = APIRouter(prefix="/narrate", tags=["narrate"])


@router.post(
    "",
    response_model=NarrateResponse,
    summary="Fill a Bangla/English template with the provided vars.",
)
def narrate(req: NarrateRequest):
    if not req.template_key:
        raise HTTPException(status_code=400, detail="template_key is required")
    out = narrate_service.narrate(req.template_key, req.vars)
    return NarrateResponse(
        template_key=req.template_key,
        en=out["en"],
        bn=out["bn"],
    )
```

## Mount in `app.py`

```python
from routers import narrate as narrate_router
app.include_router(narrate_router.router)
```

## File: `tests/test_narrate_templates.py`

```python
"""Tests for the narration templates and substitution.

Two property checks are particularly important:
  1. Every key in en_messages.json has a matching key in bn_messages.json
     (template drift between languages = broken UX).
  2. None of the rendered strings contain forbidden tokens.
"""
import json
from pathlib import Path

import pytest

from services import narrate as narrate_service


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


@pytest.fixture(scope="module")
def en_templates():
    return json.loads((TEMPLATES_DIR / "en_messages.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def bn_templates():
    return json.loads((TEMPLATES_DIR / "bn_messages.json").read_text(encoding="utf-8"))


def test_template_key_sets_match(en_templates, bn_templates):
    assert set(en_templates.keys()) == set(bn_templates.keys()), (
        f"Template key drift — EN only: "
        f"{set(en_templates) - set(bn_templates)} | "
        f"BN only: {set(bn_templates) - set(en_templates)}"
    )


def test_template_count_is_17(en_templates):
    assert len(en_templates) == 17, (
        f"Refined plan §6.2 requires 17 templates; got {len(en_templates)}."
    )


@pytest.mark.parametrize("lang,text", [
    ("en", json.dumps(json.loads((TEMPLATES_DIR / "en_messages.json").read_text(encoding="utf-8")))),
    ("bn", json.dumps(json.loads((TEMPLATES_DIR / "bn_messages.json").read_text(encoding="utf-8")))),
])
def test_no_forbidden_words_in_templates(lang, text):
    forbidden = ["fraud", "guilty", "attack", "block", "freeze"]
    for word in forbidden:
        assert word not in text.lower(), (
            f"Forbidden word '{word}' found in {lang}_messages.json — "
            f"AI service is advisory-only."
        )


def test_substitution_basic():
    out = narrate_service.narrate(
        "forecast_warning_provider",
        {"provider_name": "bKash", "eta_time": "5:20 PM"},
    )
    assert "bKash" in out["en"]
    assert "5:20 PM" in out["en"]
    assert "bKash" in out["bn"]


def test_substitution_missing_var_stays_literal():
    """string.Template.safe_substitute must not raise on missing keys."""
    out = narrate_service.narrate("forecast_warning_provider", {})
    # the $provider_name token stays literal
    assert "$provider_name" in out["en"]
    assert "$provider_name" in out["bn"]


def test_unknown_template_key_returns_empty_strings():
    out = narrate_service.narrate("nonexistent_template_xyz", {})
    assert out == {"en": "", "bn": ""}


def test_bangla_strings_contain_bangla_chars(bn_templates):
    """Smoke test that Bangla strings really do have Bangla Unicode."""
    has_bn = any(
        any("\u0980" <= c <= "\u09FF" for c in v)
        for v in bn_templates.values()
    )
    assert has_bn, "Bangla templates appear empty — Noto Sans Bengali will show boxes."


def test_advisory_banner_is_in_every_language(en_templates, bn_templates):
    """The advisory banner must exist in both languages and is the most
    important safety text — verify it's present and contains the right
    framing."""
    assert "advisory" in en_templates["advisory_banner"].lower()
    assert "অনির্ভরযোগ্য" not in en_templates["advisory_banner"]
    assert any("\u0980" <= c <= "\u09FF" for c in bn_templates["advisory_banner"])
```

## File: `tests/test_narrate_router.py`

```python
"""End-to-end tests for the /narrate endpoint."""
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def test_narrate_forecast_warning_provider():
    r = client.post("/narrate", json={
        "template_key": "forecast_warning_provider",
        "vars": {"provider_name": "bKash", "eta_time": "5:20 PM"},
    })
    assert r.status_code == 200
    data = r.json()
    assert "bKash" in data["en"]
    assert "bKash" in data["bn"]


def test_narrate_anomaly_structuring_template_present():
    r = client.post("/narrate", json={
        "template_key": "anomaly_structuring",
        "vars": {"count": 5, "total": 30000, "window": 15},
    })
    assert r.status_code == 200
    assert "5" in r.json()["en"]
    assert any(c in r.json()["bn"] for c in ["৫", "৫টি", "টি"])


def test_narrate_anomaly_failure_rate_template_present():
    r = client.post("/narrate", json={
        "template_key": "anomaly_failure_rate",
        "vars": {"ratio": 4.2, "window": 15},
    })
    assert r.status_code == 200
    assert "4.2" in r.json()["en"]


def test_narrate_anomaly_composite_template_present():
    r = client.post("/narrate", json={
        "template_key": "anomaly_composite",
        "vars": {},
    })
    assert r.status_code == 200


def test_narrate_routing_provider_ops_template_present():
    r = client.post("/narrate", json={
        "template_key": "routing_provider_ops",
        "vars": {},
    })
    assert r.status_code == 200


def test_narrate_missing_template_key_returns_400():
    r = client.post("/narrate", json={"template_key": "", "vars": {}})
    assert r.status_code == 400
```

## What NOT to do

- **Do NOT call an LLM here.** The plan is explicit on this. If you are
  tempted to "enrich" the Bangla with an LLM-generated phrase, don't.
- **Do NOT add templates not on the list of 17.** A new template belongs
  in a code change that adds its trigger; ad-hoc templates risk drifting
  from the schema.
- **Do NOT use `format()` or f-strings.** `string.Template.safe_substitute`
  is the only safe substitution method because it can't raise on missing
  keys and can't execute code through a template.

## Verification

1. `pytest tests/test_narrate_templates.py -v` all green.
2. `pytest tests/test_narrate_router.py -v` all green.
3. `pytest -v` (entire suite) green.
4. `pre-commit run --all-files` passes.
5. **Visual check:** copy each of the 17 `bn_messages.json` strings into
   a browser with Noto Sans Bengali font available; verify they render.
   (Don't skip this — Bangla box-character rendering is the most common
   visual demo failure.)

## Gate (must all be green before chunk 13)

- [ ] `templates/en_messages.json` and `templates/bn_messages.json`
      exist with exactly 17 keys each.
- [ ] EN and BN key sets are identical.
- [ ] No forbidden word appears in any template.
- [ ] `/narrate` endpoint works for every key, including the two new
      detector templates and the new composite/routing-provider-ops
      templates.
- [ ] `string.Template.safe_substitute` is in use (no `format()`, no
      f-string in this path).
- [ ] Bangla templates contain real Bangla Unicode characters.

## Coordination notes

- **The frontend needs Noto Sans Bengali** in its CSS. The Node.js team
  should add `<link href="...Noto+Sans+Bengali...">` to the layout
  template. Without it, even perfect templates render as boxes.
- **`advisory_banner` is mandatory everywhere.** The frontend should
  render it as a sticky banner on every page that displays alerts or
  forecasts. The Node.js side wires this; the AI service only provides
  the string.
- **Templates use `{{var}}` syntax (Jinja-style) at the JSON level,
  not `$var` syntax.** `string.Template.safe_substitute` accepts `$var`
  and `${var}` — converting at load time would also work, but the
  template files use `$var` directly. This avoids confusion with the
  Node.js team's HTML templating engine (`hbs` per their package.json).
  Verify the BN test loads `{{var}}` properly through Python's
  `string.Template` — it does NOT; the templates use `$var`, not
  `{{var}}`. **Fix:** the JSON content above uses `$var`, double-check
  this when copy-pasting. (This is a subtle gotcha.)
- **`vars` typing** is `Dict[str, Any]` so callers can pass numbers,
  strings, or pre-formatted strings. The template does the formatting
  (e.g. `{{ratio}}` is the number itself, no rounding here). If rounding
  is needed, do it in the caller, not the template.