# Member API contract

Qindil holds no member data. It calls these endpoints in the product's backend. The expected fields are defined in [`backend/base.py`](../src/qindil_mcp_server/backend/base.py), and [`test_member_api.py`](../tests/test_member_api.py) checks the calls.

## Rules for the backend

1. Accept requests only with Qindil's service token: `Authorization: Bearer <token>`.
2. Read the member from `X-Acting-Member`, and trust that header **only** together with the service token.
3. Return only that member's data. Enforce it in the database too, for example with PostgreSQL row-level security.
4. Answer `404` for anything that belongs to someone else, exactly as if it did not exist.

`X-Acting-Member` holds the value of the token claim named in `QINDIL_MEMBER_CLAIM`. By default that is `sub`, the sign-in provider's user id. Either map it to a member in the backend, or add the product's member id to the token and name that claim.

## Endpoints

| Method and path | Sends | Returns |
|---|---|---|
| `GET /me` | | `{plan}` |
| `GET /me/connected-apps/{client_id}` | | `{scopes, revoked}` |
| `GET /me/card` | | Card |
| `PATCH /me/card` | any of `title`, `bio`, `links` | Card |
| `GET /me/contacts` | `q`, `event_id`, `tag`, `limit` | list of Contact |
| `GET /me/contacts/{id}` | | Contact with details |
| `GET /me/connections` | `days`, `limit` | list of Contact, newest first |
| `POST /me/contacts/{id}/notes` | `{note, tags}` | Contact |
| `GET /me/events` | `q`, `limit` | list of Event, newest first |
| `GET /me/events/{id}` | | Event plus `contacts` |
| `POST /me/followups` | `{contact_id, message_hint, send_after_days}` | `{id, status}` |

**Card:** `title`, `bio`, `links`.

**Contact:** `id`, `name`, `title`, `company`, `tags`, `met_at_event_id`, `met_on` (`YYYY-MM-DD`), `followed_up`, `ai_opt_out`. With details, also `phone`, `email`, `address`, `bio`, `notes`.

**Event:** `id`, `name`, `date` (`YYYY-MM-DD`), `city`, `description`.

## Details that matter

- **Connected apps.** `client_id` can be a full URL, so it arrives percent-encoded. The first time an app connects, create its record with `profile:read`, `contacts:read` and `events:read`. Always return both fields: Qindil refuses the call if either is missing.
- **Opting out.** Set `ai_opt_out: true` for people who don't want to appear in other members' AI apps. Better still, leave them out of lists. Qindil hides them either way.
- **Follow-ups.** Never send one directly. Save it as `waiting_for_member_approval`, and send only after the member approves it.
- **Idempotency.** `POST /me/followups` carries an `Idempotency-Key`. The same key must return the same follow-up, not create a second one.
- **Errors.** Use `400` or `422` for values you reject. Qindil retries reads on `502`, `503`, `504` and network errors; it never retries writes.
