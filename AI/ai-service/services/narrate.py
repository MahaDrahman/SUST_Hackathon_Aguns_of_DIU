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
from typing import Any, Dict, List, Optional


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

_en_cache: Optional[Dict[str, str]] = None
_bn_cache: Optional[Dict[str, str]] = None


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


def narrate(template_key: str, vars: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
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


def known_template_keys() -> List[str]:
    """For /narrate's auto-discovery and tests."""
    return sorted(_en().keys())
