# Going live with ClaimBridge

This is the checklist for turning the development copy into the real system. Work through it in order.
`python manage.py check --deploy` reports anything that is still missing (see step 6).

## 1. Production `.env`

Use these values on the server. Keep secrets out of Git.

```ini
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=<new long random value>          # python -c "import secrets; print(secrets.token_urlsafe(50))"
DJANGO_ALLOWED_HOSTS=yourdomain.pk,www.yourdomain.pk
DJANGO_CSRF_TRUSTED_ORIGINS=https://yourdomain.pk,https://www.yourdomain.pk
SITE_URL=https://yourdomain.pk                     # printed in every QR code, card and SMS link

POSTGRES_DB=postgres
POSTGRES_USER=<from Supabase>
POSTGRES_PASSWORD=<from Supabase>
POSTGRES_HOST=<Supabase session pooler host>
POSTGRES_PORT=5432
POSTGRES_SSLMODE=require

HMAC_SECRET_KEY=<keep the SAME value forever>      # changing it breaks CNIC matching for existing customers
FIELD_ENCRYPTION_KEY=<keep the SAME value forever> # changing it makes saved retailer API keys unreadable

EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com                          # or your provider
EMAIL_PORT=587
EMAIL_HOST_USER=<mailbox>
EMAIL_HOST_PASSWORD=<app password>                 # Gmail: an App Password, not your normal password
EMAIL_USE_TLS=true
DEFAULT_FROM_EMAIL=ClaimBridge <the same mailbox>

MESSAGING_MODE=live
VEEVO_SMS_URL=https://api.veevotech.com/v3/sendsms

DJANGO_SECURE_COOKIES=true
DJANGO_SSL_REDIRECT=true
```

`SITE_URL` must be final before real sales: QR stickers that are already printed keep the address they were
printed with.

## 2. Install

```bash
pip install -r requirements.txt     # includes WhiteNoise and the production web server
python manage.py migrate
python manage.py collectstatic --noinput
```

## 3. Remove old demo data

```bash
python manage.py remove_demo        # shows what would be deleted
python manage.py remove_demo --yes  # deletes it permanently
```

Demo data is everything owned by an account whose email ends in `.example` (Nova Appliances, City
Electronics, their products, sales, customers and claims, and `admin@claimbridge.example`). Real businesses
are never touched. The demo-data generator has been removed from the code, so demo data cannot come back.

## 4. Create the real platform admin

```bash
python manage.py createsuperuser
```

Sign in at `/admin/`. New manufacturers and retailers register at `/accounts/register/`, confirm their email,
and wait. Activate each one in *Admin → Organizations → Activate selected businesses*; the owner gets an email.

## 5. Run the site

Linux host:

```bash
gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 3
```

Windows server:

```bash
waitress-serve --listen=0.0.0.0:8000 config.wsgi:application
```

Put HTTPS in front of it (the hosting platform's HTTPS, Nginx or Caddy). The app expects the proxy to send
`X-Forwarded-Proto: https`.

Uploaded logos, product photos and claim files are saved in the `media/` folder. Keep that folder on
persistent storage and include it in backups together with the database.

## Deploying on Vercel

The repository is ready for Vercel: `vercel.json` (30-second function limit), `.python-version` (3.12),
`.vercelignore` (keeps `.env`, `venv/` and `media/` out of the upload). Vercel detects `manage.py`, uses
`config.wsgi.application`, runs `collectstatic` itself and serves the CSS/JS/images from its CDN, so steps 2
(collectstatic) and 5 (gunicorn) above are not needed there.

**1. Uploaded files go to Supabase Storage.** Vercel's disk is read-only and temporary, so logos, product
photos and claim attachments must be stored in a bucket:

- Supabase dashboard → Storage → *New bucket* → name `claimbridge-media`, **Public: off**.
- Storage → *S3 Configuration* (or Settings → Storage) → enable the S3 connection and create an
  **access key**. Copy the endpoint, the region, the access key ID and the secret.

**2. Database connection for serverless.** Use Supabase's **Transaction pooler** (Connect → Transaction
pooler, port `6543`) and set `POSTGRES_POOLER=transaction` and `POSTGRES_CONN_MAX_AGE=0`.

**3. Environment variables** (Vercel → Project → Settings → Environment Variables, for *Production* and
*Preview*). Everything from step 1 of this file, plus:

```ini
POSTGRES_HOST=aws-1-eu-west-1.pooler.supabase.com   # transaction pooler host
POSTGRES_PORT=6543
POSTGRES_POOLER=transaction
POSTGRES_CONN_MAX_AGE=0

MEDIA_STORAGE=s3
S3_BUCKET=claimbridge-media
S3_ENDPOINT_URL=https://<project-ref>.storage.supabase.co/storage/v1/s3
S3_REGION=<region from the S3 page, e.g. eu-west-1>
S3_ACCESS_KEY_ID=<access key id>
S3_SECRET_ACCESS_KEY=<secret access key>
```

`DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` only need your own domain: the `*.vercel.app`
addresses of each deployment are added automatically. Set `SITE_URL` to the final domain (or the
`https://<project>.vercel.app` address if you have no domain yet).

**4. Deploy.** Push the branch to GitHub and import it in Vercel (or run `vercel deploy` in the project
folder). Run migrations and `remove_demo` from your laptop against the same Supabase database; Vercel does
not run them.

**5. Check.** Locally, with the production values in `.env`, `python manage.py check --deploy` should show no
`claimbridge.W00x` warnings. `W008` means uploads would be lost on Vercel.

## 6. Final check

```bash
python manage.py check --deploy
```

ClaimBridge adds its own go-live warnings (`claimbridge.W001` to `W007`): a local `SITE_URL`, messaging not
`live`, platform email not sent, a missing encryption key, local-only allowed hosts, missing CSRF origins and
demo accounts still present. Fix each one until only Django's HSTS subdomain/preload notes remain.

Then do one real test: register a business, activate it, make a sale with your own phone number, and confirm
the SMS and the warranty email arrive.
