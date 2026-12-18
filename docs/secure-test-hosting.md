# Secure test hosting

Settings (environment) that turn the API into a closed test host. All are off by default.

| Setting | Purpose |
|---|---|
| `ACCESS_ALLOWLIST_ENFORCED=true` | Only `ALLOWED_EMAILS` + `ADMIN_EMAILS` can sign in or call the API; self sign-up is closed. |
| `ALLOWED_EMAILS` | Comma-separated tester emails. |
| `ADMIN_EMAILS` | Owner/admin emails that can open the Activity page (`/admin/activity`). |
| `HIDE_API_DOCS=true` | No `/docs`, `/redoc`, `/openapi.json`. |
| `SESSION_MAX_MINUTES`, `SESSION_IDLE_MINUTES`, `SESSION_BIND_DEVICE` | Short sessions, one active session per account, bound to the browser it started on. |
| `RATE_LIMIT_LOGIN_PER_MIN`, `RATE_LIMIT_API_PER_MIN` | Per-IP limits. |
| `BLOCK_AUTOMATED_CLIENTS=true` | Neutral 403 for crawlers, AI fetchers and scripted clients (logged). |
| `EDGE_SHARED_SECRET` | Lets the web app's edge report page visits and blocked clients. |
| `GEOIP_CITY_DB`, `TOR_EXIT_LIST` | Optional offline geo database (.mmdb) and Tor exit list; empty means "unknown". |
| `TRUST_PROXY_HEADERS=true` | Read the client IP from `CF-Connecting-IP` / `X-Forwarded-For` (only behind a tunnel/proxy). |
| `WATERMARK_EXPORTS=true` | Burn the account email and date into exported print files. |
| `ALERT_WEBHOOK_URL` or `ALERT_SMTP_*` | Optional delivery of security alerts; otherwise they are shown on the Activity page only. |

Accounts: `python scripts/provision_test_users.py` creates the listed accounts with random passwords (printed once; redirect to a private file).

Tables: `auth_sessions`, `audit_events`, `security_alerts` (migration `006_secure_test_hosting`, which also joins the two 005 heads).
