# syntax=docker/dockerfile:1

# Lightweight fetch -> markdown MCP server (zcaceres/fetch-mcp).
# It speaks stdio only, so we build it from source and put supergateway in
# front to expose it as a streamable-HTTP MCP endpoint on :8080/mcp.

# ---- builder: clone + build the stdio server with Bun (toolchain stays here) ----
FROM node:22.23.1-slim AS builder

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Pinned for reproducible, auditable builds — bump deliberately.
RUN npm install -g bun@1.3.14

WORKDIR /app

# Shallow, commit-pinned fetch: a compromised upstream main can't slip in, and
# we don't drag the full git history into the build.
RUN git init -q \
    && git remote add origin https://github.com/zcaceres/fetch-mcp.git \
    && git fetch -q --depth 1 origin 1ddb1a59cb09a2d38e759f2d7a97829680cbe514 \
    && git checkout -q FETCH_HEAD \
    && bun install \
    && bun run build

# ---- runtime: node + build output + runtime deps only (no git, no bun, no source) ----
FROM node:22.23.1-slim AS runtime

# Pinned stdio -> streamable-HTTP bridge.
RUN npm install -g supergateway@3.4.3 \
    && npm cache clean --force

WORKDIR /app

# The build externalizes jsdom / @mozilla/readability / turndown, so node_modules
# must ship; dist/ holds the bundled remainder. Owned by the unprivileged user.
COPY --from=builder --chown=node:node /app/dist ./dist
COPY --from=builder --chown=node:node /app/node_modules ./node_modules

# Drop root — run as the image's built-in unprivileged user.
USER node

EXPOSE 8080

# Liveness: is the HTTP port accepting connections?
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "require('net').connect(8080,'127.0.0.1').on('connect',()=>process.exit(0)).on('error',()=>process.exit(1))"

# Default streamable-HTTP path is /mcp.
CMD ["supergateway", \
     "--stdio", "node dist/index.js", \
     "--outputTransport", "streamableHttp", \
     "--port", "8080"]
