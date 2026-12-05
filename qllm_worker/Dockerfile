# Base image pinned by digest (C-03, T-14; SF-01). Installs only hash-locked wheels.
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /srv

COPY requirements.lock .
RUN pip install --require-hashes --no-deps -r requirements.lock

COPY *.py topics.json ./
USER 10001:10001
# Only the backend calls this, on the internal net_app network (TB-4).
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8001", "--no-server-header"]
