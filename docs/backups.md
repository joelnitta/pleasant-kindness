# Database backups

Members, accounts and votes exist only in the Railway Postgres database. Railway
can back it up on a schedule, but on the Hobby plan **this is off until you turn
it on**.

## Turn on backups (once)

1. In Railway, open the **Postgres** service, then the **Backups** tab.
2. Turn on all three schedules:

   | Schedule | Kept for |
   |---|---|
   | Daily | 6 days |
   | Weekly | 27 days |
   | Monthly | 89 days |

3. Create one backup by hand as well, so that there is something to test.

Backups cost the same per GB as the database's storage, and only for data that
has changed.

## When to make an extra backup by hand

- Just after voting ends, **before finalizing** the ballot
- Before importing a large member file

## Test that a backup works

Do this once after turning backups on, and again every few months. It does not
touch the live database.

1. In the **Backups** tab, choose a backup and **Restore into new service**.
   Don't choose a plain restore here: that replaces the live database.
2. Deploy the new service and note its name, e.g. `Postgres-restored-20270101-0200`.
   Under **Settings → Networking**, copy its private address, which ends in
   `.railway.internal`.
3. Open the **Django** service's **Console** and summarize the live database:

   ```bash
   /app/.venv/bin/python manage.py db_summary
   ```

4. Do the same for the restored copy, using the address from step 2:

   ```bash
   PGHOST=the-restored-address.railway.internal /app/.venv/bin/python manage.py db_summary
   ```

5. Compare them. The `Database` line should differ, which shows that you really
   looked at the copy. The rest should match, apart from changes made since the
   backup.
6. Delete the restored service **and its volume**. They contain members' personal
   data and votes. Check the name carefully, so that you don't delete the live
   `Postgres`.

## Recover after a problem

1. Tell members that voting is paused, if a ballot is open.
2. Test the newest good backup with the steps above, stopping before step 6.
3. In the **Backups** tab of the live `Postgres`, choose **Restore** on that
   backup, then **Deploy**. Railway keeps the previous volume in the project,
   unattached.
4. Run `db_summary` on the live database and check the site.
5. Anything saved after the backup is lost. If a ballot was open, ask members
   who voted since then to vote again.
6. Delete the test service and the old volume once everything works.

## What this does not cover

These backups are inside Railway. Wiping the volume deletes them, and they may
not survive deleting the database or project, or losing the Railway account.
Results that have been posted to GitHub are safe there.
