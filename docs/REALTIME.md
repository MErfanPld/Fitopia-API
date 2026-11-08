# Realtime (WebSocket) — Fitopia API

REST remains the source of truth; events are hints to refetch. Events are emitted only after DB commit.

## Connect
1. `POST /api/realtime/ticket/` (Bearer JWT) → `{ticket, expires_in: 60}`.
2. Open `wss://<host>/ws/user/?ticket=<ticket>` (a Bearer header also works for non-browser clients).
3. Origin must be in `CORS_ALLOWED_ORIGINS`. Unauthenticated/expired → close code **4401**.
4. First message: `{"event":"connection.ready","data":{"user_id":N}}`.

Each user joins only group `user.<id>` (isolation). Message shape: `{"event": str, "data": {...}}`.

## Events
| event | data |
|---|---|
| token.created / token.approved / token.rejected / token.expired | token_id, gym_id, status, valid_until, (used_at) |
| credits.updated | tokens_total, tokens_used, tokens_remaining, days_remaining, has_active, reason |
| access.changed | can_request_token, reason, cooldown_until |
| subscription.updated | subscription summary + reason |

## Deployment (no Docker)
- `REALTIME_BACKEND=redis`, `CHANNEL_REDIS_URL=redis://127.0.0.1:6379/1`.
- Run daphne beside Gunicorn: `daphne -b 127.0.0.1 -p 8001 config.asgi:application` (systemd unit, same env file).
- Nginx: `location /ws/ { proxy_pass http://127.0.0.1:8001; proxy_http_version 1.1; proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection "upgrade"; proxy_set_header Host $host; proxy_read_timeout 3600s; }`
- Verified locally: daphne + separate publisher process through Redis (not on production).
