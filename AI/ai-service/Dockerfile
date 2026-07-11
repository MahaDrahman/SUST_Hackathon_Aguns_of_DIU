# AI service Dockerfile (FastAPI).
#
# Single-stage slim image. The AI service is read-mostly (it writes
# anomaly_outcomes / active_thresholds to the shadow DB) so we don't need
# a multi-stage build — `pip install` against a slim base adds ~150 MB
# which is acceptable for a Python service.
#
# Runs as a non-root user so the container can be locked down with
# `read_only: true` at the filesystem level if needed (compose leaves
# `/data` writable since the shadow DB lives there).

FROM python:3.12-slim

WORKDIR /app

# System deps: none beyond what the wheels already pull in. tini gives us
# proper SIGTERM handling for `docker stop`.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tini ca-certificates \
 && rm -rf /var/lib/apt/lists/

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as non-root. Numeric UID lets us match compose's `user:` directive.
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

ENV PYTHONUNBUFFERED=1

# Where the shadow DB lives. The backend writes to the same file via a
# shared volume; the AI service reads only. Set via compose env.
ENV AI_SERVICE_DB_PATH=/data/ai_shadow.db

EXPOSE 8001

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
