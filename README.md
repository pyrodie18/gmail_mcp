# Gmail MCP

Private multi-account Gmail MCP server for Codex.

## Quick Start

1. Create a Google Cloud project, enable the Gmail API, and create a Web Application OAuth client.
2. Register `http://localhost:8080/admin/oauth/callback` or your LAN hostname equivalent as an authorized redirect URI.
3. Generate secrets:

```bash
python - <<'PY'
from cryptography.fernet import Fernet
import secrets
print("GMAIL_MCP_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
print("ADMIN_TOKEN=" + secrets.token_urlsafe(32))
print("MCP_BEARER_TOKEN=" + secrets.token_urlsafe(32))
PY
```

4. Start the server:

```bash
docker compose up --build
```

5. Add accounts through the admin OAuth flow:

```text
http://localhost:8080/admin/oauth/start?alias=personal&token=<ADMIN_TOKEN>
```

6. Connect Codex:

```bash
export MCP_BEARER_TOKEN="<same token>"
codex mcp add gmail --url http://localhost:8080/mcp --bearer-token-env-var MCP_BEARER_TOKEN
```

## Required Environment

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REDIRECT_URI`
- `GMAIL_MCP_ENCRYPTION_KEY`
- `ADMIN_TOKEN`
- `MCP_BEARER_TOKEN`

Optional:

- `DATABASE_URL`, default `sqlite:////data/gmail_mcp.sqlite3`
- `MCP_ALLOWED_HOSTS`, comma-separated, default `localhost,localhost:*,127.0.0.1,127.0.0.1:*`
- `MCP_ALLOWED_ORIGINS`, comma-separated, default empty
- `LOG_LEVEL`, default `INFO`

## Safety Model

Draft creation happens immediately. Sending mail, sending drafts, label changes, archive, mark read/unread, star/unstar, and trash create pending actions first. A caller must execute `gmail_pending_action_confirm` with the returned `pending_action_id` before Gmail state changes.
