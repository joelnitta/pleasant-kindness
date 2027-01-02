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
- Settings page (active members only): `http://127.0.0.1:8000/settings/`
- Staff page (staff users only): `http://127.0.0.1:8000/staff/`
- Admin: `http://127.0.0.1:8000/admin/`

## Member-Only Signup Rule

Only active people in the member list can sign up. Members are stored in the
database, and one member can have several email addresses but only one account.
An account is linked to its member when the member verifies their email.

To add or update members, log in as staff and open **Staff → Import members**.
Upload a CSV file with these columns:

| Column | Required |
|---|---|
| `first_name`, `last_name`, `email` | Yes |
| `institution`, `country`, `orcid` | No |
| `other_emails` (separated by semicolons) | No |

You see a preview before anything is saved. Importing never removes people or
addresses, and never replaces the ORCID iD, institution or country of members who
have edited their own details under **Settings**. To end someone's access, untick **active** for them in the admin.

When a member changes their email address, everyone with permission to change
members gets an email, so that the ourppg Google Group can be updated too.

Members add their ORCID iD and GitHub username by connecting the accounts, so that
they can't be mistyped. See [Connected accounts](#connected-accounts).

Member data is personal data: never commit it to git.

## Voting

Staff with permission to add and change ballots (superusers have it) manage
them under **Staff → Manage ballots**:

1. **Create a draft** for a month of submissions. It lists the open GitHub
   issues labelled `taxonomic proposal` from that month. Discussion and
   voting take place together during the following month, from its first to its
   last day in UTC. For example, December's proposals are voted on in January.
2. **Edit** the number, dates or proposals if needed, then **publish**. Copy
   the announcement email from the same page.
3. After voting ends, **finalize** the ballot. This counts the votes, shows the
   result to members and provides text for the results email and GitHub.

A proposal passes with at least 2/3 of the Yes and No votes; abstentions are
not counted. Use a **test ballot** to practise, either with a month's real
proposals (tick "Test only") or with made-up ones. It has no number, can be
closed early and can be deleted.

Nobody, including staff, can see individual votes on the site. They are linked
to members in the database so that people can change them, so keep database
access limited.

### Ballots held with Google Forms

Members can see the results of earlier ballots, and their own votes, once staff
have uploaded the voting record under **Staff → Manage ballots → Import votes**.

- The Yes and No counts are the ones posted on GitHub, stored in
  `voting/data/past_ballots.json`. They can differ slightly from the record. To add
  a later Google Forms ballot, add it there first.
- The record is a CSV file with the columns `ballot_number`, `proposal`, `name`,
  `email`, `vote` and `timestamp`. Abstentions are counted from it, because they
  were not posted. It holds personal data: never commit it to git.
- Votes are linked to members by email address. The page lists addresses that match
  nobody. In the file, replace them with the members' current addresses, and import it
  again.

GitHub limits anonymous requests. If creating a draft often fails, set
`GITHUB_TOKEN` to a token with no permissions (public read access is enough).

## Unchecked names

Members can see all genera, and which names in Rhakhis still need a curator's
decision, under **All genera**. Curators who connect their ORCID account see their
own genera under **My genera**. The data is a copy, updated by these commands:

```bash
python manage.py update_names     # names and genera, from GitHub
python manage.py update_curators  # curators, from Rhakhis
python manage.py update_requests  # taxonomic requests, from GitHub
python manage.py update_activity  # leaderboard, from Rhakhis
```

