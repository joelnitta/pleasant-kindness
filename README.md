# Pleasant Kindness - Django App

A simple Django app with "Hello World" homepage.

This project now includes a Django built-in login system with:

- Login and logout
- Signup via django-allauth
- Password reset flow
- Members-only page
- Staff-only page

## Setup

1. Clone this repo
2. Create a virtual environment: `python -m venv .venv`
3. Activate it: `source .venv/bin/activate` (or `.venv\Scripts\activate` on
	Windows)
4. Install dependencies: pip install -r requirements.txt
5. Run locally: `./serve.sh`

## First-time Database Setup

Run these commands once after installing dependencies:

```bash
export DEBUG=1
python manage.py migrate
python manage.py createsuperuser
```

This creates the auth tables and an admin account.

`DEBUG=1` selects development settings. Without it the app uses production
settings and refuses to start unless `SECRET_KEY` is set. `./serve.sh` sets it
for you, but any `python manage.py ...` command you run yourself needs it.

## Tests

```bash
DEBUG=1 python manage.py test
```

GitHub Actions runs the tests on every pull request.

## Local Preview

Use `serve.sh` to preview the site before pushing:

```bash
./serve.sh
```

Then open http://127.0.0.1:8000 in your browser. The server watches
for file changes, so edits to `myapp/content/*.md` are reflected
immediately on refresh — no restart needed.

`serve.sh` clears the Postgres environment variables. In that mode, the app
uses local SQLite (`db.sqlite3`), which is easiest for beginners.

It has no effect on Railway, which uses the `Procfile` and its own Postgres
credentials.

## Login URLs

- Login: `http://127.0.0.1:8000/accounts/login/`
- Signup: `http://127.0.0.1:8000/accounts/signup/`
- Logout: submit the "Log out" button in the top navigation
- Password reset: `http://127.0.0.1:8000/accounts/password_reset/`
- Members page (login required): `http://127.0.0.1:8000/members/`
- Staff page (staff users only): `http://127.0.0.1:8000/staff/`
- Admin: `http://127.0.0.1:8000/admin/`

## Member-Only Signup Rule

Signup is restricted to approved member emails (case-insensitive).

Email lookup order:

1. `MEMBER_EMAIL_WHITELIST` environment variable
2. Local `ppg_members.csv` file (development fallback)

This allows production to keep member data out of git while preserving a simple
local workflow.

## Beginner Local Login Test

Use this checklist to test everything locally.

1. Start the server:

	```bash
	./serve.sh
	```

2. In your browser, open `/accounts/login/` and confirm the login form loads.

3. Log in with your superuser account and check:
	- You can open `/members/`
	- You can open `/staff/`
	- You can open `/admin/`

4. Log out with the top nav button and confirm `/members/` redirects to login.

5. Test password reset:
	- Open `/accounts/password_reset/`
	- Enter the email of an existing user
	- Submit and check terminal output for the reset URL
	- Open that URL and set a new password
	- Log in with the new password

6. Test signup restriction:
	- Open `/accounts/signup/`
	- Try signing up with an email that is not in `ppg_members.csv` (should fail)
	- Try signing up with an email that is in `ppg_members.csv` (should succeed)

For a full beginner guide with troubleshooting, see
`docs/local-testing.md`.

## Deploy to Railway

1. Push this repo to GitHub
2. Connect it to Railway
3. Set the variables below
4. Railway will automatically deploy!

The app will be available at your Railway domain.

`start.sh` runs on each deploy. It applies database migrations, collects static
files and starts the web server.

### Required Railway Variables

| Variable | Value |
|---|---|
| `SECRET_KEY` | A private random value (see below) |
| `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGHOST`, `PGPORT` | References to the Postgres service, e.g. `${{Postgres.PGPASSWORD}}` |
| `ALLOWED_HOSTS` | Any custom domains, comma-separated. The Railway domain is allowed automatically through `RAILWAY_PUBLIC_DOMAIN` |

Generate a `SECRET_KEY` with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Never set `DEBUG` on Railway. Set the health check path to `/health/`.

### Email

Verification and password reset emails are sent through
[Resend](https://resend.com). Until this is set up, emails are only printed to
the deploy log, so members cannot finish signing up.

1. In Resend, add a subdomain of a domain you own (e.g. `ppg.example.org`) and
   create the DNS records it lists. Wait until it shows as verified.
2. Create an API key with **sending access** only.
3. Set these Railway variables and redeploy:

   | Variable | Value |
   |---|---|
   | `RESEND_API_KEY` | The API key |
   | `DEFAULT_FROM_EMAIL` | e.g. `PPG Members Portal <noreply@ppg.example.org>` |

4. Send a test message from the Railway console:

   ```bash
   /app/.venv/bin/python manage.py sendtestemail you@example.org
   ```

Resend's free plan allows 100 emails a day, so invite members in batches.

### Railway Login Fix

If login POSTs fail with a CSRF origin error on Railway, set one of these
environment variables in the Railway service settings:

```bash
CSRF_TRUSTED_ORIGINS=https://your-app.up.railway.app
```

Or, if you prefer, set:

```bash
RAILWAY_PUBLIC_DOMAIN=your-app.up.railway.app
```

The app reads either value and adds the deployed HTTPS origin to Django's CSRF
trusted origins list.

### Railway Member Data (No Git Commit)

Set this Railway variable with approved emails:

```bash
MEMBER_EMAIL_WHITELIST=email1@example.org,email2@example.org
```

You can also separate emails with semicolons or new lines.

Optional helper to generate the value from a local `ppg_members.csv`:

```bash
python -c "import csv;print(','.join(sorted({r['email'].strip().lower() for r in csv.DictReader(open('ppg_members.csv', encoding='utf-8-sig')) if r.get('email') and r['email'].strip()})))"
```

After setting the variable, redeploy Railway.
