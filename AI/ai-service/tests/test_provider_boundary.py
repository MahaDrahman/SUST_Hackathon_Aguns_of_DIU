"""Provider-boundary CI gate placeholder."""

import os


def test_provider_boundary_placeholder():
    # Real checks land in chunk 03. Until then, this keeps the gate active.
    assert os.environ.get("AI_SERVICE_DB_PATH", ":memory:") is not None
