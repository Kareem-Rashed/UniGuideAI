# Base image pinned by digest (C-03, T-14; SF-01, bumped for SF-17). Installs only hash-locked wheels.
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

# SF-19: apply Debian security updates newer than the pinned base digest (point-release lag).
# The per-build CycloneDX SBOM records the exact package versions that result (DV-16).
RUN apt-get update && apt-get -y upgrade --no-install-recommends && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /srv

COPY requirements.lock .
RUN pip install --require-hashes --no-deps -r requirements.lock

COPY *.py topics.json ./
USER 10001:10001
# Only the backend calls this, on the internal net_app network (TB-4).
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8001", "--no-server-header"]
