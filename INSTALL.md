# Private Gmail MCP installation guide

This guide installs Gmail MCP as a private, always-on service on a Linux server
in your home network. It is written for a first-time installation and assumes
that the person following it has an existing Gmail MCP checkout, a Windows PC,
a home network using pfSense, and a domain whose DNS is hosted by Amazon
Route 53.

The result is one private HTTPS address:

```text
https://gmail-mcp.example.com/mcp
```

Windows Codex and Codex in the Linux development VM use that address directly.
The server is **not** opened to the Internet. Route 53 is used only to prove
domain control while obtaining a certificate. pfSense makes the name resolve to
the server's private LAN address.

An optional final section connects the same private service to ChatGPT through
OpenAI Secure MCP Tunnel. That tunnel is outbound-only; it also does not require
a port forward.

> **Do not begin by opening a port-forward on pfSense.** This installation does
> not need one.

## 1. What you are building

```text
Windows PC / Linux dev VM / browser
                |
                | HTTPS, on your LAN only
                v
  gmail-mcp.example.com (pfSense DNS override)
                |
                v
  Caddy on the physical Linux server, port 443
                |
                | private Docker network
                v
  Gmail MCP container, port 8080 (not published to the LAN)
                |
                v
            Gmail API

ChatGPT (optional) -> OpenAI Secure MCP Tunnel <- outbound HTTPS only
                                             |
                                             v
                                      Gmail MCP container
```

The components have narrow jobs:

- **Gmail MCP** stores encrypted Gmail refresh tokens and serves the MCP API.
- **Caddy** is the HTTPS front door. It obtains and renews the certificate, then
  forwards HTTPS traffic to Gmail MCP over Docker's private network.
- **Route 53** temporarily supplies DNS TXT records so a certificate authority
  can verify control of the domain. It does not expose the server.
- **pfSense DNS Resolver** sends local clients to the private server address
  instead of a public Internet address.

## 2. Assumptions and values to collect

