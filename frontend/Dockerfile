# syntax=docker/dockerfile:1

FROM node:22.14.0-bookworm-slim AS build

WORKDIR /app

ENV CI=true

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN corepack enable \
    && pnpm install --frozen-lockfile

COPY . .
RUN pnpm run build \
    && node container/emit-standalone.mjs


FROM node:22.14.0-bookworm-slim AS runtime

WORKDIR /app

ENV HOST=127.0.0.1 \
    NODE_ENV=production \
    OPSPILOT_API_UPSTREAM=http://api:8000 \
    PORT=3000 \
    VINEXT_PORT=3001

COPY --from=build --chown=node:node /app/dist/standalone/ ./
COPY --from=build --chown=node:node /app/container/server.mjs ./container/server.mjs

USER node

EXPOSE 3000

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=5 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/healthz').then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))"]

CMD ["node", "container/server.mjs"]
