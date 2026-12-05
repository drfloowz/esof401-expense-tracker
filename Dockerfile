# ---------------------------------------------------------------------------
# Container image for the Expense & Subscription Tracker API
# Build:  docker build -t expense-tracker .
# Run:    docker run -p 8000:8000 expense-tracker
# ---------------------------------------------------------------------------

# Small official Python base image (Debian "slim" = no compilers/extra tools).
# The version is pinned so every build is reproducible.
FROM python:3.12-slim

# Do not write .pyc files; print logs immediately (no buffering) so Docker sees them in real time.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/expenses.db

WORKDIR /app

# Copy ONLY the dependency list first: Docker caches this layer, so dependencies are
# re-installed only when requirements.txt changes, not on every code change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Now copy the application code.
COPY app/ ./app/

# Security: do not run as root. Create an unprivileged user that owns /data (the SQLite folder).
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /data && chown appuser:appuser /data
USER appuser

# Documentation of the port the app listens on (published with -p / in compose).
EXPOSE 8000

# Docker itself checks the /health endpoint every 15s; the container is marked "unhealthy" if it fails.
# python is used instead of curl because curl is not installed in the slim image.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health').status == 200 else 1)"

# Start the web server. 0.0.0.0 = accept connections from outside the container.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
