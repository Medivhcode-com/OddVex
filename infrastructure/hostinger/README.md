# OddVex on the Hostinger VPS (private preview)

Founder decision D-016 (2026-11-17): host on the Hostinger VPS with the `oddvex.com` domain, starting with a
password-protected preview at `preview.oddvex.com`. This replaces Vercel + Neon in `../DEPLOYMENT_PLAN.md` for the
preview. See `docs/product/BUILD_STATUS.md` for what is currently running.

## What the server looks like (read through the Hostinger API on 2026-11-17)

- `srv2032315`, KVM 2: 2 CPUs, 8 GB memory, 100 GB disk, Ubuntu 26.04, IP `179.236.240.236`.
- It is shared. About ten other Docker projects run on it, several of them live products with their own databases.
- One Caddy container (project `medivh-automation`) owns ports 80 and 443 for the whole server. OddVex must be
  added to that Caddy's configuration; it cannot bring its own proxy on those ports.
- The server has no swap. About 4.7 GB of memory was available when checked.
- A Traefik container (`traefik-zxwy`) is in a restart loop. It is not ours and is left alone.
- `oddvex.com` and `www` currently point to `2.57.91.91`, not to this server. They are not changed for the preview.
- The mailbox `support@oddvex.com` was created on 2026-11-19 (decision D-017; seen active through the Hostinger API
  that day). It is the address a deploy puts on the contact page.

## How it is operated

Nobody has a shell on the server. OddVex is operated through a one-shot "ops" container sent to Hostinger's Docker
Manager (`ops.compose.yaml`) with an environment such as `ACTION=deploy` and `REF=<git ref>`. It fetches this public
repository to `/opt/oddvex/repo` at `REF` (`main` when none is sent) and runs `ops.sh` from that commit; a rollback is
the one exception and is described under "Going back". Every action prints what it did and what it found.

The project can be started again from the Docker Manager page. Whether that page keeps the environment that was
last sent has not been checked; if it does, starting the project repeats that action. So every action is written to
be run twice: a second `deploy` or `rollback` of the same release ends with the same release running, a second
`setenv`, `caddy` or `stop` changes nothing, and a second `restore` of the same dump is refused (see "Going back").
The one action that does something new each time is `admin`: every run sets and prints another new password. After
`restore`, `admin` or `stop`, send `ACTION=status`, so that what a restart would repeat is an action that changes
nothing.

| `ACTION` | Other variables | What it does |
|---|---|---|
| `status` | | Changes nothing. Lists the containers, checks that the API and web answer, and shows the running image tags, the database revision, the newest dumps with their age and size, the last lines of the backup container, the names OddVex registers on the shared network, and the last operations |
| `deploy` | `REF` (default `main`) | Builds `REF` and replaces the running containers. The steps are in "What a deploy does" below |
| `rollback` | `REF` (the earlier commit, tag or release; it has no default), `OPS_REF` (default `main`) | Starts an earlier release again. See "Going back" |
| `restore` | `DUMP`, `CONFIRM` | Replaces the database with one dump from `/opt/oddvex/backups`. Does nothing unless `CONFIRM` holds the same file name as `DUMP`, and nothing when the same request arrives a second time. See "Going back" |
| `setenv` | `KEY`, `VALUE` | Sets one setting in `/opt/oddvex/.env`. See "Settings" |
| `admin` | `EMAIL` | Sets a new random password for an administrator address and prints it once. See "The first administrator" |
| `caddy` | | Appends one marked block for `preview.oddvex.com` and `api-preview.oddvex.com` to the shared Caddyfile. It validates the whole new file first, keeps a backup under `/opt/oddvex/`, appends in place and reloads; if the reload fails it restores the backup. It prints the preview user and password once |
| `stop` | | Stops the stack. The database volume and the dumps are kept |

The containers publish no ports. The services `oddvex-web` and `oddvex-api` join the shared proxy network
`medivh-automation_default`; the database, the worker and the backup container are only on the project's own network.
Compose registers a service's name on every network the service joins, which is why the two services are not called
`web` and `api`: those names would also answer lookups made by the other projects on that network. They were called
that before. The first deploy with the new names removes the two old containers, and `status` shows, for the shared
network, every name an OddVex container registers and what `api` and `web` resolve to there.

