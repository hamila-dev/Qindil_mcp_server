# Deploy Qindil

Don't deploy before the product's [member API](MEMBER-API.md) is ready. Production mode refuses to run on demo data.

## 1. Sign-in (WorkOS AuthKit)

1. Create an AuthKit environment.
2. Turn on client registration for MCP: Client ID Metadata Documents, and Dynamic Client Registration for older apps.
3. Add `https://<your-domain>/mcp` as a **Resource Indicator**. Tokens for any other address are refused.

## 2. Private files

```bash
cp .env.example .env
mkdir -p config/private
cp config/policy.example.yaml config/private/policy.yaml
python -c "import secrets; print(secrets.token_urlsafe(48))"   # for QINDIL_REF_SECRET
```

In `.env`, set:

| Variable | Value |
|---|---|
| `QINDIL_DOMAIN` | `mcp.example.com` |
| `QINDIL_LOG_JSON` | `true` |
| `QINDIL_AUTH_MODE` | `authkit` |
| `QINDIL_AUTHKIT_DOMAIN` | `https://your-app.authkit.app` |
| `QINDIL_BACKEND` | `http` |
| `QINDIL_BACKEND_URL` | the member API's address |
| `QINDIL_BACKEND_SERVICE_TOKEN` | Qindil's service token |
| `QINDIL_REF_SECRET` | the generated secret |

Put the real quotas, limits and local phone patterns in `config/private/policy.yaml`. The container runs as user 999, so that file must be readable by others (`chmod 644`). Git ignores both files.

## 3. Start

Point the domain's DNS at the machine and open ports 80 and 443.

```bash
docker compose --env-file .env -f deploy/compose.prod.yaml up -d --build
curl https://<your-domain>/health
curl https://<your-domain>/.well-known/oauth-protected-resource/mcp
```

If a setting is unsafe, the container stops and `docker compose -f deploy/compose.prod.yaml logs qindil` says which one.

On a hosting platform instead of your own machine, run the same image with the same variables, a managed Redis, and `/health` as the health check.

## Running it

- **More traffic:** add containers. They share their counters through Redis and keep nothing else.
- **Redis down:** calls are refused rather than left unlimited, and `/ready` answers `503`.
- **Something is being abused:** add the tool to `disabled_tools` or the app to `blocked_clients` in the policy, then restart.
- **Watch the audit lines** (`"event": "tool_call"`). Alert on many `permission_denied` or `internal_error` outcomes, and on one member with an unusually high `contacts_returned`.
- **Per-IP limits** are not part of Qindil. Add them in front, for example with Cloudflare.
- **Changing `QINDIL_REF_SECRET`** makes references in open conversations stop working. The AI only has to search again.
