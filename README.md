<p align="center">
  <img src="qandil-avatar.png" alt="Qindil logo" width="100" />
</p>

<h1 align="center">Qindil</h1>

<p align="center">
  A public MCP server that lets members of a networking product use their own account from any AI app.
</p>

> *"Who did I meet at Startup Night, and who haven't I followed up with?"*
>
> Qindil lets an AI app answer that from the member's own contacts and events. It never shows another member's data, never shows a full phone number, and never sends a message without the member's approval.

The product itself is coming soon. This repo is the server, with fictional demo data so you can run it today.

## How a call works

```mermaid
flowchart LR
  app["AI app"] -->|"HTTPS + token"| check["Token check<br/>who is the member?"]
  app -.->|"signs in once"| login["Sign-in provider<br/>WorkOS AuthKit"]
  subgraph qindil["Qindil"]
    check --> limits["Rate limit"] --> grants["Permission for<br/>this member + this app"] --> quota["Monthly quota"] --> tool["Tool"] --> mask["Masking +<br/>encrypted references"] --> audit["Audit line"]
  end
  tool -->|"always as this member"| api["The product's<br/>member API"]
  limits --- redis[("Redis")]
  quota --- redis
```

Think of a hotel key card. Reception (sign-in) gives you a card that opens only your room. You choose which doors it opens, and you can cancel it at any time.

## Try it locally

You need [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn --factory qindil_mcp_server.main:create_app
```

The server runs at `http://localhost:8000/mcp` with two fictional members. Open it with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector
```

Choose **Streamable HTTP**, enter the address, and add the header `Authorization: Bearer dev-token-member-a`. With Docker, `docker compose up --build` starts the same thing with Redis.

## What an AI app can do

| Tool | Permission | On by default |
|---|---|:---:|
| `get_my_card` | `profile:read` | yes |
| `search_contacts`, `get_contact`, `list_recent_connections`, `draft_followup` | `contacts:read` | yes |
| `list_my_events`, `get_event` | `events:read` | yes |
| `add_contact_note` | `contacts:write` | no |
| `schedule_followup` | `followups:write` | no |
| `update_my_card` | `card:write` | no |

It also has three resources (`qindil://me/card`, `qindil://contacts/{ref}`, `qindil://events/{ref}`) and three prompts (`prepare_for_event`, `after_event_followups`, `weekly_networking_review`).

There is no tool to delete anything, export all contacts, or send a message.

## How members' data is protected

- **Identity comes only from the token.** No tool takes a member id.
- **Permissions are per member and per AI app.** Members change them, or disconnect an app, in the product.
- **Phone, email and address fields are always masked**, for example `+*** ** *** 456`. Lists leave them out completely.
- **Phone numbers, emails and private links inside notes and bios are hidden by pattern rules.** Rules can miss unusual formats, and they don't recognise names or street addresses written in a sentence.
- **The AI never sees real ids.** It gets encrypted references that work for one member only.
- **Contacts can opt out** of appearing in other members' AI apps.
- **Logs hold who, which app, which tool and the outcome**, never search words or notes.

## Configuration

Settings are environment variables, listed in [`.env.example`](.env.example). Quotas, limits, masking and kill switches are in a policy file; [`config/policy.example.yaml`](config/policy.example.yaml) shows the format with made-up numbers.

With `QINDIL_ENVIRONMENT=prod`, the server refuses to start with test sign-in, demo data, a missing secret, plain HTTP or the example policy.

- [Deploy it](docs/DEPLOY.md)
- [The member API the product must offer](docs/MEMBER-API.md)
- [Why it is built this way](docs/decisions/0001-main-choices.md)
- [Report a security problem](SECURITY.md)

## Development

```bash
uv run prek install          # git hooks, once
uv run ruff format . && uv run ruff check .
uv run ty check
uv run pytest
```

CI runs the same checks, plus a dependency audit, an image scan, secret scanning and CodeQL.

## License

[MIT](LICENSE)
