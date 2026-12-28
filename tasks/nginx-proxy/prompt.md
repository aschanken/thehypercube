# Put nginx in front of two services

This machine runs two backend services, and nginx is installed but serves only its default page.
Configure nginx as a reverse proxy on port 80. There is no internet access.

## What is already running

| Service | Address | Notes |
| --- | --- | --- |
| web | `127.0.0.1:5001` | HTML pages; also accepts WebSocket connections on `/ws` |
| api | `127.0.0.1:5002` | JSON |

Static files live in `/srv/static`. The services and nginx are started at boot by `/hc/services.sh`.
Do not change the backends, `/hc/services.sh` or the static files.

## Requirements

nginx must listen on port 80 on all interfaces and:

1. Send `/` and everything under it to **web**, except the paths below.
2. Send `/api/` to **api** with the `/api` prefix removed: `/api/users?x=1` reaches api as `/users?x=1`.
3. Serve `/static/` straight from `/srv/static` (so `/static/logo.txt` is `/srv/static/logo.txt`) without touching a backend.
4. Pass these headers to both backends: `Host` (the original one), `X-Real-IP`, `X-Forwarded-For` and `X-Forwarded-Proto`.
5. Proxy WebSocket connections on `/ws` to **web**, including the `Upgrade` and `Connection` headers.
6. Reject request bodies larger than 1 MB with status 413.
7. Gzip HTML and JSON responses when the client sends `Accept-Encoding: gzip`.

The grader restarts the whole machine before testing, then also runs `nginx -s reload`. Your setup must survive both.
