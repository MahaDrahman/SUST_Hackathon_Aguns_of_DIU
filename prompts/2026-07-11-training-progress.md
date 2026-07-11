# Prompt: Training Script Progress Enhancement

**User request (2026-07-11):** Add more progress reporting everywhere in the training script.

## Changes

- Added `ProgressBar` class with ETA, speed, and percentage display
- Added comprehensive DB statistics breakdown (per-provider, per-status, per-type)
- Added per-provider training summary table with fitted/skipped/failed counts
- Added model cache size reporting (per-provider and total)
- Added performance rating (models/sec)
- Added total wall time tracking
- Fixed Prophet serialization API (`prophet.serialize.model_to_json()` not `model.model_to_json()`)
