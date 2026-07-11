# AI Service - SUST CSE Carnival 2026

Python + FastAPI "math brain" for the multi-provider agent decision-support
prototype. Read-only analytics microservice consumed by the Node.js backend.

## Quickstart (local)

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app:app --reload --port 8001

Then visit http://localhost:8001/docs.

## Layout

See `../chunks/00_INDEX.md` for the implementation sequence.

## Status

In active development. See `VALIDATION.md` (chunk 14) once Phase 8 lands.
