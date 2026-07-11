"""Tests for the narration templates and substitution."""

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


def test_no_forbidden_words_in_en_templates(en_templates):
    forbidden = ["fraud", "guilty", "attack", "block", "freeze"]
    for word in forbidden:
        assert word not in json.dumps(en_templates).lower(), (
            f"Forbidden word '{word}' found in en_messages.json — "
            f"AI service is advisory-only."
        )


def test_no_forbidden_words_in_bn_templates(bn_templates):
    forbidden = ["fraud", "guilty", "attack", "block", "freeze"]
    for word in forbidden:
        assert word not in json.dumps(bn_templates).lower(), (
            f"Forbidden word '{word}' found in bn_messages.json — "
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
        any("\u0980" <= c <= "\u09ff" for c in v) for v in bn_templates.values()
    )
    assert has_bn, "Bangla templates appear empty — Noto Sans Bengali will show boxes."


def test_advisory_banner_is_in_every_language(en_templates, bn_templates):
    """The advisory banner must exist in both languages and is the most
    important safety text — verify it's present and contains the right
    framing."""
    assert "advisory" in en_templates["advisory_banner"].lower()
    assert "\u0980" <= bn_templates["advisory_banner"][0] <= "\u09ff" or any(
        "\u0980" <= c <= "\u09ff" for c in bn_templates["advisory_banner"]
    ), "Bangla advisory banner should contain Bangla characters"


def test_all_known_template_keys_match():
    """narrate.known_template_keys() should return sorted list of all 17."""
    keys = narrate_service.known_template_keys()
    assert len(keys) == 17
    assert keys == sorted(keys)
