# Database backups

Members, accounts and votes exist only in the Railway Postgres database.
Railway's own backups need its Pro plan, so this project makes its own:

- Once a day, `manage.py backup_database` saves a copy to a private Cloudflare R2
  bucket.
- The copy is encrypted. The server has only the **public** key, so it can write
  backups but not read them. Opening one needs the **secret** key.
- Each day, GitHub checks that there is a recent backup and emails the repo owner
  if there isn't.

**If the secret key is lost, the backups are useless.** Keep it in a password
manager, and give a second coordinator a copy. Anyone who has both the key and a
backup can see members' details and votes. Never put the key in Railway, GitHub,
email or chat.

## Set up (once)

### 1. Create the key

On your own computer:

```bash
brew install age
age-keygen -pq=false
```

`-pq=false` is needed because newer versions of age otherwise make a longer type
of key (`age1pq...`), which this project's encryption library can't use.

Save both lines it prints in your password manager. The public key starts with
`age1` and has 62 characters, the secret key with `AGE-SECRET-KEY-`.

### 2. Create the bucket

In Cloudflare, under **R2 object storage**:

1. Create a bucket, e.g. `ppg-members-backups`. Don't turn on public access.
2. In the bucket's **Settings**, add an **object lifecycle rule** that deletes
   objects after **90 days**.
3. Also there, add a **bucket lock rule** of **30 days**. Nobody can delete or
   change a backup during that time, even someone who breaks into the server.
4. Back on the R2 overview, next to **API Tokens**, choose **Manage** and create
   an account token with **Object Read & Write** for **this bucket only**. Copy
   the Access Key ID, the Secret Access Key and the endpoint
   (`https://<account id>.r2.cloudflarestorage.com`).

### 3. Connect the site

Add these variables to the Django service in Railway, then deploy:

| Variable | Value |
|---|---|
| `BACKUP_PUBLIC_KEY` | The `age1...` key (**not** the secret one) |
| `BACKUP_BUCKET` | The bucket's name |
| `BACKUP_ENDPOINT` | The endpoint, without the bucket name |
| `BACKUP_ACCESS_KEY_ID` | From the API token |
| `BACKUP_SECRET_ACCESS_KEY` | From the API token |

Make the first backup in the Django service's **Console**:

```bash
/app/.venv/bin/python manage.py backup_database
```

It prints the file name and a summary of the contents, without names or votes.

### 4. Run it every day

In the same Railway project, create a second service from the same GitHub repo,
and name it `backup`:

1. **Settings → Deploy → Custom Start Command:** `bash daily.sh`. This makes the
   backup, then updates the unchecked names, curators, taxonomic requests and
   leaderboard.
2. **Settings → Deploy → Cron Schedule:** `0 18 * * *` (18:00 UTC, 3:00 in Japan)
3. Leave the health check path empty, and don't give it a public address.
4. **Variables:** refer to those of the Django service, so that there is only one
   copy. If that service is named `django-starter-template`:

   ```
   SECRET_KEY=${{django-starter-template.SECRET_KEY}}
   PGDATABASE=${{django-starter-template.PGDATABASE}}
   PGUSER=${{django-starter-template.PGUSER}}
   PGPASSWORD=${{django-starter-template.PGPASSWORD}}
   PGHOST=${{django-starter-template.PGHOST}}
   PGPORT=${{django-starter-template.PGPORT}}
   BACKUP_PUBLIC_KEY=${{django-starter-template.BACKUP_PUBLIC_KEY}}
   BACKUP_BUCKET=${{django-starter-template.BACKUP_BUCKET}}
   BACKUP_ENDPOINT=${{django-starter-template.BACKUP_ENDPOINT}}
   BACKUP_ACCESS_KEY_ID=${{django-starter-template.BACKUP_ACCESS_KEY_ID}}
   BACKUP_SECRET_ACCESS_KEY=${{django-starter-template.BACKUP_SECRET_ACCESS_KEY}}
   ```

   If you rename the Django service, update these.
5. Optional: to email staff about new taxonomic requests, also add these, with
   the site's address as `SITE_URL`:

   ```
   RESEND_API_KEY=${{django-starter-template.RESEND_API_KEY}}
   DEFAULT_FROM_EMAIL=${{django-starter-template.DEFAULT_FROM_EMAIL}}
   SITE_URL=https://example.up.railway.app
   ```

### 5. Turn on the daily check

In the GitHub repo, go to **Settings → Secrets and variables → Actions →
Variables** and add `SITE_URL` with the site's address, such as
`https://example.up.railway.app` (no slash at the end). Then open **Actions →
Check backups → Run workflow** to try it.

GitHub stops scheduled checks in public repos after 60 days without activity,
and emails a warning first. Follow the link in that email to keep it running.

## Make an extra backup

Run the `backup_database` command in the Django service's Console:

- after voting ends, **before finalizing** a ballot
- before importing a large member file

## Test a backup

Do this after setting up, and again every few months. It uses a temporary
database on your own computer.

1. Download a backup from the bucket in Cloudflare.
2. In the project folder, with the virtual environment active:

   ```bash
   ./check_backup.sh ~/Downloads/ppg-members-....json.gz.age
   ```

3. Paste the secret key when asked. Nothing appears as you paste.
4. Compare the summary with the one in the log of that backup, or with the live
   site's (`/app/.venv/bin/python manage.py db_summary` in the Console). Only the
   `Database` line should differ, apart from changes made since the backup.
5. Delete the downloaded file.

## Recover after a problem

1. Tell members that voting is paused, if a ballot is open.
2. In Railway, add a **new** Postgres database. Don't delete the old one yet.
3. Point the Django service's `PG...` variables at the new database and deploy.
   This creates empty tables.
4. In the Django service's Console:

   ```bash
   /app/.venv/bin/python manage.py restore_backup latest
   ```

   Paste the secret key when asked. It is not stored. The command refuses to run
   if the database already has data. To use an older backup, give its name
   instead of `latest`.
5. Compare the summary with the backup's, and check the site. Passwords work as
   before, but everyone has to log in again.
6. Anything saved after the backup is lost. If a ballot was open, ask members who
   voted since then to vote again.
7. Run `/app/.venv/bin/python manage.py update_names`, then the same with
   `update_curators`, `update_requests` and `update_activity`. The unchecked names and curators are not in the backup,
   because they are copies of data from elsewhere.
8. Delete the old database and its volume once everything works.
