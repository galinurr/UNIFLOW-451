# Deploying UniFlow to Vercel

Vercel finds `app.py` (it exposes `app`) and runs the whole Flask app as one Vercel Function.
You don't need a `vercel.json`, a build command or Docker. Docker stays for local development.

## What changed for Vercel (already in the code)

| Problem on Vercel | What we did |
|---|---|
| Request bodies over 4.5 MB are rejected by Vercel before Flask runs (raw 413 page) | On Vercel the limits are 4 MB per file and 4.4 MB per request (`config.upload_limits()`). The browser checks the size before uploading. A 413 from the proxy shows a normal "file too large" message. Hints now show the real limit instead of a hard-coded "20 MB". |
| Many short-lived function instances open DB connections | Pool of 1 (+2 overflow) per instance, recycled every 280 s (`config.engine_options()`). Use Neon's **pooled** URL. |
| HTTPS is terminated by Vercel's proxy | `ProxyFix` is on when `VERCEL` is set, so generated URLs are `https://`. |
| No `docker/entrypoint.sh` on Vercel, so migrations don't run on deploy | Run `flask db upgrade` from your laptop against the cloud DB (step 3). |
| SMTP might be blocked or flaky on a host | Gmail SMTP on port 587/465 works on Vercel (only port 25 is blocked). Plan B: `MAIL_BACKEND=brevo` sends the same email over HTTPS. |
| Real Gmail App Password was inside `.env.example` / `.env.gmail.example` | Removed. **Revoke that App Password** (step 0). |
| Secrets/tests uploaded with the app | `.vercelignore` excludes `.env`, tests, Docker files, reports. |

The app never writes to disk: files are stored in Postgres, so Vercel's read-only filesystem is fine.

## 0. Revoke the leaked Gmail App Password

Google Account → Security → 2-Step Verification → App passwords → delete the old one, create a new one.
Put the new one only in Vercel's environment variables, never in a file in the repo.

## 1. Database (Neon, free)

Vercel dashboard → **Storage → Create → Neon (Postgres)** (or neon.tech directly). Pick a region
close to your Vercel function region (e.g. Frankfurt `fra1` + Neon `eu-central-1`).
Copy two connection strings:
- **pooled** (host contains `-pooler`) → for the app (`DATABASE_URL` in Vercel)
- **direct** (no `-pooler`) → for migrations from your laptop

`postgres://` / `postgresql://` URLs are fine; `config.normalize_db_url()` adds the driver.

## 2. Push the code to GitHub

Check that `.env` is **not** committed (`git status` should not show it).

## 3. Create the tables + seed accounts (from your laptop, once and after every new migration)

```bash
export APP_ENV=production
export DATABASE_URL="postgresql://...DIRECT-neon-url...?sslmode=require"
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export SEED_STAFF_PASSWORD='...'  SEED_ADMIN_PASSWORD='...'
flask --app app db upgrade
flask --app app seed
```

## 4. Import the project in Vercel

vercel.com/new → import the repo → Framework is detected as **Flask** → add the environment variables below → Deploy.

| Variable | Value |
|---|---|
| `APP_ENV` | `production` |
| `SECRET_KEY` | random, 64 hex chars (the same one every deploy, or all users get logged out) |
| `DATABASE_URL` | Neon **pooled** URL |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | as locally |
| `UNIVERSITY_NAME`, `STUDENT_EMAIL_DOMAIN` | e.g. `SDU University`, `sdu.edu.kz` |
| `MAIL_BACKEND` | `smtp` |
| `MAIL_SERVER` / `MAIL_PORT` | `smtp.gmail.com` / `587` |
| `MAIL_USE_TLS` / `MAIL_USE_SSL` | `true` / `false` |
| `MAIL_USERNAME` | the Gmail address |
| `MAIL_PASSWORD` | the **new** 16-letter App Password |
| `MAIL_FROM` | `UniFlow <the-gmail-address>` |
| `MAIL_SUPPRESS_DOMAINS` | `example.com,uniflow.edu` (default; demo addresses go to the log) |

If you change a variable later, redeploy so it takes effect.

## 5. Check it

1. Register with a real email address. The 6-digit code should arrive.
2. Vercel → Project → **Logs**. SMTP errors are logged there, and so are emails to suppressed demo addresses.
3. Upload a PDF under 4 MB. A bigger file should get the "exceeds the maximum size" message.

## If the verification email doesn't arrive (plan B, no code change)

1. Create a free Brevo account → **Senders** → add and verify your Gmail address.
2. **SMTP & API → API keys** → create a key.
3. In Vercel set `MAIL_BACKEND=brevo`, `BREVO_API_KEY=<key>`, `MAIL_FROM=UniFlow <verified-address>`. Redeploy.

## Limits to know for the defense

- Uploads: 4 MB per file and 4.4 MB for all files of one request together. A 3-page phone scan is usually under 4 MB. Large scans should be compressed first.
  Vercel has a beta opt-in `VERCEL_SUPPORT_LARGE_REQUEST_BODY=1` (20 MiB). It needs higher function memory, which may require a paid plan. The app reads that variable and raises its limits automatically.
  `MAX_UPLOAD_MB` / `MAX_REQUEST_MB` override the limits by hand.
- One request may run up to 300 s on the Hobby plan. Gemini calls time out after 20 s, so this is not a concern.
- The first request after some idle time is slower (cold start). That is normal.