That first deploy takes the preview away for a short time. The old containers also answer to the names the proxy
uses, so they are removed before the new ones start, and the new web container starts only after the new API has
passed its first health check, which the image runs every 30 seconds. Expect `preview.oddvex.com` to be unavailable
for about a minute, and `api-preview.oddvex.com` until the new API container listens. If the release fails, add the
wait of up to 180 seconds and the time to start the previous images. This has not been timed on the server. Later
deploys replace one container at a time.

`api-preview.oddvex.com` has no password prompt because the mobile app signs in with its own token.

DNS: `A` records `preview` and `api-preview` → `179.236.240.236`.

## What a deploy does

1. Creates `/opt/oddvex/.env` with generated secrets on the first run. If `ODDVEX_CONTACT_EMAIL` is missing or empty
   it is set to `support@oddvex.com`; no other line is changed. The address is compiled into the contact page when the
   web image is built, so a change to it shows after a deploy, not before.
2. Writes the image tags that are running to `/opt/oddvex/release.previous`.
3. Refuses to build with less than about 2.5 GB of memory available.
4. Builds the two images, one after the other, in a separate build container (`oddvex-builder`) that is limited to
   2 GB of memory, one of the two CPUs, and a low CPU weight (128, against 1024 for other containers) when the server
   is busy. The script reads the limits back from Docker before it builds, and stops if they are not there or if the
   server does not use cgroup v2 with private cgroup namespaces (without those, build steps could run outside the
   build container's limits). A build that needs more than 2 GB is killed inside the build container and the deploy
   stops there. Up to this point the running containers have not been touched. Measured on 2026-11-19 outside
   Docker: the web build of commit 9a2a9bc on one CPU peaked at about 0.8 GB. Not yet seen: this build container on
   the server. No deploy has run with it, so that the limits hold a build step there is expected from how Docker
   and cgroup v2 work, not observed. The first deploy prints the limits Docker reports for the container.
5. Takes a dump of the database (`predeploy-<time>-<old release>-to-<new release>.dump` in `/opt/oddvex/backups`),
   checks that it is not empty and that `pg_restore` can read it, and stops if that fails. The newest five pre-deploy
   dumps are kept.
6. Applies migrations in a one-shot container (`alembic upgrade head`) while the old release keeps serving. If that
   fails, nothing is replaced.
7. Removes containers of the old service names, starts the new release and waits until Docker reports it healthy and
   the API health check and the web home page answer through the shared network. A removal that fails is reported
   and tried again after the start.
8. If the new release does not get there, it starts the previous images again and says so in capital letters. If a
   migration was applied in step 6 it also prints the name of the dump from step 5 and the three lines to send to
   restore it; if the revision could not be read after step 6 it says that instead and prints the same lines. The
   action ends with status 2.
9. If the new release answers but a container of an old service name could still not be removed, the action says
   `DEPLOY NOT COMPLETE`, names the container and ends with status 2. The new release stays: the previous one would
   run next to that container in the same way. Sending the deploy again tries the removal again.

A deploy refuses to start, before it builds, when `ODDVEX_ADMIN_EMAILS` lists an address and the commit has no
`services/api/scripts/bootstrap_admin.py` (see "The first administrator").

`ODDVEX_BUILD_LIMITS=off` builds without the ceiling of step 4 and says so. It is there in case the build container
cannot be started on the server; it is not the normal way.

## Going back

What is automatic:

- A deploy whose release does not become healthy puts the previous images back (step 8).
- The API container on this server never applies migrations when it starts (the compose file overrides the image's
  command), so an earlier image starts even when the database already holds a newer revision.
- Every deploy that finds a schema takes a dump first.

What is not automatic:

- **No migration is ever undone and no dump is ever restored by a deploy or a rollback.** After a failed deploy that
  applied a migration, the previous release runs on the newer schema. That works only while migrations are additive
  (new tables and columns). Restoring the dump is a decision, because it discards everything written after the dump
  was taken.
- A release that becomes healthy and turns out to be wrong later is not noticed by anything here.

`ACTION=rollback` with `REF=<earlier commit, tag or release>` starts that release again. It runs the `ops.sh` and
compose file of `OPS_REF` (default `main`), because the earlier commit's own files may not know the action. It uses
the images of that release if they are still on the server (`status` lists them) and builds nothing; otherwise it
builds that commit again under the same ceiling. It never applies or undoes a migration. If the database is newer
than the release, it starts the release all the same, says so, and prints the newest dump that was taken while that
release was running with the lines to restore it. If the database is older than the release needs, it refuses: use
`deploy`. If the rolled-back release does not become healthy, the release that was running is put back. A compose
file from `main` runs the earlier image, so a setting the earlier code needs must still be in that file.

`ACTION=deploy` with an earlier `REF` is not a way back. It runs that commit's own `ops.sh` and compose file, and its
migration step fails when the database is ahead of it. For a commit from before the services were renamed it would
be worse: that commit's script starts containers named `api` and `web` next to the running `oddvex-api` and
`oddvex-web` and removes nothing, so two releases would answer. The ops container therefore refuses to deploy such a
commit, before that commit's script runs, and prints `[boot] STOP`. Use `ACTION=rollback` with that `REF`. `OPS_REF`
must then name a commit that has the rollback action; `main` has it once this change is merged.

`ACTION=restore` with `DUMP=<file name>` and `CONFIRM=<the same file name>`:

1. Without a matching `CONFIRM` it prints the size and age of the dump and changes nothing. Without `DUMP` it lists
   the dumps.
2. It dumps the live database first (`prerestore-<time>.dump`). If that dump fails it says so and goes on: the live
   database is kept anyway (step 5), but then only inside the database server.
3. It loads the dump into a new database. If that fails, the live database and the containers are untouched.
4. It stops the API, worker, backup and web containers, swaps the two databases by renaming them, and starts the
   same containers again. This is a short outage.
5. The database that was replaced is not deleted. It stays in the database server as `oddvex_replaced_<time>`;
   `status` lists these. No action removes them.
6. If the restored revision differs from the one the running release was using, it says so: run `deploy` (it applies
   the migrations again) or `rollback` to the release that matches.
7. The same request sent a second time changes nothing. When the last restore recorded in `/opt/oddvex/ops.log`
   loaded the same dump, `CONFIRM` must be `<file name>:restore-<number>`; the action prints the value to send. The
   number goes up with every restore, so no value works twice.

A restore is undone by restoring the `prerestore-` dump it printed.

Rehearsed: the dump, restore and undo steps run in the tests against a real PostgreSQL 16 server
(`tests/test_restore_postgres.py`), with the same commands the script uses. Not rehearsed: any of this on the server
itself, against PostgreSQL 17 in the `db` container, or with Docker; the tests use a stand-in for the `docker`
command.

## Settings

`/opt/oddvex/.env` (mode 600) holds the two generated secrets and the settings in `.env.example`. `ACTION=setenv`
with `KEY` and `VALUE` sets one of these and nothing else:

| `KEY` | Value |
|---|---|
| `ODDVEX_CONTACT_EMAIL` | One email address. Shown on the contact page |
| `ODDVEX_ADMIN_EMAILS` | Comma-separated email addresses, or empty. See the next section |
| `ODDVEX_PASSWORD_HASH_CONCURRENCY` | 1 to 8. Password hashes computed at once; each holds about 64 MiB in the 768 MB API container |
| `ODDVEX_PASSWORD_HASH_WAIT_SECONDS` | 0 to 30, with at most two decimals. How long a sign-in waits for a free slot before it gets 429 |
| `ODDVEX_BACKUP_KEEP_DAYS` | 1 to 99. Days a daily dump is kept |

It refuses every other key, including the two secrets, and never prints another value from the file. The running
containers keep the old value until the next `deploy`.

A setting of the application that `compose.yaml` does not pass to the containers keeps the value written in the
code: `setenv` cannot change it, and a line added to `/opt/oddvex/.env` by any other means would not reach the
containers. That is the case for all of the snapshot archive's settings (`ODDVEX_SNAPSHOT_*`). To change one on the preview, add it to the
`&api-env` block of `compose.yaml` (the API, the worker and the migration container share that block), commit, and
send `ACTION=deploy` with that commit. Two of them an operator may need are named under "Limits of this setup":
`ODDVEX_SNAPSHOT_RECLAIM_TIMEOUT_SECONDS` and `ODDVEX_SNAPSHOT_MAX_DISK_BYTES`. Two kinds of wrong value behave
differently:

- A value outside a setting's own range (for example `ODDVEX_SNAPSHOT_RECLAIM_TIMEOUT_SECONDS` above 3600) is
  refused by every container that reads the settings, the migration container first, so the deploy stops at the
  migration step and no container is replaced: the running release keeps serving.
- A combination of archive settings that cannot work together (a keep period, `ODDVEX_SNAPSHOT_KEEP_DAYS` or the
  retention days when larger, no longer than the props look-back, which is 48 hours with the default horizon; for
  example keep and retention both at 2 days) does not stop the API. It starts, logs
  `snapshot_archive_settings_refused` once, and treats the archive as switched off whatever the flag: the archive
  routes answer `404 feature_disabled` as with the flag off, `GET /v1/flags` says `snapshot_archive: false`, the
  worker's capture script exits with status 2 and writes nothing (the worker log says `capture_snapshots failed`
  every two minutes), and the rest of the API serves as usual, so the deploy's health check passes.
  `GET /v1/admin/archive/stats` names the problem in `settings_problem`. Correct the value with another commit
  and deploy. (Until round 7 the API refused to start with such a value; review round 6 found why that was
  worse. Once a release with P0.1 is live, the previous release that a failed deploy puts back is started with
  the same `compose.yaml` and would refuse it too, so the whole API stayed down until a corrected commit was
  deployed.)

