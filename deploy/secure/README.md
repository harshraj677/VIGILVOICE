# HTTPS and WSS in front of VIGILVOICE

This is separate from the development setup in `deploy/compose.yaml`, which is unchanged. It adds one Nginx
that is the only public address. PostgreSQL, the API and LiveKit's administration stay on the server itself.

**Tested on one computer only**, with a real Nginx, API and LiveKit and a throwaway certificate authority
(`backend/tests/test_m08_https.py`). It has not run on a public server.

## What it does

- HTTPS with TLS 1.2 or 1.3. Plain HTTP only sends the visitor to HTTPS.
- WSS for live updates and for LiveKit's signalling. The voices go to LiveKit's UDP port, encrypted by WebRTC.
- Security headers, a limit on sign-in and other requests, and a size limit on each request.
- `/openapi.json`, `/docs` and `/redoc` are closed. So is LiveKit's administration.
- The log has no query strings, because search words are in them.

## Set it up

1. Get two names and a certificate for both: one for the dashboard and API, one for LiveKit. Put
   `fullchain.pem` and `privkey.pem` in a folder outside the repository. User 101 in the container must be able
   to read the key, and no other account.
2. Build the dashboard: `npm ci && npm run build` in `dashboard/`. The build also writes the script policy into
   each page.
3. Copy `.env.example` to `.env` here and fill it in.
4. In `backend/.env` set:

   | Setting | Value |
   |---|---|
   | `APP_ENV` | `production` |
   | `DEV_AUTH`, `API_DOCS` | `false` |
   | `DASHBOARD_ORIGIN` | `https://` and `SITE_NAME`, exactly |
   | `TRUSTED_PROXIES` | the address from which the API sees Nginx. If it is missing, all officers count as one address, and a few wrong passwords stop everybody from signing in |
   | `LIVEKIT_URL` | `wss://` and `LIVEKIT_NAME` (see the limit below) |
   | `CONTACT_POLICY_REF` | the approved rule for classifying contacts. Without it, monitored calls are refused |
   | `RECORDING_KEY_FILE` | see `backend/vigilvoice/recording_crypto.py` |

5. Start it: `docker compose --env-file deploy/secure/.env -f deploy/secure/compose.yaml up -d`

It listens on `127.0.0.1` until `BIND` is changed.

## Still needed

- Names, certificates and their renewal. After a renewal, restart Nginx.
- LiveKit itself: `deploy/livekit.yaml` is for one computer. A server needs its public address, an open UDP
  port, and TURN over TLS for networks that block UDP.
- The API and the live worker use `LIVEKIT_URL` for LiveKit's administration too, and this proxy closes that.
  Either let the server's own address reach `/twirp/`, or give the backend a second, internal address. That
  second setting does not exist yet: it is a change to shared code.
- Firewall rules, backups and monitoring.
- Raise `HSTS_SECONDS` only when HTTPS has worked for some weeks. Browsers remember it.
