# Base image pinned by digest (C-03, T-14; SF-03, bumped for SF-17). npm ci only, no install scripts.
FROM node:20.20.2-bookworm-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0 AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:20.20.2-bookworm-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
# SF-19: apply Debian security updates newer than the pinned base digest (point-release lag).
# The per-build CycloneDX SBOM records the exact package versions that result (DV-16).
RUN apt-get update && apt-get -y upgrade --no-install-recommends && rm -rf /var/lib/apt/lists/*
# SF-18: the runtime only runs `node server.js`. The package managers bundled in the base image
# (npm and its own tar/glob/cross-spawn/sigstore deps, corepack, yarn) are build tools; removing them
# drops their CVEs and the ability to install anything at runtime.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /opt/yarn-* \
           /usr/local/bin/yarn /usr/local/bin/yarnpkg
WORKDIR /srv
COPY --from=build --chown=10001:10001 /src/.next/standalone ./
COPY --from=build --chown=10001:10001 /src/.next/static ./.next/static
# Self-hosted fonts and the wave artwork (CSP: font-src / img-src 'self'); standalone output does not include public/.
COPY --from=build --chown=10001:10001 /src/public ./public
USER 10001:10001
EXPOSE 3000
CMD ["node", "server.js"]
