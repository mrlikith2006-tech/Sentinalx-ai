# NGINX Reverse Proxy — Routing & Ops Notes

Config: `infrastructure/nginx/nginx.conf` (single file, self-contained).
Dev: HTTP on port 80. Prod: TLS block provided commented — mount real certs;
never disable verification.

## Public routes

| Route | Upstream | Notes |
|---|---|---|
| `/` | `frontend:80` | SPA; WS upgrade headers set |
| `/api/` | `backend:8000` | REST API |
| `/api/v1/ws` | `backend:8000` | WebSocket — long timeouts (3600s), conn limit 20 |
| `/api/v1/health/` | `backend:8000` | approved health only |
| `/twin/` | `digital_twin:8010` | twin API (path prefix stripped) |
| `/healthz` | — | proxy liveness, no upstream |

## Explicitly NOT routed (by absence — deny by default)

`/metrics`, `/admin`, `/internal`, postgres/redis/qdrant ports, mlflow UI,
grafana, prometheus. Monitoring access requires a separate authenticated
interface, not this server block.

## Controls

- **Request size**: `client_max_body_size 10m`; body/header/send timeouts set.
- **Upstream timeouts**: connect 5s, send 30s, read 60s; `proxy_next_upstream`
  on error/timeout/502/503, 2 tries, 10s cap.
- **Rate limits**: `api_limit` 30r/s burst 60, `auth_limit` 5r/s (zone defined;
  apply `limit_req zone=auth_limit` on auth routes when added), conn limit 50
  (20 for WS/twin).
- **Correlation**: `X-Correlation-ID` accepted or generated from
  `$request_id`, forwarded upstream; logged as `corr` in JSON access log.
- **Security headers**: nosniff, frame DENY, referrer-policy, CSP
  `default-src 'self'`; `server_tokens off`; `X-Powered-By`/`Server` hidden.
- **Sensitive data**: Authorization/Cookie never logged (log format excludes
  them); no request bodies logged.
- **Safe errors**: JSON `{"error":"service_unavailable"}` / `rate_limited`
  with Retry-After; no stack traces.

## For OpenCode (frontend)

- Consume `/api/` for backend calls; WS at `/api/v1/ws` (upgrade handled).
- Twin UI calls `/twin/v1/...` (prefix stripped → upstream sees `/v1/...`).
- Handle 429 (Retry-After) and 503 JSON error shapes.
- Send `X-Correlation-ID` (UUID) on requests for trace correlation.

## For Claude Code (integration)

- Mount config at `/etc/nginx/nginx.conf`; upstream hostnames must match
  compose service names (`backend`, `digital_twin`, `frontend`) on the
  `edge`/`internal` networks — add an `nginx` service to compose edge net.
- TLS: provision certs via secrets/orchestrator; uncomment 443 block; add
  HSTS only over real TLS; keep HTTP→HTTPS redirect optional per env.
- Do NOT route monitoring/DB endpoints publicly; expose via authenticated
  side-channel if needed.
- Proxy is NOT authZ — upstream services must still enforce authN/authZ.

## Validation status

- YAML-free text config; braces balanced, no tabs, directives present.
- **nginx binary NOT installed** — `nginx -t` not run; mock-upstream test
  pending Docker/nginx host. Treat as unverified until `nginx -t` passes.
