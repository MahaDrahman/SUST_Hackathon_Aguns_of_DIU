"""Structured response map (refined plan §6 + response-map plan).

Single source of truth for narrative + follow-up copy keyed by
``(anomaly_type, severity, recommendation)``.

Two layered concerns:

1. ``templates/response_map.json`` — narrative cells per
   ``{type}:{severity}:{recommendation}`` → ``{narrative_en,
   narrative_bn}``. ~60 explicit cells; falls back to a severity-derived
   default narrative when a cell is missing.

2. ``templates/followups.json`` — workflow-action copy per
   ``FollowupActionEnum`` value → ``{label_en, label_bn,
   instructions_en, instructions_bn, estimated_response_minutes}``.
   Action is derived from the (severity, recommendation) pair via
   :data:`ACTION_MATRIX`.

Both layers render through :func:`string.Template.safe_substitute` —
same substitution semantics as :mod:`services.narrate`.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from string import Template
from typing import Dict, List, Tuple

from models.enums import (
    AnomalyTypeEnum,
    FollowupActionEnum,
    RecommendationEnum,
    SeverityEnum,
)


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


# -----------------------------
# Action matrix
# -----------------------------
# (severity, recommendation) → followup action. Encodes the soft
# "what to do next" verb that maps (anomaly_type, severity,
# recommendation) onto a workflow action. Centralised so the policy is
# auditable in one place.
ACTION_MATRIX: Dict[Tuple[SeverityEnum, RecommendationEnum], FollowupActionEnum] = {
    (
        SeverityEnum.HIGH,
        RecommendationEnum.REQUIRES_REVIEW,
    ): FollowupActionEnum.ESCALATE_AREA_MANAGER,
    (
        SeverityEnum.MEDIUM,
        RecommendationEnum.REQUIRES_REVIEW,
    ): FollowupActionEnum.VERIFY_WITH_AGENT,
    (
        SeverityEnum.MEDIUM,
        RecommendationEnum.VERIFY,
    ): FollowupActionEnum.VERIFY_WITH_AGENT,
    (SeverityEnum.MEDIUM, RecommendationEnum.MONITOR): FollowupActionEnum.MONITOR_ONLY,
    (
        SeverityEnum.MEDIUM,
        RecommendationEnum.UNUSUAL,
    ): FollowupActionEnum.HOLD_FOR_AUDIT,
    (
        SeverityEnum.HIGH,
        RecommendationEnum.INVESTIGATE,
    ): FollowupActionEnum.ESCALATE_FRAUD_TEAM,
    (
        SeverityEnum.MEDIUM,
        RecommendationEnum.INVESTIGATE,
    ): FollowupActionEnum.ESCALATE_FRAUD_TEAM,
    (
        SeverityEnum.HIGH,
        RecommendationEnum.VERIFY,
    ): FollowupActionEnum.VERIFY_WITH_AGENT,
    (SeverityEnum.HIGH, RecommendationEnum.MONITOR): FollowupActionEnum.MONITOR_ONLY,
    (SeverityEnum.HIGH, RecommendationEnum.UNUSUAL): FollowupActionEnum.HOLD_FOR_AUDIT,
    (SeverityEnum.LOW, RecommendationEnum.UNUSUAL): FollowupActionEnum.NO_ACTION,
    (SeverityEnum.LOW, RecommendationEnum.MONITOR): FollowupActionEnum.NO_ACTION,
    (SeverityEnum.LOW, RecommendationEnum.VERIFY): FollowupActionEnum.MONITOR_ONLY,
    (
        SeverityEnum.LOW,
        RecommendationEnum.REQUIRES_REVIEW,
    ): FollowupActionEnum.VERIFY_WITH_AGENT,
    (
        SeverityEnum.LOW,
        RecommendationEnum.INVESTIGATE,
    ): FollowupActionEnum.HOLD_FOR_AUDIT,
}


# -----------------------------
# Cache loaders
# -----------------------------
@lru_cache(maxsize=1)
def _load_response_map() -> Dict[str, Dict[str, str]]:
    path = TEMPLATES_DIR / "response_map.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _load_followups() -> Dict[str, Dict[str, object]]:
    path = TEMPLATES_DIR / "followups.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# -----------------------------
# Public API
# -----------------------------
def _cell_key(
    anomaly_type: AnomalyTypeEnum,
    severity: SeverityEnum,
    recommendation: RecommendationEnum,
) -> str:
    return f"{anomaly_type.value}:{severity.value}:{recommendation.value}"


def lookup(
    anomaly_type: AnomalyTypeEnum,
    severity: SeverityEnum,
    recommendation: RecommendationEnum,
    vars: Dict[str, object] | None = None,
) -> Dict[str, object]:
    """Resolve an anomaly's full advisory unit.

    Returns a dict with: ``narrative_en``, ``narrative_bn``,
    ``followup_action``, ``followup`` (dict of label/insructions in EN
    + BN + estimated_response_minutes). Falls back gracefully if a
    cell is missing.
    """
    vars = vars or {}
    cells = _load_response_map()
    cell = cells.get(_cell_key(anomaly_type, severity, recommendation))
    if cell is None:
        # Fallback: severity-derived default narrative, recommendation-
        # derived default followup.
        en_default, bn_default = _severity_default_narrative(anomaly_type, severity)
    else:
        en_default = Template(cell.get("narrative_en", "")).safe_substitute(vars)
        bn_default = Template(cell.get("narrative_bn", "")).safe_substitute(vars)

    action = ACTION_MATRIX.get(
        (severity, recommendation), FollowupActionEnum.HOLD_FOR_AUDIT
    )
    return {
        "narrative_en": en_default,
        "narrative_bn": bn_default,
        "followup_action": action.value,
        "followup": followup_for_action(action),
    }


def followup_for_action(action: FollowupActionEnum) -> Dict[str, object]:
    data = _load_followups().get(action.value)
    if data is None:
        return {
            "label_en": action.value,
            "label_bn": action.value,
            "instructions_en": "",
            "instructions_bn": "",
            "estimated_response_minutes": None,
        }
    return {
        "label_en": str(data.get("label_en", "")),
        "label_bn": str(data.get("label_bn", "")),
        "instructions_en": str(data.get("instructions_en", "")),
        "instructions_bn": str(data.get("instructions_bn", "")),
        "estimated_response_minutes": data.get("estimated_response_minutes"),
    }


def known_cells() -> List[str]:
    """List every cell key present in response_map.json. Test helper."""
    return sorted(_load_response_map().keys())


def known_followups() -> List[str]:
    """List every followup-action key in followups.json. Test helper."""
    return sorted(_load_followups().keys())


# -----------------------------
# Severity-based default narrative (graceful degradation)
# -----------------------------
def _severity_default_narrative(
    anomaly_type: AnomalyTypeEnum,
    severity: SeverityEnum,
) -> Tuple[str, str]:
    """Fallback when (type, severity, recommendation) is not in the
    map. Produces a severity-flavoured generic narrative; never raises.
    """
    type_label = anomaly_type.value.replace("_", " ").lower()
    if severity == SeverityEnum.HIGH:
        en = f"Strong signal: {type_label} — worth urgent review."
        bn = f"শক্তিশালী সংকেত: {type_label} — জরুরি পর্যালোচনা প্রয়োজন।"
    elif severity == SeverityEnum.MEDIUM:
        en = f"Moderate signal: {type_label} — review recommended."
        bn = f"মাঝারি সংকেত: {type_label} — পর্যালোচনা সুপারিশকৃত।"
    else:
        en = f"Low signal: {type_label} — note for the daily review."
        bn = f"হালকা সংকেত: {type_label} — দৈনিক পর্যালোচনায় নোট।"
    return en, bn
