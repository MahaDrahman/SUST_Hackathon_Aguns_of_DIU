"""Tests for the structured response map (response_map.py)."""

from services import response_map
from models.enums import (
    AnomalyTypeEnum,
    FollowupActionEnum,
    RecommendationEnum,
    SeverityEnum,
)


# -----------------------------
# Cell lookup + substitution
# -----------------------------


def test_lookup_returns_bilingual_narrative_for_known_cell():
    out = response_map.lookup(
        AnomalyTypeEnum.VELOCITY_SPIKE,
        SeverityEnum.HIGH,
        RecommendationEnum.REQUIRES_REVIEW,
        vars={"count": 8, "window": 10, "volume": 40000, "z_score": 5.2},
    )
    assert "8" in out["narrative_en"]
    assert "10" in out["narrative_en"]
    assert "8" in out["narrative_bn"]
    assert out["followup_action"] == FollowupActionEnum.ESCALATE_AREA_MANAGER.value
    assert out["followup"]["label_en"]  # non-empty


def test_lookup_falls_back_gracefully_for_unknown_cell():
    out = response_map.lookup(
        AnomalyTypeEnum.CIRCULAR_ACTIVITY,
        SeverityEnum.LOW,
        RecommendationEnum.VERIFY,  # not in map
    )
    assert out["narrative_en"]  # not empty (fallback)
    assert out["narrative_bn"]  # not empty (fallback)
    assert out["followup_action"]  # always resolves


def test_lookup_handles_missing_vars():
    """Missing $vars stay literal, no KeyError."""
    out = response_map.lookup(
        AnomalyTypeEnum.REPEATED_AMOUNT,
        SeverityEnum.MEDIUM,
        RecommendationEnum.MONITOR,
        vars={},  # empty
    )
    assert out["narrative_en"]
    # template references $amount etc., they should stay as $amount in
    # the output (string.Template.safe_substitute behavior)
    assert "$" in out["narrative_en"]


# -----------------------------
# Action matrix
# -----------------------------


def test_action_matrix_high_requires_review_escalates_area_manager():
    out = response_map.lookup(
        AnomalyTypeEnum.STRUCTURING_PATTERN,
        SeverityEnum.HIGH,
        RecommendationEnum.REQUIRES_REVIEW,
    )
    assert out["followup_action"] == FollowupActionEnum.ESCALATE_AREA_MANAGER.value


def test_action_matrix_medium_monitor_is_monitor_only():
    out = response_map.lookup(
        AnomalyTypeEnum.ODD_HOUR_ACTIVITY,
        SeverityEnum.MEDIUM,
        RecommendationEnum.MONITOR,
    )
    assert out["followup_action"] == FollowupActionEnum.MONITOR_ONLY.value


def test_action_matrix_medium_unusual_is_hold_for_audit():
    out = response_map.lookup(
        AnomalyTypeEnum.STRUCTURING_PATTERN,
        SeverityEnum.MEDIUM,
        RecommendationEnum.UNUSUAL,
    )
    assert out["followup_action"] == FollowupActionEnum.HOLD_FOR_AUDIT.value


def test_action_matrix_high_investigate_escalates_review_team():
    out = response_map.lookup(
        AnomalyTypeEnum.CROSS_PROVIDER_TIMING,
        SeverityEnum.HIGH,
        RecommendationEnum.INVESTIGATE,
    )
    assert out["followup_action"] == FollowupActionEnum.ESCALATE_FRAUD_TEAM.value


# -----------------------------
# Followup cards
# -----------------------------


def test_followup_cards_present_for_all_actions():
    for action in FollowupActionEnum:
        out = response_map.followup_for_action(action)
        assert out["label_en"]
        assert out["label_bn"]
        assert out["instructions_en"] or out["instructions_bn"]


def test_known_cells_returns_sorted_list():
    cells = response_map.known_cells()
    assert isinstance(cells, list)
    assert cells == sorted(cells)
    assert "VELOCITY_SPIKE:HIGH:requires_review" in cells


def test_known_followups_returns_sorted_list():
    fups = response_map.known_followups()
    assert isinstance(fups, list)
    assert fups == sorted(fups)
    assert "escalate_area_manager" in fups


# -----------------------------
# Forbidden-words defensive check
# -----------------------------


def test_no_forbidden_words_in_response_map_or_followups_templates():
    """Defensive: enforce the safety vocabulary policy at the response_map
    level too (so future edits can't smuggle in unsafe wording).

    Uses whole-word matching to align with the pre-commit hook
    (``grep -niEw``). Identifier names like ``escalate_fraud_team`` are
    intentionally not flagged because the actionable policy is the
    visible wording, not internal identifiers."""
    import re

    forbidden_patterns = [
        re.compile(r"\b" + w + r"\b", re.IGNORECASE)
        for w in ("fraud", "guilty", "attack", "block", "freeze")
    ]
    import inspect

    src_response = inspect.getsource(response_map)
    src_fups = inspect.getsource(response_map._load_followups)
    src = src_response + src_fups
    for pat in forbidden_patterns:
        assert pat.search(src) is None, (
            "Forbidden wording found in services/response_map.py"
        )
