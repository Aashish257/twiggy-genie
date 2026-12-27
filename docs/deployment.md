# Deployment

Runs Twiggy Genie as one free web service on [Render](https://render.com) with a free PostgreSQL database on [Neon](https://neon.com). Limits and prices were checked on 27 December 2026.

You need this repository on GitHub, accounts at both services, Docker, a Gemini API key and the [dataset](../data/README.md) in `data/raw/`.

## 1. Create the database

1. In Neon, create a project with **PostgreSQL 16** in the region **AWS Asia Pacific (Singapore)**.
2. Open **Connect**, turn **connection pooling off**, and choose to show the parameters. The host must not contain `-pooler`.
3. In the repository root, create `.env.production` with these values. Git and Docker images ignore this file. Write no quotes.

   ```text
   POSTGRES_HOST=ep-....ap-southeast-1.aws.neon.tech
   POSTGRES_DB=neondb
   POSTGRES_USER=neondb_owner
   POSTGRES_PASSWORD=...
   JWT_SECRET=only-for-these-commands-not-the-real-one
   ```

## 2. Create the tables and load the dataset

Render's free plan has no shell, and the dataset must not be in the image. So this runs once from your computer:

```bash
docker build -t twiggy-genie .
docker run --rm --env-file .env.production twiggy-genie python -m app.db.prepare
docker run --rm --env-file .env.production -v "$PWD/data/raw:/data:ro" \
  twiggy-genie python -m app.db.seed --data-dir /data
```

The last lines must be:

```text
restaurants: 120 inserted, 0 updated, 0 unchanged
dishes: 3000 inserted, 0 updated, 0 unchanged
```

Both commands are safe to repeat. A second run reports everything as `unchanged`.

## 3. Create the service

1. Push the commit that you want to deploy to `main`.
2. In Render, choose **New > Blueprint** and select the repository. Render reads [render.yaml](../render.yaml).
3. Enter the five values it asks for: `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` and `GEMINI_API_KEY`. Render creates `JWT_SECRET` itself.
4. Apply it, and wait until the service is **Live**.

The hostnames for MCP and CORS need no setting: `start.sh` takes them from Render. With a custom domain, set `MCP_ALLOWED_HOSTS=127.0.0.1:*,<domain>` and `CORS_ORIGINS=https://<domain>`.

## 4. Check it

```bash
backend/.venv/bin/python scripts/check_deployment.py https://<your-service>.onrender.com --proxy
```

It checks the website, HTTPS, signup, login, the profile, one question to the language model, cart, approval, placing, tracking, cancelling and all eight MCP tools. It leaves two test users with one cancelled order each.

`--proxy` also checks that clients cannot avoid the login limits with an invented address. It has to be run once on the real service, because only Render's own proxies can show that `FORWARDED_ALLOW_IPS` is right. You cannot log in from the same address for 15 minutes afterwards.

AI assistants connect to `https://<your-service>.onrender.com/mcp`.

## Deploying a new version

Automatic deploys are off. Push, then choose **Manual Deploy > Deploy latest commit** in Render. Missing migrations are applied at the start. The old version stays online until the new one answers `/api/health`, so for about a minute both use the database.

Because of that, and so that a rollback works, a migration must keep the previous version working: add columns and tables first, and remove old ones only in a later release.

Before a deploy with a migration, create a branch of the database in Neon (**Branches > New branch**). It is a copy to return to.

## Rolling back

**The new version does not start.** Do nothing: Render keeps the old one online. The log says why.

**The new version is live, but broken:**

1. In Render, open **Events** or **Deploys**, choose the last good deploy and press **Rollback**. The free plan keeps old builds for 7 days, and at most 5. After that, revert the commit and deploy again.
2. Leave the database as it is. The older version notices that the database is newer, changes nothing and starts.
3. Run the check from step 4 again.

**Never use `alembic downgrade` in production.** It deletes columns and tables with their data.

**Data was damaged:** in Neon, restore the branch to a time before the damage. The free plan goes back 6 hours. Or connect the service to the branch made before the deploy by changing `POSTGRES_HOST`. Everything saved since then is lost.

**A secret leaked:** replace it where it was created, then change it in Render under **Environment**, which restarts the service. A new `JWT_SECRET` logs everyone out.

## What the free plans allow

| Limit | Value | Measured use |
| --- | --- | --- |
| Render memory | 512 MB | About 120 MB at rest, 360 MB at most under load |
| Render CPU | 0.1 of one CPU | Start 40 seconds. A login or signup takes 2 to 3 seconds |
| Render sleep | After 15 minutes without a request | The next visitor waits about a minute |
| Render hours | 750 a month for all free services | One service can stay awake all month |
| Neon storage | 1 GB | 9 MB with the dataset |
| Neon compute | 100 CU-hours a month: 400 hours at the smallest size | See below |

The measured values come from the production image in Docker with the same memory and CPU limits, not from Render itself.

- **Do not keep the service awake with a pinging service.** While it is awake, the order simulator asks the database every 5 seconds, so Neon cannot sleep either. All day and night, its free hours would be used up after about 17 days.
- **One instance only.** Conversations and login limits are in memory. After a sleep, restart or deploy, open conversations are gone. Accounts, carts and orders stay.
- **The language model** has its own free limits, shared by all users. Google may use free conversations to improve its products.
- For a demo without waiting, open the website a few minutes before, or choose the paid plan `0.5c-512mb` in `render.yaml`.

## Settings

`render.yaml` sets everything that Render needs. The [README](../README.md#configuration) explains each variable. These matter only in production:

| Variable | Purpose |
| --- | --- |
| `POSTGRES_SSLMODE` | `verify-full` in the image. Encrypts and checks the certificate |
| `FORWARDED_ALLOW_IPS` | Proxies whose `X-Forwarded-For` is believed. Never `*`. Compare the [Cloudflare addresses](https://www.cloudflare.com/ips/) now and then |
| `PORT` | Set by Render |
| `WEBSITE_DIR` | Folder with the built website. Set in the image |

## Problems

| What you see | Reason |
| --- | --- |
| `The user name or the password is wrong` | A mistake in `POSTGRES_USER` or `POSTGRES_PASSWORD` |
| `The certificate of the server could not be verified` | `POSTGRES_HOST` is wrong, or not the name that Neon shows |
| `It has no restaurants yet` | Step 2 was not done for this database |
| `421` from `/mcp` | The hostname is not in `MCP_ALLOWED_HOSTS` |
| `503` from `/api/health/db` | The database does not answer, or its free hours are used up |
| Genie says that no language model is available | The key is wrong, or the free limit is reached |

## Trying the image without deploying

With the local database from `compose.yaml` and your own `.env`:

```bash
docker run --rm --network host --env-file .env -e POSTGRES_SSLMODE=prefer -e PORT=8090 twiggy-genie
```

Then open <http://localhost:8090>. This uses your local data and applies missing migrations to it.