## The first administrator

`ODDVEX_ADMIN_EMAILS` lists the addresses that may hold the administrator role. Listing an address gives nobody the
role by itself: the API gives it only to an account whose email address is verified, and takes it away when the
address leaves the list. In production nothing sends a verification email yet, and the API hostname is open to the
internet, so anyone can have registered any address first. The way to get an administrator is therefore:

1. `ACTION=setenv`, `KEY=ODDVEX_ADMIN_EMAILS`, `VALUE=<address>`.
2. `ACTION=deploy`, so the API runs with the new list.
3. `ACTION=admin`, `EMAIL=<address>`. It runs `python scripts/bootstrap_admin.py --email <address>` in the API
   container. The script creates the account for a listed address, or takes it over if it exists, sets a new random
   password and prints it once. Whoever registered that address earlier no longer has a password that works.
4. Sign in with the printed password and change it. The password is in the output of that ops run, which Docker
   keeps until the ops container is replaced by the next run or removed.

Do not list `support@oddvex.com` or any other address that is published. This repository is public and names that
address, so it is the first one a stranger would register. Use a personal address that only the administrator reads.
`setenv` prints a warning when the list holds the contact address.

The rule above and the script arrive in the API in the same change as this page. A release from before that change
has no `services/api/scripts/bootstrap_admin.py`, and its API gave the role to whoever used an account with a listed
address, verified or not. A deploy therefore refuses, before it builds, to deploy a commit without that file while
the list holds an address: deploy a commit that has it, or empty the list first. A rollback does not check this.

