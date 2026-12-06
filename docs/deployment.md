# Deploy Plott Telemetry

This guide runs the backend on a single Google Compute Engine `e2-micro` VM with Docker Compose: PostgreSQL 17, the API, and `cloudflared`. The VM has no public HTTP ports. A Cloudflare Tunnel exposes the API at `https://telemetry.plott.dev` behind Cloudflare's WAF and rate limiting. Cloudflare Workers serves the static dashboard at `https://stats.plott.dev`, and Cloudflare R2 stores daily database dumps. Substitute your own hostnames consistently if you use another domain.

## Cost

| Component | Monthly cost | Notes |
| --- | --- | --- |
| `e2-micro` VM in `us-central1`, `us-east1`, or `us-west1` | $0 | One `e2-micro` per billing account is in the Compute Engine [Free Tier](https://cloud.google.com/free/docs/free-cloud-features). |
| 20 GB `pd-balanced` boot disk | about $2 | The Free Tier covers only 30 GB of `pd-standard`, which gets 0.75 read IOPS per GiB (about 22 IOPS at 30 GB). That is too slow for PostgreSQL and swap. `pd-balanced` gets a 3,000 IOPS baseline at any size. [Disk performance](https://cloud.google.com/compute/docs/disks/performance) |
| Ephemeral external IPv4 | $0 to about $3.65 | The VM needs it for outbound traffic. The Free Tier list does not mention external IPs, so check **Billing → Reports** after the first days. Never reserve a static IP. |
| Internet egress on Standard Network Tier | $0 | Standard Tier includes 200 GiB of free egress per month. [Network Service Tiers pricing](https://cloud.google.com/network-tiers/pricing) |
| Cloudflare DNS, Tunnel, WAF, Workers, R2 | $0 | R2 Standard includes 10 GB-month of free storage. [R2 pricing](https://developers.cloudflare.com/r2/pricing/) |

The total stays under $6 per month. A Google AI Pro subscription includes a $10 monthly Google Cloud credit through the [Google Developer Program](https://developers.google.com/program), which covers it.

A larger machine or Cloud SQL would exceed that credit. Cloud Run writes request logs with client IPs and user agents that can only be excluded after the fact, which conflicts with the zero-IP rule. The VM keeps the same container and PostgreSQL model as a regular VPS, so moving to one later is a dump and restore (section 12).

## 1. Publish on GitHub

Create an empty GitHub repository for `plott-telemetry`. From a clean local `main`, add the repository URL and push.

```sh
git remote add origin https://github.com/YOUR_ORG/plott-telemetry.git
git push -u origin main
```

In GitHub Actions, confirm that the `api`, `web`, and `docker` jobs pass for the pushed commit before deploying.

## 2. Keep the production secrets

Section 7 generates `ADMIN_API_TOKEN` and `POSTGRES_PASSWORD` on the VM with `openssl rand -hex`, and sections 6 and 8 add the tunnel token and the R2 keys. Copy each into a password manager vault for this deployment, which becomes the source to rebuild the VM from. Hex keeps the password safe inside `DATABASE_URL` without percent-encoding. The admin token signs dashboard sessions and authenticates REST and MCP clients. To rotate it, change `ADMIN_API_TOKEN` in `/opt/plott-telemetry/.env` and run `docker compose up -d api`. Rotation invalidates all browser sessions and old Bearer credentials. Update client credentials and sign back in afterward.

## 3. Set up billing

1. If you have Google AI Pro, activate its benefits in the [Google Developer Program](https://developers.google.com/program) with the same Google account and link the monthly credit to your Cloud Billing account. Confirm it appears under **Billing → Credits**. Each monthly credit expires 12 months after it is issued.
2. Under **Billing → Budgets & alerts**, create an **Alerts only** monthly budget equal to the credit, in your billing account's currency. Spend cap budgets do not cover Compute Engine. In its scope, clear **Promotional credits** and **Subscription credits** so the budget tracks spend before the credit, and keep **Free tier credits** selected so the free VM does not count. Add alerts at 50% and 90% of actual spend and at 100% of forecasted spend. Budgets only alert, and the first alert can take several hours. [Budgets](https://cloud.google.com/billing/docs/how-to/budgets)

## 4. Create the VM

Install and authenticate the [`gcloud` CLI](https://cloud.google.com/sdk/docs/install). Select the project and enable the Compute Engine and Identity-Aware Proxy APIs.

```sh
gcloud config set project YOUR_PROJECT_ID
gcloud services enable compute.googleapis.com iap.googleapis.com
```

Create a dedicated network. Enabling Compute Engine creates a `default` network with rules that open SSH and RDP to `0.0.0.0/0`, so delete it. A new network denies all ingress except what you allow, and here that is SSH from the IAP range only. [IAP TCP forwarding](https://cloud.google.com/iap/docs/using-tcp-forwarding)

```sh
gcloud compute firewall-rules delete default-allow-icmp \
  default-allow-internal default-allow-rdp default-allow-ssh
gcloud compute networks delete default
gcloud compute networks create plott-vpc --subnet-mode=auto
gcloud compute firewall-rules create plott-allow-iap-ssh \
  --network=plott-vpc --direction=INGRESS --action=ALLOW --rules=tcp:22 \
  --source-ranges=35.235.240.0/20 --target-tags=plott-iap-ssh
```

Create the VM in a Free Tier region. It has no service account because nothing on it calls Google Cloud APIs.

```sh
gcloud compute instances create plott-telemetry \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-project=debian-cloud --image-family=debian-13 \
  --boot-disk-type=pd-balanced --boot-disk-size=20GB \
  --network-interface=network=plott-vpc,network-tier=STANDARD \
  --tags=plott-iap-ssh \
  --metadata=enable-oslogin=TRUE \
  --no-service-account --no-scopes \
  --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring
```

Connect over IAP. Project owners already have the roles it needs. Other operators need `roles/iap.tunnelResourceAccessor` and `roles/compute.osAdminLogin`.

```sh
gcloud compute ssh plott-telemetry --zone=us-central1-a --tunnel-through-iap
```

Run interactive SSH sessions in a regular terminal. Commands pasted from a narrow window can arrive with line breaks inside long lines, so the commands below keep lines short, and section 7 copies multi-line files with `gcloud compute scp` instead.

Lower the Compute Engine quotas to what the VM uses, so neither a mistake nor a stolen account can create larger machines. In **IAM & Admin → Quotas & System Limits**, set **CPUs (all regions)** to its current usage (`1` for one `e2-micro`), check that **GPUs (all regions)** is `0`, and set **Persistent Disk SSD (GB)** in the VM's region to `30`. Decreases apply at once. Raise them again before resizing the VM.

## 5. Prepare the VM

Run these commands inside the SSH session. Google's Debian images already install security updates daily with `unattended-upgrades`. [Debian image configuration](https://cloud.google.com/compute/docs/images/os-details)

Set UTC and add 2 GiB of swap. The VM has 1 GiB of RAM, and swap absorbs image builds and short spikes.

```sh
sudo timedatectl set-timezone UTC
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf
sudo sysctl -p /etc/sysctl.d/99-swap.conf
```

Install Docker Engine with the Compose plugin from [Docker's Debian repository](https://docs.docker.com/engine/install/debian/), plus `git` and `rclone`.

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl git rclone
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
ARCH="$(dpkg --print-architecture)"
. /etc/os-release
KEY=/etc/apt/keyrings/docker.asc
URL=https://download.docker.com/linux/debian
LINE="deb [arch=$ARCH signed-by=$KEY] $URL $VERSION_CODENAME stable"
echo "$LINE" | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli \
  containerd.io docker-buildx-plugin \
  docker-compose-plugin
sudo gpasswd -a "$USER" docker
```

The `tee` prints one line ending in `trixie stable`. OS Login users are not listed in `/etc/passwd`, so use `gpasswd` instead of `usermod` to join the `docker` group. Reconnect over SSH for the group to take effect, and check with `docker run --rm hello-world`.

## 6. Create the Cloudflare Tunnel

1. In **Cloudflare Zero Trust → Networks → Tunnels**, create a **Cloudflared** tunnel named `plott-telemetry`. Choose **Docker** as the environment and copy the token after `--token`. [Create a remote tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/get-started/create-remote-tunnel/)
2. The dashboard waits for a first connection before it continues. Run the connector once on the VM, paste the token at the silent `read` prompt, and stop it with Ctrl+C after the dashboard shows it connected. `-e TUNNEL_TOKEN` passes the variable without putting the token on the command line or in the shell history.

   ```sh
   read -rs TUNNEL_TOKEN
   export TUNNEL_TOKEN
   docker run --rm -e TUNNEL_TOKEN \
     cloudflare/cloudflared:latest \
     tunnel --no-autoupdate run
   ```

3. In the tunnel's **Routes** tab, add a **Published application** with hostname `telemetry.plott.dev` and service URL `http://api:8000`, which is the API's name on the Compose network. Pick the domain from the zone list. Cloudflare creates the proxied DNS record. A wildcard DNS record in the zone does not interfere, because the specific record wins.

## 7. Deploy the stack

Everything lives in `/opt/plott-telemetry`, with the repository checked out in `src/`.

```sh
sudo mkdir -p /opt/plott-telemetry
sudo chown "$USER:$USER" /opt/plott-telemetry
cd /opt/plott-telemetry
git clone https://github.com/YOUR_ORG/plott-telemetry.git src
```

Create `.env` with owner-only permissions. The secrets are generated on the VM and never leave it except into your password manager. At the silent `read` prompt, paste the tunnel token. Enter `CORS_ORIGINS` as the literal JSON list shown. A bare URL fails settings validation at startup.

```sh
umask 077
PG="$(openssl rand -hex 24)"
ADMIN="$(openssl rand -hex 32)"
echo "POSTGRES_PASSWORD=$PG" > .env
echo "ADMIN_API_TOKEN=$ADMIN" >> .env
echo 'CORS_ORIGINS=["https://stats.plott.dev"]' >> .env
read -rs TUNNEL_TOKEN
echo "TUNNEL_TOKEN=$TUNNEL_TOKEN" >> .env
unset PG ADMIN TUNNEL_TOKEN
grep ADMIN_API_TOKEN .env
```

Save the printed admin token, and the rest of `.env` if you like, in your password manager.

Write `compose.yaml` and `deploy.sh` below on your own machine and copy them to the VM, then make the script executable on the VM with `chmod 700 /opt/plott-telemetry/deploy.sh`.

```sh
gcloud compute scp compose.yaml deploy.sh \
  plott-telemetry:/opt/plott-telemetry/ \
  --zone=us-central1-a --tunnel-through-iap
```

`compose.yaml` publishes no host ports, sizes PostgreSQL for 1 GiB of RAM, and rotates container logs so they cannot fill the disk.

```yaml
x-logging: &logging
  driver: json-file
  options:
    max-size: "10m"
    max-file: "3"

services:
  postgres:
    image: postgres:17-alpine
    restart: unless-stopped
    command: postgres -c shared_buffers=128MB -c work_mem=4MB -c maintenance_work_mem=64MB -c max_connections=50
    environment:
      POSTGRES_DB: plott_telemetry
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?required}
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "plott_telemetry"]
      interval: 5s
      timeout: 3s
      retries: 15
    mem_limit: 384m
    logging: *logging

  api:
    build: ./src/api
    restart: unless-stopped
    environment:
      DATABASE_URL: postgresql+psycopg://postgres:${POSTGRES_PASSWORD}@postgres:5432/plott_telemetry
      ADMIN_API_TOKEN: ${ADMIN_API_TOKEN:?required}
      COOKIE_SECURE: "true"
      CORS_ORIGINS: ${CORS_ORIGINS:?required}
    depends_on:
      postgres:
        condition: service_healthy
    # The e2-micro CPU can take over a minute to start the API right after a build.
    healthcheck:
      start_period: 120s
    mem_limit: 320m
    logging: *logging

  cloudflared:
    image: cloudflare/cloudflared:latest
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      TUNNEL_TOKEN: ${TUNNEL_TOKEN:?required}
    depends_on:
      api:
        condition: service_healthy
    mem_limit: 128m
    logging: *logging

volumes:
  pgdata:
```

PostgreSQL statement and connection logging are off by default. The API image disables Uvicorn access logs and WebSocket handling and emits structured request summaries. `cloudflared` does not log requests at its default level. Cloudflare always forwards the visitor IP in `X-Forwarded-For` (section 9), but the API reads no request header except `Content-Type` and never logs or stores the IP.

`deploy.sh` checks out a commit of `main`, the latest one unless you pass a commit SHA, and refuses commits that are not on `main`. Then it builds the API, applies migrations before the new image takes traffic, and starts the stack.

```sh
#!/usr/bin/env bash
set -euo pipefail
cd /opt/plott-telemetry
git -C src fetch --quiet origin main
commit="${1:-origin/main}"
git -C src merge-base --is-ancestor "$commit" origin/main
git -C src checkout --quiet --detach "$commit"
docker compose build api
docker compose pull cloudflared
docker compose up -d --wait postgres
docker compose run --rm api alembic upgrade head
docker compose up -d --wait
docker compose run --rm api alembic current
```

Copy both files as shown above and run `./deploy.sh` in `/opt/plott-telemetry`. The first build takes a few minutes and ends with the Alembic revision marked `(head)`. Run `./deploy.sh` again for each release, or let GitHub Actions run it as described below. Keep migrations compatible with the previous image, because the old container serves traffic while they run. Confirm the tunnel shows **Healthy** in Cloudflare Zero Trust.

### Deploy from GitHub Actions

`.github/workflows/deploy.yml` runs `deploy.sh` on the VM with the exact commit that passed CI on `main`. It stays skipped until the repository variables below exist. It authenticates with [Workload Identity Federation](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines), so no Google key is stored in GitHub, and it reaches the VM through IAP. The service account logs in through OS Login with admin rights and runs `deploy.sh` as the owner of `/opt/plott-telemetry`. Treat push access to `main` as root access to the VM.

Run these commands once on your machine, after the first manual `./deploy.sh` has succeeded.

```sh
PROJECT_ID=YOUR_PROJECT_ID
REPO=YOUR_ORG/plott-telemetry
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
REPO_ID="$(gh api "repos/$REPO" --jq .id)"
SA="github-deploy@$PROJECT_ID.iam.gserviceaccount.com"
POOL="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github"

gcloud services enable iamcredentials.googleapis.com sts.googleapis.com
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc plott-telemetry \
  --location=global --workload-identity-pool=github \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping=google.subject=assertion.sub,attribute.repository_id=assertion.repository_id \
  --attribute-condition="assertion.repository_id == '$REPO_ID' && assertion.ref == 'refs/heads/main' && assertion.workflow_ref == '$REPO/.github/workflows/deploy.yml@refs/heads/main'"

gcloud iam service-accounts create github-deploy
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/$POOL/attribute.repository_id/$REPO_ID"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$SA" --role=roles/compute.osAdminLogin
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$SA" --role=roles/iap.tunnelResourceAccessor

gh variable set GCP_ZONE --repo "$REPO" --body us-central1-a
gh variable set GCP_SERVICE_ACCOUNT --repo "$REPO" --body "$SA"
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo "$REPO" --body "$POOL/providers/plott-telemetry"
gh variable set GCP_PROJECT_ID --repo "$REPO" --body "$PROJECT_ID"
```

The provider accepts only tokens issued to `deploy.yml` on this repository's `main` branch, so no other workflow, branch, or fork can impersonate the service account. It matches the numeric repository ID, which cannot be reused if the repository is deleted.

In a public repository, anyone can open a pull request, but none of it reaches the VM. Pull request runs never deploy, because the workflow requires a `push` event, and they cannot get a token, because of the condition above. Only accounts with write access can push to `main` or start the workflow by hand, so keep that list short and require two-factor authentication. Job logs are public. `deploy.sh` prints build, migration, and Compose output but no secrets, so never add commands that print `.env`. Set `GCP_PROJECT_ID` last, because it switches the workflow on. Then start **Actions → Deploy → Run workflow** on `main` and confirm the log ends with the `alembic current` output. A new IAM binding can take a few minutes to apply.

## 8. Schedule rollups and backups

1. In Cloudflare R2, create a private Standard bucket named `plott-telemetry-backups`. Add a lifecycle rule that deletes objects after 30 days, or your own retention period. Under **R2 → Manage API tokens** (`https://dash.cloudflare.com/?to=/:account/r2/api-tokens`), create a token with **Object Read & Write** on that bucket only and no IP filter, because the VM's IP is ephemeral. Save the Access Key ID, the Secret Access Key, and the S3 endpoint. `rclone` uses only these, not the token value.
2. Configure `rclone` on the VM. Paste the access key, the secret, and the endpoint at the three `read` prompts. A bucket-scoped token cannot list or create buckets, so `no_check_bucket` skips that check. Debian's `rclone` 1.60 verifies each upload with a versioned `HEAD` request that R2 rejects with `501 Not Implemented`, so `no_head` relies on the upload's own MD5 check instead. The final listing prints nothing for an empty bucket and fails if a value is wrong. [R2 with rclone](https://developers.cloudflare.com/r2/examples/rclone/)

   ```sh
   read -rs AK
   read -rs SK
   read -r EP
   rclone config create r2 s3 \
     provider Cloudflare \
     access_key_id "$AK" \
     secret_access_key "$SK" \
     endpoint "$EP" \
     acl private no_check_bucket true \
     no_head true > /dev/null
   unset AK SK EP
   rclone ls r2:plott-telemetry-backups
   ```

3. Write `backup-r2.sh` on your machine, copy it to `/opt/plott-telemetry/` with `gcloud compute scp` as in section 7, and run `chmod 700 /opt/plott-telemetry/backup-r2.sh` on the VM.

   ```sh
   #!/usr/bin/env bash
   set -euo pipefail
   cd /opt/plott-telemetry
   stamp="$(date -u +%Y-%m-%dT%H%M%SZ)"
   tmp="$(mktemp)"
   trap 'rm -f "$tmp"' EXIT
   docker compose exec -T postgres pg_dump -U postgres -d plott_telemetry --no-owner --no-acl | gzip -9 > "$tmp"
   rclone copyto "$tmp" "r2:plott-telemetry-backups/daily/plott_telemetry_${stamp}.sql.gz"
   ```

4. Install both jobs in your crontab on the VM. The rollup aggregates completed UTC days and months and purges raw events and batch records beyond the 365-day window. Nothing reports a failed cron job. Create two free checks on a dead man's switch such as [Healthchecks.io](https://healthchecks.io/), with cron schedules `0 2 * * *` and `0 3 * * *` in UTC and a one-hour grace time, and put each ping URL on its line, so a missed or failed run sends you an email. Long lines break when pasted into `crontab -e`, so save these two lines in a file on your machine, copy it to the VM with `gcloud compute scp`, and install it with `crontab FILE`.

   ```cron
   0 2 * * * cd /opt/plott-telemetry && docker compose exec -T api plott-telemetry rollup >> /var/tmp/plott-rollup.log 2>&1 && curl -fsS --retry 3 https://hc-ping.com/ROLLUP_UUID > /dev/null
   0 3 * * * /opt/plott-telemetry/backup-r2.sh >> /var/tmp/plott-backup.log 2>&1 && curl -fsS --retry 3 https://hc-ping.com/BACKUP_UUID > /dev/null
   ```

5. Run the rollup and the backup once by hand. The rollup prints JSON counts and must exit with `0`. Then restore the newest dump into a scratch database.

   ```sh
   cd /opt/plott-telemetry
   ./backup-r2.sh
   B=r2:plott-telemetry-backups/daily
   latest="$(rclone lsf "$B/" | sort | tail -n 1)"
   docker compose exec -T postgres \
     createdb -U postgres restore_check
   rclone cat "$B/$latest" | gunzip \
     | docker compose exec -T postgres \
     psql -U postgres -d restore_check -q \
     -v ON_ERROR_STOP=1
   docker compose exec -T postgres \
     dropdb -U postgres restore_check
   ```

## 9. Protect the API with Cloudflare

The tunnel encrypts traffic between Cloudflare and the VM, so the zone's SSL/TLS mode does not apply to this hostname. Do not change it for the whole zone.

1. Enable **Always Use HTTPS** under **SSL/TLS → Edge Certificates**.
2. Enable **Normalize incoming URLs** and **Normalize URLs to origin** under URL normalization so the edge rules and origin see the same normalized paths. In Cloudflare's **Security → WAF → Rate limiting rules**, use the rules for your plan below. On Business or an eligible Enterprise plan, create both rules with the Method field. Count by IP and use the **Block** action on every plan. Cloudflare uses the client IP at the edge for these counters. Keep request-level log exports that include client IPs or headers disabled. [Cloudflare URL normalization](https://developers.cloudflare.com/rules/normalization/settings/)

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

   Enter the expression with **Edit expression** and save it without switching back to the expression builder, which cannot represent `url_decode()` and discards the expression. The rule counts every method on the path. Only the API hostname serves `/v1/events` in this zone. The ingestion route returns `405` for methods other than `POST`. **Normalize URLs to origin** keeps the edge and origin paths aligned. Free has no second rule for login. Use the randomly generated admin token from section 2 for brute-force protection. Startup validation enforces a minimum of 32 characters.

   **Pro.** Add `http.host eq "telemetry.plott.dev" and` before the path condition in the Free expression and keep the same ingestion settings. Use the second rule for login. Copy the Business login expression and remove the Method condition. Count 5 requests per minute per IP and set a 5-minute block. The login rule also counts CORS preflight and sign-out requests to that path. [Cloudflare rate limiting availability](https://developers.cloudflare.com/waf/rate-limiting-rules/#availability)

3. Bypass caching for `telemetry.plott.dev` with a Cache Rule. Keep **Bot Fight Mode** off and add no challenge rules for this hostname, so CLI and agent requests can reach the API.
4. Under **Rules → Settings → Managed Transforms**, enable **Remove visitor IP headers** and keep **Add visitor location headers** off. It strips `CF-Connecting-IP` before requests reach the VM. Cloudflare's proxy re-adds `X-Forwarded-For` with the visitor IP after every rule phase, and no rule or Managed Transform can remove it, so do not add a Transform Rule for it. The API never reads, logs, or stores that header. The zone-level `CF-IPCountry` header also reaches the VM and is ignored. [Request header modification](https://developers.cloudflare.com/rules/transform/request-header-modification/)

## 10. Deploy the dashboard

The dashboard is a static site served by Cloudflare Workers Static Assets, configured in `web/wrangler.jsonc`. Its `single-page-application` fallback serves `index.html` for dashboard routes, and `web/public/_headers` sets the security headers. [Static Assets](https://developers.cloudflare.com/workers/static-assets/)

In **Workers & Pages → Create application**, import the GitHub repository. Give the GitHub app access to this repository only. Use these settings.

| Setting | Value |
| --- | --- |
| Project name | `plott-telemetry-web`, matching `name` in `web/wrangler.jsonc` |
| Build command | `pnpm build` |
| Deploy command | `npx wrangler deploy` |
| Path (advanced) | `/web` |
| Preview builds | Off |
| Build variable `NODE_VERSION` | `24` |
| Build variable `PNPM_VERSION` | `11.24.0`, matching `web/package.json` |
| Build variable `VITE_API_BASE_URL` | `https://telemetry.plott.dev` |

`workers_dev` and `preview_urls` are off in `web/wrangler.jsonc`, so `stats.plott.dev` is the only address. The dashboard cannot log in on `*.workers.dev` URLs anyway. After a successful build, attach `stats.plott.dev` under the Worker's **Settings → Domains & Routes → Add → Custom domain**. The dashboard and API must be served over HTTPS on the same site so the dashboard can send the API's `SameSite=Lax` session cookie. `*.workers.dev` URLs are cross-site and will not send that cookie to `telemetry.plott.dev`. Log in on the custom domain. The production dashboard origin must exactly match the origin in `CORS_ORIGINS`. [Workers custom domains](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/)

## 11. Verify before sending real traffic

- [ ] In the Google Cloud console, confirm the VM is an `e2-micro` in a Free Tier region on the **Standard** network tier, that **VPC network → IP addresses** lists no reserved static IPs, and that the only ingress rule on `plott-vpc` allows port `22` from `35.235.240.0/20`.
- [ ] Run `curl --fail-with-body https://telemetry.plott.dev/healthz` and confirm `{"status":"ok"}`.
- [ ] Send a test envelope with synthetic headers and confirm HTTP `204`. Do not add a `CF-Connecting-IP` header. Cloudflare rejects client-supplied values with `403` and error `1000`.

  ```sh
  curl --silent --show-error --write-out '%{http_code}\n' \
    -H 'Content-Type: application/json' \
    -H 'X-Forwarded-For: 203.0.113.42' \
    -H 'User-Agent: SecretTestAgent/9.9' \
    --data-binary @- https://telemetry.plott.dev/v1/events <<EOF
  {"schema":1,"installId":"$(openssl rand -hex 32)","sessionId":"$(openssl rand -hex 32)","context":{"plott":"1.0.0","node":"24.22","os":"linux","arch":"x64","ci":false},"events":[{"type":"session.start","surface":"cli"}]}
  EOF
  ```

- [ ] Run `docker compose logs --tail=200` in `/opt/plott-telemetry`. Confirm no log contains the synthetic IPs, the user agent, your actual IP, or the request body. Confirm the API logs the route template, method, status, and duration.
- [ ] Confirm unauthenticated requests to `/v1/stats/overview` and `/mcp` return `401`. Connect a client to `https://telemetry.plott.dev/mcp` with its Bearer token, list tools, and call `get_overview`.
- [ ] Log in at `https://stats.plott.dev`. Confirm the test event appears and that refreshing the dashboard preserves the session. Then erase the test install ID with section 13.
- [ ] Confirm `crontab -l` lists both jobs, both checks are green on the dead man's switch, and the restore in section 8 worked.

## 12. Move to a VPS later

The same stack runs on any Linux VPS with Docker. Keep the Cloudflare Tunnel there as well. It needs no origin firewall, origin certificate, or DNS change, because the hostname follows the tunnel token.

1. On the VPS, repeat sections 5 and 7 up to `deploy.sh`, copying `.env`, `compose.yaml`, `deploy.sh`, `backup-r2.sh`, and the `rclone` config from the VM. Start only PostgreSQL with `docker compose up -d --wait postgres`.
2. Delete the `GCP_PROJECT_ID` repository variable so the deploy workflow cannot restart the old stack. On the VM, stop ingestion with `docker compose stop cloudflared api` and run `./backup-r2.sh` to take a final dump. Clients get errors from Cloudflare until step 4. Events sent in that window are lost unless the client retries, so keep it short.
3. On the VPS, restore that dump into the empty database before any migration runs.

   ```sh
   rclone cat "r2:plott-telemetry-backups/daily/FINAL_DUMP.sql.gz" | gunzip \
     | docker compose exec -T postgres psql -U postgres -d plott_telemetry -v ON_ERROR_STOP=1 -q
   ```

4. Run `./deploy.sh` on the VPS. `cloudflared` connects with the same token, and Cloudflare routes traffic to the new connector. Repeat the checks in section 11 and add the cron jobs from section 8.
5. Delete the VM and its disk with `gcloud compute instances delete plott-telemetry --zone=us-central1-a`.

If you use a platform such as Coolify instead of plain Compose, restore the dump into its PostgreSQL before the first API deploy, because the deploy runs `alembic upgrade head` and creates the tables. Then point the tunnel route at the API's container name on that platform.

## 13. Handle install ID erasure requests

Use the install ID supplied by the requester. On the VM, open `psql` in the database container.

```sh
cd /opt/plott-telemetry
docker compose exec postgres psql -U postgres -d plott_telemetry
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

Each `DELETE` reports the rows it removed. The first one removes nothing for batches sent without `batchId`. `psql` runs a statement only at its `;`, so if the prompt shows `-#` after a bad paste, type `\r` to clear the buffer. Record completion without adding the install ID to application logs. Rollup tables contain aggregate counts without install IDs. Account for pre-deletion backups in your retention process and reapply erasures after a restoration before reopening access.

## 14. Remove forged telemetry

The ingestion endpoint is public, so anyone can send well-formed events that never happened. A single request can claim up to 200 events of 100,000 calls each. Rate limits bound how many requests arrive, not what each one claims.

Act while the affected days are still inside the 365-day raw window. Rollups for older days cannot be rebuilt. Open `psql` as in section 13 and look for install IDs with implausible volume.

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

Then run `docker compose exec -T api plott-telemetry rollup` in `/opt/plott-telemetry`. It rebuilds every completed day and month that has no rollup rows from the remaining raw events. If the forged events are spread over many install IDs, delete by `received_hour` range instead. Real events in that range are lost with them.

Rejected requests from tests or junk traffic inflate the rejection rate in **Ingest Health**. `ingest_rejections` keeps only a count per UTC hour and reason, with no IDs or payloads, and rollups do not read it. Look at the counts and delete the rows for the affected hours. Requests with an empty `events` list count as `invalid_envelope`.

```sql
SELECT received_hour, reason, count FROM ingest_rejections ORDER BY received_hour DESC LIMIT 20;
\prompt 'First affected UTC hour (YYYY-MM-DD HH:00): ' first_hour
\prompt 'Last affected UTC hour (YYYY-MM-DD HH:00): ' last_hour
DELETE FROM ingest_rejections
WHERE received_hour BETWEEN (:'first_hour' || '+00')::timestamptz AND (:'last_hour' || '+00')::timestamptz;
```
