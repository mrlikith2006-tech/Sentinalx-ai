FROM node:24.16.0-bookworm-slim AS base
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS dependencies
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM base AS build
COPY --from=dependencies /app/node_modules ./node_modules
COPY frontend/package.json frontend/next.config.ts frontend/tsconfig.json ./
COPY frontend/public ./public
COPY frontend/src ./src

# These settings are browser-visible and are embedded by Next.js at build time.
ARG NEXT_PUBLIC_API_BASE_URL=/api/v1
ARG NEXT_PUBLIC_API_READ_TIMEOUT_MS=10000
ARG NEXT_PUBLIC_API_SUBMIT_TIMEOUT_MS=15000
ARG NEXT_PUBLIC_API_READ_RETRIES=2
ARG NEXT_PUBLIC_APP_ENV
ARG NEXT_PUBLIC_AUTH_SESSION_PATH
ARG NEXT_PUBLIC_AUTH_LOGIN_PATH
ARG NEXT_PUBLIC_AUTH_LOGOUT_PATH
ARG NEXT_PUBLIC_AUTH_ORGANIZATION_PATH
ARG NEXT_PUBLIC_AUTH_IDP_ORIGINS
ARG NEXT_PUBLIC_EVENTS_WS_PATH
# Match these non-secret build flags to runtime settings for prerendered routes.
ARG TWIN_VERIFIED_PROXY_ENABLED=false
ARG OBSERVABILITY_GRAFANA_ENABLED=false
ARG OBSERVABILITY_MLFLOW_ENABLED=false
ENV NODE_ENV=production \
    SENTINEL_FRONTEND_STANDALONE=1 \
    NEXT_PUBLIC_ENABLE_MOCK_AUTH=false \
    NEXT_PUBLIC_ENABLE_API_MOCKS=false
RUN npm run build

FROM base AS runtime
ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
RUN install -d -o node -g node /app/.next/cache

USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:' + process.env.PORT + '/login', { redirect: 'error', signal: AbortSignal.timeout(3000) }).then(r => { if (!r.ok) process.exit(1) }).catch(() => process.exit(1))"]
CMD ["node", "server.js"]