## Limits of this setup

- Running containers are capped at about 2.2 GB of memory in total (database 512 MB, API 768 MB, web 512 MB, worker
  256 MB, backup 128 MB). During a deploy the migration container may use up to 256 MB more and the build container
  up to 2 GB more. The caps keep OddVex from taking more than that; they do not reserve it.
- The build runs on the server. It is limited as described above, but it still takes one CPU and up to 2 GB for some
  minutes while the other sites are serving.
- A `backup` container writes one database dump a day to `/opt/oddvex/backups` and keeps 14 days. It deletes old
  dumps only after a new dump has been written and read back, so the directory is never emptied while dumps are
  failing. A failed dump is written to that container's log and tried again after an hour; `status` shows the last
  lines of that log and warns when the newest daily dump is more than 26 hours old. Nothing sends an alert. The dumps
  are on the same disk as the database, so they do not protect against losing the server.
- Images of earlier releases, the build container's cache and the dumps named `prerestore-` are never deleted by
  these scripts. They use disk, and nothing here watches how much.
- Every dump, and every database a restore keeps (`oddvex_replaced_<time>`), is a full copy of the database with
  the accounts as they were then. An account deleted later is still in those copies: for 14 days in a daily dump,
  until five newer deploys in a pre-deploy dump, and with no end date in a `prerestore-` dump or a kept database.
