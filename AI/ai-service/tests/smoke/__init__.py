"""Smoke tests for the four mandatory demo scenarios.

These verify the AI-service side of the Node.js ↔ AI-service ↔ DB
contract. They run with an isolated, in-memory database (set up by
``tests/smoke/conftest.py``) and exercise the public HTTP surface
that the Node.js side will call.

For each scenario we seed a synthetic DB state that triggers the
expected behaviour, then assert the AI service returns the expected
shapes / values / narrative templates.
"""