This guide targets **Ubuntu Server 24.04 LTS** on the physical server. If that
server runs another Linux distribution, use its official Docker installation
instructions, then continue at [Prepare the server](#5-prepare-the-server).

Before starting, write down these values. Replace the examples throughout this
guide with your real values. Do not type the angle brackets.

| Name | Example | What it means |
| --- | --- | --- |
| `MCP_FQDN` | `gmail-mcp.example.com` | The private service name under your domain. |
| `MCP_LAN_IP` | `192.168.10.25` | Static LAN address of the physical Linux server. |
| `BASE_DOMAIN` | `example.com` | Route 53 hosted-zone domain containing the service name. |
| `ADMIN_EMAIL` | `you@example.com` | Address Caddy uses for certificate notices. |
| `REPOSITORY_URL` | `git@github.com:you/gmail_mcp.git` | Git URL of this repository. |

Choose a physical server that is normally powered on, has Docker support, and
has a static DHCP lease or a manually configured static LAN address. Do **not**
run this production service inside the development devcontainer.

## 3. Important security rules

Keep the following values secret. Anyone who has all of the database and the
encryption key can recover stored Gmail refresh tokens. Anyone who has the MCP
bearer token can call the MCP tools.

- Google OAuth client secret
- `GMAIL_MCP_ENCRYPTION_KEY`
- `ADMIN_TOKEN`
- `MCP_BEARER_TOKEN`
- Route 53 IAM access key and secret access key
- OpenAI tunnel runtime key, if the optional ChatGPT section is used

Never place these in Git, this repository, a Dockerfile, a screenshot, or a
chat message. This guide stores them in root-owned files under
`/etc/gmail-mcp/` on the physical server.

## 4. Verify the Route 53 domain first

1. Sign in to the AWS console.
2. Open **Route 53** then **Hosted zones**.
3. Select the hosted zone for `BASE_DOMAIN`, for example `example.com`.
4. Copy the **Hosted zone ID**. It looks similar to `Z0123456789ABCDEF`.
5. Confirm the domain registrar uses the Route 53 name servers shown in that
   hosted zone. If the registrar points elsewhere, DNS-01 certificate issuance
   will fail.

Do **not** create an A or AAAA record for `MCP_FQDN`. The service is private;
pfSense will supply the LAN address only to your local clients.

## 5. Prepare the server

SSH to the physical Linux server as an administrator-capable user. First update
the operating system and install basic tools:

```bash
sudo apt-get update
sudo apt-get upgrade -y
sudo apt-get install -y ca-certificates curl git
sudo reboot
```

Reconnect after the reboot.

### Install Docker Engine and Docker Compose

Run the following on Ubuntu 24.04. These commands install Docker from Docker's
official package repository.

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Create the Docker package source:

```bash
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<'EOF'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

Install and start Docker:

```bash
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
sudo docker compose version
```

The `hello-world` command must complete successfully. Leave Docker under `sudo`;
adding ordinary users to the `docker` group effectively grants root-level access.

### Clone the repository

Choose `/opt/gmail-mcp` as the deployment directory:

```bash
sudo install -d -m 0755 /opt/gmail-mcp
sudo git clone https://github.com/pyrodie18/gmail_mcp.git /opt/gmail-mcp
sudo chown -R root:root /opt/gmail-mcp
```

If the repository is private, configure the server's Git access before cloning.
Use a deploy key or a read-only machine credential; do not copy a personal key
from the Windows PC to the server.

## 6. Create the Route 53 certificate credential

Caddy needs permission only to create and remove temporary `_acme-challenge`
TXT records. It does **not** need full AWS access.

### Create the IAM policy

1. In AWS, open **IAM** then **Policies**.
2. Click **Create policy**.
3. Choose the **JSON** editor.
4. Paste the policy below.
5. Replace `HOSTED_ZONE_ID` with the Route 53 hosted-zone ID collected earlier.
6. Name the policy `gmail-mcp-caddy-route53` and create it.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListHostedZones",
      "Effect": "Allow",
      "Action": [
        "route53:ListHostedZonesByName",
        "route53:ListHostedZones"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ListRecordsInThisZone",
      "Effect": "Allow",
      "Action": "route53:ListResourceRecordSets",
      "Resource": "arn:aws:route53:::hostedzone/HOSTED_ZONE_ID"
    },
    {
      "Sid": "ReadChanges",
      "Effect": "Allow",
      "Action": "route53:GetChange",
      "Resource": "arn:aws:route53:::change/*"
    },
    {
      "Sid": "ManageOnlyAcmeTxtRecords",
      "Effect": "Allow",
      "Action": "route53:ChangeResourceRecordSets",
      "Resource": "arn:aws:route53:::hostedzone/HOSTED_ZONE_ID",
      "Condition": {
        "ForAllValues:StringEquals": {
          "route53:ChangeResourceRecordSetsRecordTypes": "TXT"
        },
        "ForAllValues:StringLike": {
          "route53:ChangeResourceRecordSetsNormalizedRecordNames": "_acme-challenge.*"
        }
      }
    }
  ]
}
```

### Create the IAM user and access key

1. In **IAM**, open **Users** and click **Create user**.
2. Name it `gmail-mcp-caddy-dns`.
3. Do not grant AWS console access.
4. Attach only the `gmail-mcp-caddy-route53` policy created above.
5. Open the new user, select **Security credentials**, then **Create access key**.
6. Choose **Application running outside AWS**.
7. Copy both the access key ID and secret access key now. AWS will not show the
   secret access key again.

The Caddy Route 53 module supports standard AWS environment variables and the
policy above limits it to ACME TXT records. See the module documentation if AWS
changes its console flow: <https://github.com/caddy-dns/route53>.

## 7. Configure pfSense split DNS

This makes `MCP_FQDN` resolve to the physical server's LAN address only inside
your home network.

1. Sign in to the pfSense web interface.
2. Go to **Services** > **DNS Resolver**.
3. Scroll to **Host Overrides** and click **Add**.
4. Fill in the fields:

   | Field | Value |
   | --- | --- |
   | Host | `gmail-mcp` |
   | Domain | `example.com` |
   | IP Address | `MCP_LAN_IP`, for example `192.168.10.25` |
   | Description | `Private Gmail MCP server` |

5. Click **Save**, then **Apply Changes**.
6. Ensure the Windows PC and Linux development VM use pfSense as their DNS
   resolver. If a client uses a public DNS resolver directly, it will not find
   this private name.

From Windows PowerShell, verify the result:

```powershell
Resolve-DnsName gmail-mcp.example.com
```

It must return the physical server's private address, not a public address.

## 8. Create the deployment configuration

All commands in this section run on the physical Linux server.

### Create protected secret directories

```bash
sudo install -d -m 0700 /etc/gmail-mcp
sudo install -d -m 0755 /opt/gmail-mcp/deploy/caddy
```

### Create the Caddy build file

Create `/opt/gmail-mcp/deploy/caddy/Dockerfile` with this content:

```dockerfile
FROM caddy:2-builder AS builder

RUN xcaddy build --with github.com/caddy-dns/route53@v1.6.0

FROM caddy:2

COPY --from=builder /usr/bin/caddy /usr/bin/caddy
```

The stock Caddy image does not include every DNS provider. This small build adds
only the Route 53 DNS module needed for certificate validation.

### Create the Caddy configuration

Create `/opt/gmail-mcp/deploy/caddy/Caddyfile`. Replace the example hostname
and email before saving.

```caddyfile
{
    email you@example.com
}

gmail-mcp.example.com {
    tls {
        dns route53
    }

    reverse_proxy gmail-mcp:8080
}
```

Do not add an access-log block. The current admin OAuth flow can use a token in
a query string, and routine access logs may capture query strings. Docker logs
will still contain Caddy startup and certificate errors.

### Create the production Compose file

Create `/opt/gmail-mcp/docker-compose.prod.yml` with this content:

```yaml
services:
  gmail-mcp:
    build: .
    restart: unless-stopped
    env_file:
      - /etc/gmail-mcp/gmail_mcp.env
    environment:
      HOST: 0.0.0.0
      PORT: "8080"
      DATABASE_URL: sqlite:////data/gmail_mcp.sqlite3
    expose:
      - "8080"
    volumes:
      - gmail_mcp_data:/data
    networks:
      - mcp_internal

  caddy:
    build:
      context: ./deploy/caddy
    restart: unless-stopped
    depends_on:
      gmail-mcp:
        condition: service_healthy
    env_file:
      - /etc/gmail-mcp/caddy-route53.env
    ports:
      - "${MCP_LAN_IP}:443:443/tcp"
    volumes:
      - caddy_data:/data
      - caddy_config:/config
      - ./deploy/caddy/Caddyfile:/etc/caddy/Caddyfile:ro
    networks:
      - mcp_internal

networks:
  mcp_internal:
    driver: bridge

volumes:
  gmail_mcp_data:
    name: gmail_mcp_data
  caddy_data:
    name: gmail_mcp_caddy_data
  caddy_config:
    name: gmail_mcp_caddy_config
```

There is intentionally no `ports:` entry for `gmail-mcp`. Docker makes it
available only to Caddy on the private `mcp_internal` network. Caddy is bound
only to the explicit LAN IP on port 443.

### Create the non-secret Compose settings file

Create `/etc/gmail-mcp/compose.env`:

```dotenv
MCP_LAN_IP=192.168.10.25
```

Set its permissions:

```bash
sudo chmod 0644 /etc/gmail-mcp/compose.env
sudo chown root:root /etc/gmail-mcp/compose.env
```

### Create the Caddy Route 53 secret file

Create `/etc/gmail-mcp/caddy-route53.env`:

```dotenv
AWS_ACCESS_KEY_ID=replace-with-the-route53-access-key-id
AWS_SECRET_ACCESS_KEY=replace-with-the-route53-secret-access-key
AWS_REGION=us-east-1
```

Set strict permissions:

```bash
sudo chmod 0600 /etc/gmail-mcp/caddy-route53.env
sudo chown root:root /etc/gmail-mcp/caddy-route53.env
```

Route 53 is a global service; `us-east-1` is the normal value for its AWS SDK
configuration.

## 9. Configure Google Cloud and Gmail OAuth

The service uses Google OAuth. It does not use a Gmail password or an API key.

### Create a Google Cloud project

1. Go to <https://console.cloud.google.com/> and sign in.
2. Use the project selector at the top of the page, then choose **New project**.
3. Name it `gmail-mcp-production` and create it.
4. Select the new project.

Keep development and production OAuth clients in separate Google projects.

### Enable the Gmail API

1. Open **APIs & Services** > **Library**.
2. Search for `Gmail API`.
3. Open it and click **Enable**.

### Configure the OAuth consent screen

Google's labels change occasionally; look for **Google Auth platform** or
**OAuth consent screen** under **APIs & Services**.

1. Choose **External** for personal Gmail accounts. Choose **Internal** only if
   every account belongs to the same Google Workspace organization and the
   project is owned by that organization.
2. Enter a recognizable app name such as `Private Gmail MCP`.
3. Enter your support email and developer contact email.
4. Add `example.com` as an authorized domain if Google asks for it.
5. Under data access/scopes, add exactly:

   ```text
   https://www.googleapis.com/auth/gmail.modify
   https://www.googleapis.com/auth/gmail.compose
   https://www.googleapis.com/auth/gmail.send
   ```

6. Save the configuration.

For a personal app used by fewer than 100 people, Google permits use without
OAuth verification, but users must accept the unverified-app warning. If the
app remains in **Testing**, Gmail refresh tokens expire after seven days. For a
personal deployment, set the audience to **In production** after the service is
working and accept the warning for your own accounts. Read Google's current
guidance before changing this status:

- <https://support.google.com/cloud/answer/13464323>
- <https://support.google.com/cloud/answer/15549945>

Do not submit this private service for public distribution or invite unrelated
users without revisiting Google's restricted-scope verification requirements.

### Create the OAuth web client

1. Open **Google Auth platform** > **Clients** or **APIs & Services** >
   **Credentials**.
2. Click **Create client** / **Create credentials** > **OAuth client ID**.
3. Choose **Web application**.
4. Name it `gmail-mcp-home`.
5. Under **Authorized redirect URIs**, add this exact value:

   ```text
   https://gmail-mcp.example.com/admin/oauth/callback
   ```

6. Do not add an Authorized JavaScript origin.
7. Create the client.
8. Copy the client ID and client secret.

The redirect URI must match the value in the service configuration character for
character, including `https`, hostname, path, and trailing slash behavior.

## 10. Generate and save Gmail MCP secrets

Generate the encryption key and both random tokens inside the development
devcontainer, where the project's `cryptography` dependency is already present:

```bash
python3 - <<'PY'
from cryptography.fernet import Fernet
import secrets

print("GMAIL_MCP_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
print("ADMIN_TOKEN=" + secrets.token_urlsafe(32))
print("MCP_BEARER_TOKEN=" + secrets.token_urlsafe(32))
PY
```

Copy the three resulting lines through a secure method. Do not save terminal
output in a shared note or commit it.

On the physical server, create `/etc/gmail-mcp/gmail_mcp.env` using `sudo nano`
or another root-owned editor. Replace every example value.

```dotenv
GOOGLE_CLIENT_ID=replace-with-google-client-id
GOOGLE_CLIENT_SECRET=replace-with-google-client-secret
GOOGLE_REDIRECT_URI=https://gmail-mcp.example.com/admin/oauth/callback
GMAIL_MCP_ENCRYPTION_KEY=replace-with-generated-fernet-key
ADMIN_TOKEN=replace-with-generated-admin-token
MCP_BEARER_TOKEN=replace-with-generated-mcp-bearer-token
MCP_ALLOWED_HOSTS=gmail-mcp.example.com,gmail-mcp.example.com:443,gmail-mcp,gmail-mcp:8080
MCP_ALLOWED_ORIGINS=
LOG_LEVEL=INFO
```

Secure it:

```bash
sudo chmod 0600 /etc/gmail-mcp/gmail_mcp.env
sudo chown root:root /etc/gmail-mcp/gmail_mcp.env
```

## 11. Start the private service

From the physical server:

```bash
cd /opt/gmail-mcp
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml build
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml up -d
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml ps
```

The first Caddy build downloads the Caddy Route 53 module and can take a few
minutes. Both containers should eventually show as running; Gmail MCP should
also show healthy.

Inspect logs if either container fails:

```bash
cd /opt/gmail-mcp
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml logs --tail=100 gmail-mcp
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml logs --tail=100 caddy
```

The Caddy log should show successful certificate issuance. If it reports a
Route 53 authorization error, recheck the hosted-zone ID in the IAM policy and
the two values in `caddy-route53.env`.

### Test the HTTPS endpoint

From the Windows PC or the Linux development VM:

```powershell
curl.exe https://gmail-mcp.example.com/health
```

Expected response:

```json
{"status":"ok"}
```

Then test that the MCP endpoint rejects a request without its bearer token:

```powershell
curl.exe -i https://gmail-mcp.example.com/mcp
```

Expected result: HTTP `401 Unauthorized`.

If `Resolve-DnsName` works but HTTPS does not, confirm that the server is using
the `MCP_LAN_IP` set in `compose.env` and that local network/VLAN rules permit
TCP 443 to that address. There should be no listener on LAN port 8080.

## 12. Authorize Gmail accounts

Use a browser on the Windows PC while connected to the home network.

1. Open this URL, replacing the alias and token:

   ```text
   https://gmail-mcp.example.com/admin/oauth/start?alias=personal&token=ADMIN_TOKEN
   ```

2. Sign in to the Gmail account to connect.
3. Review the consent screen and approve it.
4. Google returns the browser to the service and it should display a successful
   account-connected message.
5. Repeat with a different alias for each additional Gmail account, for example
   `work`.

The current admin endpoint accepts the token in the query string. Use this only
on the private HTTPS LAN endpoint, do not send the URL to anyone, and clear the
browser history entry after onboarding. Rotate `ADMIN_TOKEN` after the final
account has been authorized if desired; it does not affect existing Gmail
tokens or the MCP bearer token.

To list accounts without placing the admin token in a URL, run this from a
trusted machine:

```bash
curl -H "Authorization: Bearer ADMIN_TOKEN" https://gmail-mcp.example.com/admin/accounts
```

## 13. Connect Codex on Windows and in the devcontainer

Both clients use the same HTTPS URL and the same MCP bearer token.

### Windows PowerShell

Set the token only for the current PowerShell window:

```powershell
$env:MCP_BEARER_TOKEN = "paste-the-mcp-bearer-token-here"
codex mcp add gmail --url https://gmail-mcp.example.com/mcp --bearer-token-env-var MCP_BEARER_TOKEN
```

Do not use `setx`; it writes the token persistently into the Windows user
environment. Close the PowerShell window to remove this temporary variable.

### Linux development VM or devcontainer

Use the equivalent shell environment variable, then add the same server:

```bash
export MCP_BEARER_TOKEN='paste-the-mcp-bearer-token-here'
codex mcp add gmail --url https://gmail-mcp.example.com/mcp --bearer-token-env-var MCP_BEARER_TOKEN
```

Do not source `/etc/gmail-mcp/gmail_mcp.env` into an interactive shell. That
file belongs only on the physical production server and contains unrelated
secrets.

Test a read-only action first, such as listing configured Gmail accounts or
searching for a known message. Test draft creation and sending only after read
operations work as expected.

## 14. Optional: connect ChatGPT without exposing the server

This section is optional. Complete the previous sections first.

OpenAI Secure MCP Tunnel lets a private server make an **outbound** HTTPS
connection to OpenAI. ChatGPT sends work through that tunnel; pfSense receives
no new inbound port-forward. Official OpenAI documentation:

<https://developers.openai.com/api/docs/guides/secure-mcp-tunnels>

### Check availability before changing the server

1. Open <https://platform.openai.com/settings/organization/tunnels>.
2. Confirm your Platform organization shows tunnel settings and you have
   **Tunnels Read + Use**. Creating or editing a tunnel also needs
   **Tunnels Read + Manage**.
3. Open <https://chatgpt.com/#settings/Connectors> and confirm that you can use
   developer-mode connectors.

If either capability is unavailable to your account, stop here. Do not expose
the home server publicly as a substitute.

### Create the OpenAI tunnel

1. In Platform **Tunnels**, create a new tunnel.
2. Associate it with the Platform organization and the ChatGPT workspace that
   will use it.
3. Copy its `tunnel_...` ID.
4. Create a **runtime** API key at
   <https://platform.openai.com/settings/organization/api-keys>.
5. Do not use an OpenAI admin key for the running tunnel client.

### Add the tunnel Compose file

Create `/opt/gmail-mcp/docker-compose.tunnel.yml`:

```yaml
services:
  tunnel-client:
    image: ${TUNNEL_CLIENT_IMAGE}
    restart: unless-stopped
    depends_on:
      gmail-mcp:
        condition: service_healthy
    env_file:
      - /etc/gmail-mcp/openai-tunnel.env
    command:
      - run
      - --mcp.server-url
      - http://gmail-mcp:8080/mcp
      - --mcp.extra-headers
      - "Authorization: env:MCP_TUNNEL_AUTHORIZATION"
      - --mcp.discovery-extra-headers
      - "Authorization: env:MCP_TUNNEL_AUTHORIZATION"
      - --mcp.startup-wait-timeout
      - 60s
    networks:
      - mcp_internal
```

The static headers let `tunnel-client` authenticate to the existing private MCP
endpoint with its normal bearer token. They are sent only to the configured MCP
server, not to the OpenAI control plane. This behavior is documented in the
tunnel-client configuration reference:

<https://github.com/openai/tunnel-client/blob/master/docs/configuration.md>

The `gmail-mcp` and `gmail-mcp:8080` values in `MCP_ALLOWED_HOSTS` are required
because this one internal request uses Docker's private service name instead of
the public-facing LAN hostname. They do not make that name reachable outside the
private Docker network.

### Add the tunnel image setting

Edit `/etc/gmail-mcp/compose.env` and add the current stable tunnel-client
image from the Platform tunnel download page. For a first installation, this is
acceptable:

```dotenv
MCP_LAN_IP=192.168.10.25
TUNNEL_CLIENT_IMAGE=ghcr.io/openai/tunnel-client:latest
```

After the tunnel works, replace `latest` with the exact release tag or image
digest you tested. Pinning prevents an unreviewed image update from changing
your production connection.

### Create the tunnel secret file

Create `/etc/gmail-mcp/openai-tunnel.env`:

```dotenv
CONTROL_PLANE_TUNNEL_ID=tunnel_replace_with_your_tunnel_id
CONTROL_PLANE_API_KEY=replace-with-openai-runtime-api-key
MCP_TUNNEL_AUTHORIZATION=Bearer paste-the-same-value-as-MCP_BEARER_TOKEN
```

The final line must be the word `Bearer`, one space, and the exact
`MCP_BEARER_TOKEN` value from `gmail_mcp.env`.

Secure the file:

```bash
sudo chmod 0600 /etc/gmail-mcp/openai-tunnel.env
sudo chown root:root /etc/gmail-mcp/openai-tunnel.env
```

Start the added service:

```bash
cd /opt/gmail-mcp
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml -f docker-compose.tunnel.yml up -d
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml -f docker-compose.tunnel.yml logs --tail=100 tunnel-client
```

The physical server needs outbound TCP 443 access to `api.openai.com`. No
inbound tunnel port is required.

### Add the private ChatGPT connector

1. Go to <https://chatgpt.com/#settings/Connectors>.
2. Create a developer-mode app using the plus button.
3. Choose **Tunnel** as the connection type.
4. Select the tunnel created above, or paste its tunnel ID.
5. Connect it only to your own workspace.
6. Start by enabling read-only Gmail tools. Test searches and message reads
   before allowing draft, send, or mailbox-modification tools.

Keep the `tunnel-client` container running. If it stops, ChatGPT cannot reach
the private MCP server. Diagnose it with the Compose logs above; the client also
provides `/healthz`, `/readyz`, and a local admin UI inside its container.

## 15. Backups and updates

### Back up the database and encryption key

The named Docker volume `gmail_mcp_data` contains the SQLite database. The
database holds encrypted refresh tokens; back it up, but protect it carefully.

Create a local backup directory:

```bash
sudo install -d -m 0700 /var/backups/gmail-mcp
```

Create `/usr/local/sbin/backup-gmail-mcp`:

```bash
#!/usr/bin/env bash
set -euo pipefail

backup_dir=/var/backups/gmail-mcp
timestamp=$(date -u +%Y%m%dT%H%M%SZ)

docker run --rm \
  -v gmail_mcp_data:/source:ro \
  -v "${backup_dir}":/backup \
  -e BACKUP_FILE="/backup/gmail_mcp_${timestamp}.sqlite3" \
  python:3.12-slim \
  python -c '
import os
import sqlite3

source = sqlite3.connect("file:/source/gmail_mcp.sqlite3?mode=ro", uri=True)
destination = sqlite3.connect(os.environ["BACKUP_FILE"])
with destination:
    source.backup(destination)
destination.close()
source.close()
'

gzip "${backup_dir}/gmail_mcp_${timestamp}.sqlite3"
find "${backup_dir}" -type f -name 'gmail_mcp_*.sqlite3.gz' -mtime +30 -delete
```

Secure and test the script:

```bash
sudo chmod 0700 /usr/local/sbin/backup-gmail-mcp
sudo /usr/local/sbin/backup-gmail-mcp
sudo ls -l /var/backups/gmail-mcp
```

Schedule it daily at 03:15:

```bash
sudo crontab -e
```

Add this line:

```cron
15 3 * * * /usr/local/sbin/backup-gmail-mcp
```

Also store a protected copy of `/etc/gmail-mcp/gmail_mcp.env` outside this
server. Without `GMAIL_MCP_ENCRYPTION_KEY`, a database restore cannot decrypt
the stored refresh tokens. Do not store the database and this secret file
together in an unencrypted cloud folder.

### Apply application updates

For a normal update window:

```bash
cd /opt/gmail-mcp
sudo git pull --ff-only
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml build
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml up -d
sudo docker compose --env-file /etc/gmail-mcp/compose.env -f docker-compose.prod.yml ps
```

If the optional tunnel is installed, add `-f docker-compose.tunnel.yml` to the
last two Compose commands as well.

Before updating production, run the repository's normal checks in the
development environment:

```bash
uv lock --check
uv run --frozen pytest
uv run --frozen flake8 src tests
```

## 16. Troubleshooting checklist

| Symptom | Check |
| --- | --- |
| Certificate issuance fails | Route 53 is authoritative for the domain; IAM policy uses the correct hosted-zone ID; AWS keys are correct; server can reach the Internet. |
| Name does not resolve to LAN IP | The client uses pfSense for DNS; pfSense host override uses the correct host, domain, and IP; DNS cache was cleared. |
| HTTPS works but `/mcp` returns 401 | This is expected without the MCP bearer token. Check the Codex environment variable. |
| Google says `redirect_uri_mismatch` | The Google OAuth client and `GOOGLE_REDIRECT_URI` must be exactly `https://MCP_FQDN/admin/oauth/callback`. |
| Gmail reconnect is required weekly | The Google OAuth consent screen is still in Testing. Review the personal-use production guidance in [Configure the OAuth consent screen](#configure-the-oauth-consent-screen). |
| Port 8080 is reachable from another machine | Stop the stack and inspect `docker-compose.prod.yml`; `gmail-mcp` must have `expose`, not `ports`. |
| ChatGPT tunnel cannot find tools | Check tunnel/workspace association, `Tunnels Read + Use`, outbound TCP 443 to OpenAI, and `tunnel-client` logs. |

## 17. Final verification

Do not consider the installation complete until all of these are true:

- [ ] `https://MCP_FQDN/health` returns `{"status":"ok"}` from Windows and the development VM.
- [ ] `https://MCP_FQDN/mcp` returns 401 without a bearer token.
- [ ] Windows Codex can use a read-only Gmail tool.
- [ ] Devcontainer Codex can use a read-only Gmail tool.
- [ ] A Gmail account has completed OAuth successfully.
- [ ] Docker restarts the service after a reboot of the physical server.
- [ ] A database backup exists and the encryption key has a separate protected backup.
- [ ] No pfSense WAN port-forward exists for this service.
- [ ] If enabled, the ChatGPT tunnel works while the home server remains
      unreachable from the public Internet.