- `ACTION=admin` prints the new password into the output of the ops container, which Docker and the Hostinger panel
  keep until the next run replaces that container.
- A `worker` container evaluates alert rules and grades community picks every two minutes. Delivery is in-app only.
  It also runs `scripts/capture_snapshots.py`, the snapshot archive (P0.1). While the `snapshot_archive` flag is off,
  the default, it writes nothing. Switched on, it captures odds every 6 minutes and props hourly, keeps full
  resolution for 7 days and each game's first, closing and last captures, plus at most six captures per game for
  stored bets, for 400 days, and stops capturing at 1.5 GiB of counted data: about 0.55 GB after the first week and
  0.95 GB by day 400 on the synthetic schedule (1.3 GB if every game reaches the bet bound), all of it inside the
  database and so inside every dump (`docs/features/p0-1.md`, owner question OQ-23). After each hourly prune the
  same script rebuilds archive indexes that have grown past 1.3 times the size their rows need
  (`REINDEX INDEX CONCURRENTLY`, one at a time; reads and writes go on), so the files on the disk stay within 1.25
  times the largest counted size, and capture also stops at a ceiling of 2 GiB of files
  (`ODDVEX_SNAPSHOT_MAX_DISK_BYTES`). A rebuild needs extra disk while it runs: one new copy of the index, the
  sort's temporary files and as much write-ahead log, about 0.5 GiB and 0.2 GiB of log for the largest index with
  the archive at its cap, for some seconds (14.5 s measured on the development machine, with the table in memory).
  On this server expect longer: its database has 512 MB for a table of about 1 GiB at the cap, so a rebuild of
  the largest index reads and writes the disk. Review round 5 estimated 35 to 70 s at 50 to 100 MB/s; nobody has
  timed it here, and the limit is 120 s (`ODDVEX_SNAPSHOT_RECLAIM_TIMEOUT_SECONDS`). A rebuild that runs into the
  limit is recorded as failed with the error class `QueryCanceled`; it is tried again after 6 hours and writes
  and discards a copy of the index each time. A rebuild waits for older transactions, such as a dump in
  progress, for at most 10 s, then gives up (error class `LockNotAvailable`); that index is tried again after 6
  hours too (1 hour while the files are over the ceiling). While a
  dump holds the tables every pass therefore fails for 10 s and the worker logs `capture_snapshots failed` every
  two minutes until the dump ends, with one extra copy of the index on the disk meanwhile; captures go on. A
  rebuild that is cancelled, times out or loses its database session leaves an invalid index that the next pass
  drops. A deploy does not cut a rebuild short: replacing the worker kills the script, the database server
  finishes the rebuild on its own, and the next pass captures beside it. A pass that rebuilds delays that turn's
  alert evaluation and pick grading by its length. Turning the flag off stops the growth, the prune and the
  rebuilds; the rows stay. So does an odds feed that fails on every turn: a failed capture ends its pass before
  the prune, so nothing is pruned and rows outlive their 7 and 400 days until the feed works again.
  - **What an operator can see, and the check to make.** No action runs a script in the worker, so nothing here
    can be run by hand on the server: not `scripts/capture_snapshots.py --reclaim`, and not a query on the
    database. The two windows are the worker container's log, where the Docker Manager shows container logs
    (`capture_snapshots failed` on a turn whose capture, prune or rebuild failed, after the script's own line
    naming what failed), and `GET /v1/admin/archive/stats` (administrators): the size of the
    files and the ceiling, the row counts, and the latest run of each kind. A failed capture or prune shows the
    class name of its error (`error`); the latest `reclaim` run shows `indexes_rebuilt`, `indexes_dropped`,
    `bytes_freed`, and for each index whose rebuild failed its name and the class of the error
    (`failed_indexes`, for example `{"uq_odds_snapshots_key": "QueryCanceled"}`). The statistics show the latest
    run of each kind only, not a history, and no flag for "full" or "over the ceiling" (compare `disk_bytes` with
    `max_disk_bytes`, and look for a latest odds run with status `skipped_full`). A failed rebuild does not stay
    the latest `reclaim` run for long: when it left something behind (its session was ended, `AdminShutdown`, or
    it waited for a dump, `LockNotAvailable`), the next pass, two minutes later, drops that and records
    `status: ok` with `indexes_rebuilt` 0 and `indexes_dropped` 1 or more, which replaces it in `last_runs`. Such
    an entry means the rebuild before it did not finish. The failed run itself stays in `last_failed_reclaim` (the
    latest `reclaim` run that failed, whenever it was), so read both. `settings_problem`, when it is not null,
    says why the archive is switched off (see "Settings").
  - **The index rebuild has never run on PostgreSQL 17**, which this server runs: it was built and measured on 16,
    the two manuals describe it in the same words, and the CI job "Snapshot archive on PostgreSQL 17" runs the
    archive tests on 17 from the pull request on. Until that job has passed, 17 is covered by the manuals only.
    The first real rebuild here happens by itself. The first prune that deletes rows comes a little over 7 days
    after the flag is turned on; the first rebuild comes two to three days after that, about day 10 on the
    synthetic schedule, once an index has passed 1.3 times what its rows need (an index reaches that only after
    about 1.3 times the retention's worth of rows has been written into it). Review round 6 measured it on
    PostgreSQL 16 at the production settings, vacuumed as a server with the default settings does: the first
    deleting prune on day 7.12, the first reclaim run on day 9.75 (two indexes rebuilt, 84.5 MB freed), more on
    days 9.88, 9.92 and 10.00; the files were 1.049 times the counted size on day 8, 1.136 on day 9 and 1.215 just
    before the first rebuild, and 1.03 after it. The day depends on the schedule.
    The check: from day 10, read the `reclaim` entry of the statistics, and keep reading it daily until one
    appears. Before it, no `reclaim` entry and `disk_bytes` rising to about 1.2 times `approx_bytes` are normal.
    The first entry should say `status: ok` and `indexes_rebuilt` above 0; its `finished_at` less its
    `captured_at` is how long the index check and the rebuilds took (a reclaim run's `captured_at` is taken when
    the reclaim starts, after the capture and the prune of its pass), which is the figure to hold against the
    120 s limit of one rebuild. No `reclaim` entry by day 12 while `disk_bytes` is above about 1.25 times
    `approx_bytes` means rebuilds are not running. A `failed` entry, in `last_runs` or in `last_failed_reclaim`,
    names the index and the error class:
    - `QueryCanceled`: the rebuild took longer than the limit. Raise `ODDVEX_SNAPSHOT_RECLAIM_TIMEOUT_SECONDS`
      (at most 3600) as described under "Settings": a commit to `compose.yaml` and a deploy;
    - `LockNotAvailable`: it waited for an older transaction (a dump). It clears by itself;
    - `AdminShutdown`, or the key `connection`: the database session was lost (a restart); the next pass drops
      what was left and the rebuild is tried again after the back-off;
    - any other class is not one this item has seen: read it as the database's own error name.
  - **Raising the ceiling** (`ODDVEX_SNAPSHOT_MAX_DISK_BYTES`, 2 GiB) is the same kind of change: a commit to
    `compose.yaml` and a deploy. Keep it above the counted cap (1.5 GiB): set at or below the size of the table
    files, capture stops for good (`skipped_full` on every pass) and no rebuild can release it.
  - A deploy replaces the worker in the middle of whatever it is doing. A capture or a prune is rolled back to its
    last commit (the prune commits game by game and records how far it will go before it deletes, so reads are
    right meanwhile) and the next pass finishes the work.
  - A rollback (`ACTION=rollback`) applies and undoes no migration: the five archive tables and their rows stay. An
    image from before P0.1 has no `scripts/capture_snapshots.py`, while the compose file from `main` still calls it, so the
    worker logs `capture_snapshots failed` every two minutes and nothing captures, prunes or rebuilds until a newer
    image runs again: stored rows then outlive their 7 and 400 days, and the time reads as an archive gap.
  - A restore (`ACTION=restore`) loads the dump into a new database, with dense tables and indexes; captures made
    after the dump are lost (an archive gap). The replaced database stays in the server as
    `oddvex_replaced_<time>` and no action removes it (see "Going back"): with the archive at its cap that is up
    to about 1.9 GiB per restore on the shared disk, outside the archive's own ceiling, plus the `prerestore-`
    dump. `status` lists these databases. Nobody has a shell on the server, so removing one needs a new ops
    action; there is none yet (owner question OQ-23).
- The worker also runs `scripts/build_scorecards.py`, the open scorecard builder (F12, `docs/features/f12.md`).
  While the `open_scorecards` flag is off, the default, it reads that one flag, prints
  `Open scorecards are off; nothing built.` and writes nothing. Switched on (it also needs `snapshot_archive`), it
  scores at most one finished game a turn from the snapshot archive and appends its records; the three
  `scorecard_*` tables are append-only (database triggers). A record row is about 2.4 kB (5.1 kB at 20 books;
  estimates from the stored record's measured size), and a series holds at most 20,000 records and 100,000 games,
  about 78 MB (132 MB at 20 books); there are at most six series. It exits 2 and writes nothing while `ODDVEX_SNAPSHOT_RETENTION_DAYS` is
  below 4, and 1 when a seventh series would be needed; the worker log then says `build_scorecards failed`.
  - It builds nothing on a turn when the archive's last two odds captures were more than half of
    `ODDVEX_SNAPSHOT_MAX_GAP_SECONDS` apart (420 s at the default 840 s), where two intervals would pass P0.1's
    gap limit; it prints `The worker loop is slow ...` and exits 0. P0.1 itself may record no gap meanwhile. It
    builds again in the turns after the next shorter interval, which P0.1's hourly props capture normally brings
    (it forces an odds capture). Only when every odds capture of the last 3 hours came more than 420 s after the
    one before does it exit 3 with `no pass has built since <time> UTC`, so the worker log says
    `build_scorecards failed`: no pass has built in that time, games wait, and a game last captured more than 96
    hours ago is never scored. Every pass that builds ends its line with `Latest odds capture interval N s.`; the
    interval is about three loop turns, and the builder runs every turn while all the worker's scripts together
    take about 20 s a turn or less (the builder's own idle turn included).
  - Its idle turn costs 1.4 to 2.0 s (measured locally) even with the flag off, and no ops action removes it from
    the loop.
  - A rollback (`ACTION=rollback`) applies and undoes no migration: the three `scorecard_*` tables and their rows
    stay, the rollback reports the database as ahead of the code, and older code ignores the stored `open_scorecards` flag. An
    image from before F12 has no `scripts/build_scorecards.py`, while the compose file from `main` still calls it, so
    the worker logs `build_scorecards failed` every two minutes until a newer image runs again. Nothing is harmed:
    games whose last capture ages past the 96-hour window meanwhile are not scored.
- The API container does not write uvicorn's access log. The application writes one line per request (time, method,
  path, status, duration, client address) and no query string. The API container that ran before this change did
  write uvicorn's access log, with query strings; the deploy that removes that container removes its log with it
  when Docker uses its default log driver, which has not been checked on this server. The shared Caddy keeps its own
  logs, which this project does not control. Container logs have no size limit or retention rule here.
- Email stays in the outbox table; nothing is sent.
- Going public (`oddvex.com` itself, no password) is a separate Founder decision.

## Taking the preview away

`ACTION=stop` stops OddVex and keeps its database volume and the dumps. To take the address away, remove the block
between the `# >>> oddvex preview` and `# <<< oddvex preview` markers from the shared Caddyfile (a backup of the file
from before the block was added is in `/opt/oddvex/`), reload Caddy, and delete the two DNS records. No action does
that part.

## Tests

`python3 -m unittest discover -s infrastructure/hostinger/tests -v` runs `ops.sh` against a temporary directory and a
stand-in for the `docker` command, runs the backup loop taken from `compose.yaml`, reads both compose files with
`docker compose config`, starts the API with the image's start command to read what it logs, and rehearses dump and
restore against a private PostgreSQL server. No Docker daemon is needed. A test whose tools are missing is skipped;
with `OPS_TESTS_REQUIRE_ALL=1` it fails instead. CI runs them that way in the job "Infrastructure (ops script,
compose files)", which also runs shellcheck on `ops.sh` when the runner has it.
