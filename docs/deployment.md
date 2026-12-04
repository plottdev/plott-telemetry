# Deploy Plott Telemetry

This guide uses a Coolify VPS with Traefik and managed PostgreSQL 17. Cloudflare fronts the API at `https://telemetry.plott.dev` and Cloudflare Pages serves the dashboard at `https://stats.plott.dev`. Substitute your own hostnames consistently if you use another domain.

## 1. Publish on GitHub

Create an empty GitHub repository for `plott-telemetry`. From a clean local `main`, add the repository URL and push.

```sh
git remote add origin https://github.com/YOUR_ORG/plott-telemetry.git
git push -u origin main
```

In GitHub Actions, confirm that the `api`, `web`, and `docker` jobs pass for the pushed commit before deploying.

## 2. Create the production admin token

```sh
openssl rand -hex 32
```

Save the output in a password manager and set it as a runtime secret in Coolify. The same token signs dashboard sessions and authenticates REST and MCP clients. Rotating it requires a redeploy with the new value and invalidates all active browser sessions and old Bearer credentials. Update client credentials and sign back in afterward.

## 3. Provision Coolify and PostgreSQL

1. Install Coolify on the VPS and confirm its Traefik proxy is running. Keep SSH and the Coolify admin interface restricted to operator access. Use a provider firewall or Docker-aware firewall rules for published ports. [Coolify firewall guide](https://coolify.io/docs/core/infrastructure/servers/firewall)
2. In your Coolify project, add a managed PostgreSQL resource on the same server and choose a PostgreSQL 17 image, such as `postgres:17-alpine`. Set a strong database password and use `plott_telemetry` as the database name. Keep the database private and save the internal connection URL. [Coolify database guide](https://coolify.io/docs/databases)
3. In Cloudflare R2, create a private Standard storage bucket and issue a token scoped to that bucket with object read/write access. In Coolify **Storage**, add the bucket name, S3 endpoint `https://ACCOUNT_ID.r2.cloudflarestorage.com`, and its access key and secret. Test the connection. R2 Standard includes 10 GB-month of free storage per month. [Coolify R2 setup](https://coolify.io/docs/core/s3-storage/r2), [R2 pricing](https://developers.cloudflare.com/r2/pricing/)
4. In the PostgreSQL resource's **Backups** settings, add a daily schedule such as `0 3 * * *` and enable S3 upload to the R2 destination. Configure retention for the local files and R2 backups, using an R2 lifecycle rule if needed. Run a backup, confirm the object exists in R2, and test a restore to an isolated database. [Coolify backups](https://coolify.io/docs/databases/backups)

### Deploy the API

Create a Dockerfile application connected to GitHub branch `main`. Set **Base Directory** to `/api` and **Dockerfile Location** to `/Dockerfile`. This builds the repository's `api/Dockerfile` with `api/` as its context. Set the exposed container port to `8000` and the domain to `https://telemetry.plott.dev`. Route through Traefik and leave the API container port unpublished on the VPS. [Coolify Dockerfile applications](https://coolify.io/docs/applications/builds/dockerfile)

Leave Coolify's dashboard health-check override disabled. The image probes `GET /healthz` on its internal port using Python. The dashboard HTTP override needs curl or wget inside the image. [Coolify health checks](https://coolify.io/docs/applications/configuration/health-checks)

Set these application runtime variables in Coolify.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://USER:PASSWORD@INTERNAL_HOST:5432/plott_telemetry` |
| `ADMIN_API_TOKEN` | The token from step 2 |
| `COOKIE_SECURE` | `true` |
| `CORS_ORIGINS` | `["https://stats.plott.dev"]` |
| `PORT` | `8000` |

Use the internal PostgreSQL hostname from Coolify. Change the internal URL's scheme to `postgresql+psycopg://` and preserve percent-encoding in credentials. Enter `CORS_ORIGINS` as the literal JSON list shown above. A bare URL fails settings validation at startup.

Set **Pre-deployment command** to `alembic upgrade head`. Coolify runs this hook inside the current container and skips it on the first deploy. For initial setup and releases with new migrations, also set **Post-deployment command** to `alembic upgrade head` so Alembic sees the new image's migration files. Both commands run directly on `PATH`. Check the post-deployment log for success before allowing traffic. `/healthz` checks database connectivity. Keep traffic paused while applying a new schema, use migrations compatible with the previous image during rolling deployments, and confirm the new revision with `alembic current` in the application terminal. [Coolify deployment commands](https://coolify.io/docs/applications/builds/dockerfile#deployment-commands)

### Schedule rollups and verify origin logging

1. In the API resource's **Scheduled Tasks**, add a task with frequency `0 2 * * *` and command `plott-telemetry rollup`. Set the server's task timezone to UTC. The command aggregates completed UTC days and months and purges raw events and batch records beyond the 365-day window. Run it manually once and review the exit status and JSON counts. [Coolify scheduled tasks](https://coolify.io/docs/core/automation/scheduled-tasks/overview)
2. In **Servers → your server → Proxy → Configuration**, keep Traefik access logging disabled. Verify that the proxy configuration and any attached log drain omit client IPs, forwarded IP headers, request headers and bodies, and user agents. Keep PostgreSQL statement and connection logging disabled for routine operation. The API image disables Uvicorn access logs and WebSocket handling and emits structured request summaries.

## 4. Protect the API with Cloudflare

1. In the Cloudflare zone, create a **Proxied** `A` record for `telemetry.plott.dev` pointing to the VPS IPv4 address. Add a proxied `AAAA` record only if the origin serves IPv6. Configure a hostname-matching origin certificate in Traefik. For Let's Encrypt behind the origin firewall, use Coolify's DNS-01 challenge with a Cloudflare token scoped to DNS edits for this zone. Enable **Full (strict)** in Cloudflare's **SSL/TLS** settings after the origin certificate is ready, and redirect client HTTP to HTTPS. [Coolify DNS challenge](https://coolify.io/docs/core/networking/proxy/traefik/dns-challenge), [Cloudflare Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)
2. Restrict inbound VPS ports `80` and `443` to the current Cloudflare IPv4 and IPv6 ranges at the provider firewall. Reject other sources on those ports and keep the API and database ports unpublished. Verify from outside the Cloudflare network that connecting directly to the VPS on either port fails, including with the correct Host header or TLS SNI. As an alternative, use Cloudflare Tunnel and close public ingress to those origin ports. [Cloudflare IP ranges](https://www.cloudflare.com/ips/), [Cloudflare origin protection](https://developers.cloudflare.com/fundamentals/security/protect-your-origin-server/)
3. Enable **Normalize incoming URLs** and **Normalize URLs to origin** under URL normalization so the edge rules and origin see the same normalized paths. In Cloudflare's **Security → WAF → Rate limiting rules**, use the rules for your plan below. On Business or an eligible Enterprise plan, create both rules with the Method field. Count by IP and use the **Block** action on every plan. Cloudflare uses the client IP at the edge for these counters. Keep request-level log exports that include client IPs or headers disabled. [Cloudflare URL normalization](https://developers.cloudflare.com/rules/normalization/settings/)

   **Ingestion** with an initial threshold of 30 requests per 10 seconds and a 10-second block. Tune for normal batching and shared networks.

   ```text
   (http.host eq "telemetry.plott.dev" and http.request.method eq "POST"
     and url_decode(http.request.uri.path) in {"/v1/events" "/v1/events/"})
   ```

   **Admin login** with an initial threshold of 5 requests per minute and a 5-minute block.

   ```text
   (http.host eq "telemetry.plott.dev" and http.request.method eq "POST"
     and url_decode(http.request.uri.path) in {"/v1/auth/session" "/v1/auth/session/"})
   ```

   **Free.** Use the single rule for ingestion. Count 30 requests per 10 seconds per IP and set a 10-second block.

   ```text
   (url_decode(http.request.uri.path) in {"/v1/events" "/v1/events/"})
   ```

   Only the API hostname serves `/v1/events` in this zone. The ingestion route returns `405` for methods other than `POST`. **Normalize URLs to origin** keeps the edge and origin paths aligned. Free has no second rule for login. Use the randomly generated admin token from step 2 for brute-force protection. Startup validation enforces a minimum of 32 characters.

   **Pro.** Add `http.host eq "telemetry.plott.dev" and` before the path condition in the Free expression and keep the same ingestion settings. Use the second rule for login. Copy the Business login expression and remove the Method condition. Count 5 requests per minute per IP and set a 5-minute block. The login rule also counts CORS preflight and sign-out requests to that path. [Cloudflare rate limiting availability](https://developers.cloudflare.com/waf/rate-limiting-rules/#availability)

4. Bypass caching for `telemetry.plott.dev` with a Cache Rule. Keep interactive browser challenges off the ingest and MCP endpoints so CLI and agent requests can reach the API.

## 5. Deploy the dashboard

In **Workers & Pages**, create a Pages project from the GitHub repository. Use these production build settings. [Pages Git integration](https://developers.cloudflare.com/pages/get-started/git-integration/), [Pages build image](https://developers.cloudflare.com/pages/configuration/build-image/)

| Setting | Value |
| --- | --- |
| Production branch | `main` |
| Root directory | `web` |
| Build command | `pnpm build` |
| Build output directory | `dist` |
| `NODE_VERSION` | `24` |
| `PNPM_VERSION` | `11.24.0`, matching `web/package.json` |
| `VITE_API_BASE_URL` | `https://telemetry.plott.dev` |

After a successful build, attach `stats.plott.dev` in the Pages project's **Custom domains** settings. The dashboard and API must be served over HTTPS on the same site so the dashboard can send the API's `SameSite=Lax` session cookie. `*.pages.dev` preview URLs are cross-site and will not send that cookie to `telemetry.plott.dev`. Log in on the custom domain. The production dashboard origin must exactly match the origin in `CORS_ORIGINS`. [Pages custom domains](https://developers.cloudflare.com/pages/configuration/custom-domains/)

For a single-host Coolify deployment, build `web/Dockerfile` with context `web/`, route the HTTPS domain to nginx port `80`, and keep the default relative API URL. Put web and API on a shared private Docker network with the API resolvable as `api:8000`, as in local Compose. If Coolify assigns a different service DNS name, update the upstream in `web/nginx.conf` before building. Restart nginx after replacement of the API container so it resolves the upstream again. Set `CORS_ORIGINS=[]` for the same-origin dashboard, keep `COOKIE_SECURE=true`, and apply the API cache bypass and rate limits to the shared hostname's API routes.

## 6. Verify before sending real traffic

- [ ] Run `curl --fail-with-body https://telemetry.plott.dev/healthz` and confirm `{"status":"ok"}`. Confirm that direct requests to the origin IP from outside Cloudflare are blocked.
- [ ] Send a test envelope with synthetic headers and confirm HTTP `204`.

  ```sh
  curl --silent --show-error --write-out '%{http_code}\n' \
    -H 'Content-Type: application/json' \
    -H 'X-Forwarded-For: 203.0.113.42' \
    -H 'CF-Connecting-IP: 198.51.100.7' \
    -H 'User-Agent: SecretTestAgent/9.9' \
    --data-binary @- https://telemetry.plott.dev/v1/events <<EOF
  {"schema":1,"installId":"$(openssl rand -hex 32)","sessionId":"$(openssl rand -hex 32)","context":{"plott":"1.0.0","node":"24.22","os":"linux","arch":"x64","ci":false},"events":[{"type":"session.start","surface":"cli"}]}
  EOF
  ```

- [ ] Inspect Traefik, API, PostgreSQL, and nginx logs where applicable. Confirm none contain the synthetic IPs, user agent, actual client IP, or request body. Confirm the API logs the route template, method, status, and duration.
- [ ] Confirm unauthenticated requests to `/v1/stats/overview` and `/mcp` return `401`. Connect a client to `https://telemetry.plott.dev/mcp` with its Bearer token, list tools, and call `get_overview`.
- [ ] Log in at `https://stats.plott.dev`. Confirm the test event appears and that refreshing the dashboard preserves the session.
- [ ] Confirm the rollup schedule is active and the latest database backup can be restored. Keep track of failed task runs and backup age.

## 7. Handle install ID erasure requests

Use the install ID supplied by the requester. In the Coolify PostgreSQL terminal, connect to the production database with an authorized operator account.

```sh
psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"
```

At the `psql` prompt, enter the 64-character hexadecimal install ID when prompted. The quoted parameter keeps it a SQL string literal.

```sql
\prompt 'Install ID to erase: ' install_id
BEGIN;
DELETE FROM ingest_batches WHERE session_id IN (
  SELECT session_id FROM raw_events WHERE install_id = lower(:'install_id')
);
DELETE FROM raw_events WHERE install_id = lower(:'install_id');
COMMIT;
```

Record completion without adding the install ID to application logs. Rollup tables contain aggregate counts without install IDs. Account for pre-deletion backups in your retention process and reapply erasures after a restoration before reopening access.

## 8. Remove forged telemetry

The ingestion endpoint is public, so anyone can send well-formed events that never happened. A single request can claim up to 200 events of 100,000 calls each. Rate limits bound how many requests arrive, not what each one claims.

Act while the affected days are still inside the 365-day raw window. Rollups for older days cannot be rebuilt. In the Coolify PostgreSQL terminal, look for install IDs with implausible volume.

```sql
SELECT install_id, sum(count) AS calls, min(received_hour), max(received_hour)
FROM raw_events
WHERE received_hour >= now() - interval '7 days'
GROUP BY install_id ORDER BY calls DESC LIMIT 10;
```

Delete the forged raw events together with every rollup row for the affected UTC days and months.

```sql
\prompt 'Forged install ID: ' install_id
\prompt 'First affected UTC day (YYYY-MM-DD): ' first_day
\prompt 'Last affected UTC day (YYYY-MM-DD): ' last_day
BEGIN;
DELETE FROM ingest_batches WHERE session_id IN (
  SELECT session_id FROM raw_events WHERE install_id = lower(:'install_id')
);
DELETE FROM raw_events WHERE install_id = lower(:'install_id');
DELETE FROM daily_usage_rollups WHERE day BETWEEN :'first_day' AND :'last_day';
DELETE FROM active_rollups
WHERE (period = 'day' AND period_start BETWEEN :'first_day' AND :'last_day')
   OR (
     period = 'month'
     AND period_start BETWEEN date_trunc('month', :'first_day'::date)::date
                          AND date_trunc('month', :'last_day'::date)::date
   );
COMMIT;
```

Then run `plott-telemetry rollup` in the API terminal. It rebuilds every completed day and month that has no rollup rows from the remaining raw events. If the forged events are spread over many install IDs, delete by `received_hour` range instead. Real events in that range are lost with them.