- `update_names` reads `data/ppg.csv` in
  [pteridogroup/ppg](https://github.com/pteridogroup/ppg).
- `update_curators` needs the genera, so run it second. It sends one read-only
  query to Rhakhis. If Rhakhis refuses, don't work around it, but ask the Rhakhis
  team.
- `update_requests` needs the curators too. See
  [Taxonomic requests](#taxonomic-requests).
- `update_activity` needs the curators, so run it last. It asks Rhakhis for the
  number of names each person edited, and for the last editor of names that are no
  longer unchecked (at most 300 names per run, 20 per query).

On Railway, `daily.sh` runs all of them every day (see
[docs/backups.md](docs/backups.md)).
If a download fails or looks wrong, the command stops and the old data stays.

The overview shows the curators closest to each genus: those of the genus itself
or, if there are none, of its family and so on up to its order. The page of
each genus lists all its curators.

People who can edit a whole class or phylum in Rhakhis are PPG administrators.
They are never listed as curators, even if they are also assigned something
smaller, but **My genera** shows them everything they can edit.

### Curators

**Curators** lists everyone who curates something below class level. Members can
search it by taxon, open a curator to see their contact details, and select
several to start an email in their own email program. The details come from the
active member with the same ORCID iD, and only members can see them.

### Leaderboard

The **leaderboard** ranks curators by the unchecked names they resolved and the
names they edited in the last 12 months. Administrators are not ranked, because
their bulk edits would hide everyone else. Resolved names are counted from the
first time that `update_names` ran after this was added.

Curators can leave the leaderboard under **Settings → Leaderboard**. The names
they resolved still count in the totals.

## Curator applications

Members apply under **Members → Become a curator**. Staff who can change curator
applications (superusers can) get an email for each new one, and review them under
**Staff → Review curator applications**:

1. **Accept** or **decline** it. You can undo this.
2. If you accepted it, add the person as a curator of each taxon in Rhakhis. The
   site cannot do this for you.
3. Send the applicant the message shown. The site does not email applicants.

After the next daily update, an accepted application moves to **Done** by itself
once the person can edit all of the taxa in Rhakhis.

## Taxonomic requests

Requests to change species and below are issues in
[pteridogroup/ppg](https://github.com/pteridogroup/ppg) with the label
`taxonomic request`. Once a day, `update_requests` reads the open ones and works
out which genera they are about:

- the genus where each name is placed now, from its WFO ID
- any genus in the title, such as the one that a name should move to
- if a WFO ID is missing or unknown, the genera in "Name of taxon"

Staff who can change taxonomic requests (superusers can) see new ones on
**Home**, and choose under **Staff → Manage requests** which of the closest
curators to email. **Nobody is emailed until they press Send email.** Each
curator gets their own email, at most once per request, and replies go to the
person who sent it.

A curator can be emailed if an active member has the same ORCID iD. To also tell
staff about new requests by email, give the service that runs `daily.sh` the
optional variables in [docs/backups.md](docs/backups.md).

## Beginner Local Login Test

Use this checklist to test everything locally.

1. Start the server:

	```bash
	./serve.sh
	```

2. In your browser, open `/accounts/login/` and confirm the login form loads.

3. Log in at `/admin/` with your superuser account and check:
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
	- Import a small CSV file at `/staff/members/import/`
	- Try signing up with an email that is not in it (should fail)
	- Try signing up with an email that is in it, and open the confirmation link
	  printed in the terminal (should succeed and open `/members/`)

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

### Connected accounts

Members can connect ORCID and GitHub under **Settings**. This is the only way for
them to add an ORCID iD or GitHub username, so without the variables below they
can't add one or apply to be a curator. It is not a way to log in, and the site
keeps no access to their accounts.

- Disconnecting removes the ID. Imports never replace a verified ID. If staff change
  it in the admin, it is no longer verified.
- ORCID iDs from an import, and IDs entered by staff in the admin, are shown as not
  verified until the member connects the account.
- If another member had the same ID without verifying it, it is removed there and
  staff who can change members get an email.
- Applying to be a curator needs a connected ORCID account.

**ORCID:** log in at [orcid.org](https://orcid.org), then select your name →
**Developer tools**. The credentials are free for non-commercial use, belong to one
person and can't be transferred. Each person can have only one set.
([Terms](https://info.orcid.org/public-client-terms-of-service/))

**GitHub:** in the `pteridogroup` organization, go to **Settings → Developer
settings → OAuth apps → New OAuth app**.

| Service | Redirect or callback address | Railway variables |
|---|---|---|
| ORCID | `https://your-site/settings/connect/orcid/callback/` | `ORCID_CLIENT_ID`, `ORCID_CLIENT_SECRET` |
| GitHub | `https://your-site/settings/connect/github/callback/` | `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` |

The address must match the site's exactly. If the site gets a new domain, add the
new addresses at both services first.

### Backups

An encrypted copy of the database is stored in Cloudflare R2 every day, once set
up. See [docs/backups.md](docs/backups.md) to set it up, test it and recover.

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
