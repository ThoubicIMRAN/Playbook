# Snippet Hub

Shared, governed snippets for teams: **code**, **AI prompts**, **email templates** and **text**, with
`{{variable}}` fill-in, versioning, team and organisation sharing, an approval workflow and an audit log.

Inspired by the single-user [Snipo](https://github.com/MohamedElashri/snipo) idea. Snipo is AGPL-3.0 and
has no accounts or tenant isolation by design; this is a clean-room multi-user design and **contains no Snipo code**.

## What it does

| Feature | Detail |
|---|---|
| Content types | Code (syntax-highlighted), Prompt, Email (subject + body), Text |
| Templates | `{{customer_name}}` placeholders become fill-in fields; the rendered result is shown live |
| Sharing | **Private**, **Team**, or **Organisation** (org-wide needs admin approval) |
| Teams | Roles per team: viewer (read), editor (read/edit), owner (also manage members, delete) |
| Safety | Version history with restore, edit-conflict detection, soft delete, audit log |
| Accounts | Local accounts, scrypt hashes, per-user lockout, session expiry, deactivation takes effect immediately |

### Who can do what

| | Private | Team item | Org item (approved) | Org item (pending) |
|---|---|---|---|---|
| **View** | owner, admin | team members, owner, admin | everyone | owner, admin |
| **Edit** | owner, admin | team editors/owners, item owner, admin | item owner, admin | item owner, admin |
| **Delete** | owner, admin | item owner, team owner, admin | item owner, admin | item owner, admin |

Only admins approve org-wide content. A non-admin editing an org item sends it back to review (and hides it
until re-approved). Items you can't see look exactly like items that don't exist.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set HUB_ADMIN_PASSWORD (12+ characters)
streamlit run app.py
```

Log in as `admin` (or `HUB_ADMIN_USERNAME`). The admin account is created from the environment **only while the
database has no users**; there is deliberately no open "first-run setup" web page. Then create users and teams
in the app (**Users**, **Teams**).

### Docker

```bash
cp .env.example .env            # set HUB_ADMIN_PASSWORD
docker compose up --build -d    # http://localhost:8080
```

The database lives in the `hub-data` volume. `.env` is passed at runtime and never copied into the image.
The container runs as a non-root user and has a healthcheck. Put it behind HTTPS (reverse proxy) for real use.

## Configuration

All options are documented in [`.env.example`](.env.example). Invalid values stop startup with a clear message.

## Layout

```
app.py                  entry point
snippethub/
  policy.py             who may do what (pure functions, the single source of truth)
  assets.py             queries, versioning, approvals (SQL filter mirrors policy.py; a test enforces this)
  directory.py          users and teams
  auth.py, security.py  login, scrypt, per-user throttling
  audit.py              audit trail, written in the same transaction as each change
  templating.py         {{variable}} extraction and safe rendering
  models.py, config.py, db.py, errors.py, context.py
  ui/                   Streamlit pages (no business logic)
tests/                  unit + multi-user end-to-end tests
```

## Development

```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

## Known limitations (read before rolling out)

- **No SSO yet.** Local accounts only. Streamlit has built-in OIDC (`st.login`), the natural way to add Entra ID / Okta.
- **No secret scanning.** People paste API keys into snippets. Approved org content is visible to every employee.
- **Not load-tested.** SQLite (one writer) plus Streamlit suits small and mid-sized teams; plan a Postgres move for more.
- **Lockout is per username, in memory:** it resets on restart and isn't shared between replicas.
- **The audit log isn't tamper-proof** against someone with database access.
- **Backups:** copy the database with `sqlite3 hub.db ".backup hub-backup.db"`. There is no in-app export yet.
- **Deleted items are hidden, not purged**, and there is no UI to undelete them.
- **No API, browser or editor clients** (Snipo has these). User text is shown as plain text, never Markdown, by design.
- Two people editing the same item are protected by conflict detection (the second save is refused, not merged).
