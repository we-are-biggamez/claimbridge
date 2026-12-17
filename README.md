# ClaimBridge

ClaimBridge is a warranty registration and claims platform for Pakistan's consumer-electronics trade.
Manufacturers publish product models and allocate stock to approved retailers. Retailers register every
unit they sell at a point-of-sale screen. Each sold unit gets a unique 12-digit **unit ID**, a QR sticker
and a warranty card. Customers scan the QR code, prove ownership with their CNIC and a one-time code,
download their warranty card and submit claims. Home deliveries are confirmed by an OTP that only the
customer receives, and only then does the warranty start.

Built from the _ClaimBridge Final MVP PRD v4.0_ (16 Dec 2026) and the partial ClaimBridge Figma file.

## Technology

| Layer     | Technology                                                                                       |
| --------- | ------------------------------------------------------------------------------------------------ |
| Backend   | Python 3.12+, Django 5.2 (ORM, auth, forms, templates, admin)                                    |
| Database  | PostgreSQL 14+ (foreign keys, unique and check constraints, indexes, row locks)                  |
| Frontend  | Django templates, HTML5, one hand-written CSS design system, vanilla JavaScript (fetch for AJAX) |
| Documents | `qrcode` + Pillow (PNG), ReportLab (PDF)                                                         |
| Messaging | SMTP email (Django), Veevo Tech SMS API over HTTPS (`requests`)                                  |
| Secrets   | Environment variables in a `.env` file (never committed)                                         |

No JavaScript framework, no Firebase/Supabase, no SQLite.

## Quick start (local development)

### 1. Prerequisites

- Python 3.12 or newer
- PostgreSQL 14 or newer, running locally

### 2. Create the database

```bash
# Linux/macOS (adapt for Windows pgAdmin if you prefer a GUI)
sudo -u postgres psql -c "CREATE USER claimbridge WITH PASSWORD 'choose-a-password' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE claimbridge OWNER claimbridge;"
```

`CREATEDB` lets `manage.py test` create its temporary test database.

### 3. Install and configure

```bash
cd claimbridge
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
```

Open `.env` and set at least `POSTGRES_PASSWORD`, `DJANGO_SECRET_KEY`, `HMAC_SECRET_KEY` and
`FIELD_ENCRYPTION_KEY`. Each line in `.env.example` shows the command that generates a value.

### 4. Create tables and the platform admin

```bash
python manage.py migrate
python manage.py createsuperuser     # the ClaimBridge platform admin (signs in at /admin/)
python manage.py runserver
```

Open <http://127.0.0.1:8000>.

### 5. First steps

1. Register a manufacturer and a retailer at `/accounts/register/` and confirm both email addresses.
2. New businesses are **pending activation**: sign in to `/admin/`, open _Organizations_, tick them and run
   _Activate selected businesses_ (or tick _Is active_ and save). The owner is emailed.
3. As the manufacturer: add products, approve the retailer's connection request, allocate stock.
4. As the retailer: save the Veevo Tech SMS key and SMTP details under _Integrations_, then sell from
   _Point of sale_.

Passwords need at least 10 characters. With `MESSAGING_MODE=simulate` (local testing only) SMS and email are
not sent; they appear in **Dev outbox** (`/integrations/outbox/`) so the delivery and customer codes can be
tested without an SMS account.

The interface follows the Figma file _ClaimBridge – MVP Product Design v4.0_; see `DEVELOPMENT_PROGRESS.md`.

## Going live

See **[DEPLOYMENT.md](DEPLOYMENT.md)**: production `.env`, `collectstatic`, `python manage.py remove_demo --yes`
to delete any old demo data, creating the real admin, running with gunicorn/waitress, and
`python manage.py check --deploy`, which lists any go-live setting that is still missing.

## Running the tests

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
```

The test suite (83 tests) runs on a temporary PostgreSQL database that Django creates and deletes. It covers
registration and verification, role restrictions, data isolation, partnerships, stock, the sale transaction
(multi-product carts, price and profit snapshots, and a real two-thread race for the last unit), unit-ID collisions, documents, delivery OTP, the
customer portal and the claims lifecycle.

## Main URLs

| URL                                         | Who             | Purpose                                                       |
| ------------------------------------------- | --------------- | ------------------------------------------------------------- |
| `/`                                         | public          | Landing page (also `/setup-guide/`, `/privacy/`, `/contact/`) |
| `/accounts/register/`, `/accounts/login/`   | public          | Business registration and sign-in                             |
| `/dashboard/`                               | business        | Role-specific dashboard                                       |
| `/catalog/products/`, `/catalog/inventory/` | manufacturer    | Products, categories, stock allocation                        |
| `/accounts/partners/`                       | manufacturer    | Retailer connection requests                                  |
| `/accounts/manufacturers/`                  | retailer        | Discover manufacturers, request a connection                  |
| `/sales/new/`                               | retailer        | Point of sale (product list, search, cart)                    |
| `/sales/bills/`                             | retailer        | Bills & profit; each bill prints cards, stickers and the bill |
| `/dashboard/reports/`                       | both            | Reports (retailer: sales, cost, profit)                       |
| `/sales/`                                   | both            | Registered units                                              |
| `/deliveries/`                              | both            | Home deliveries                                               |
| `/warranties/claims/`                       | both            | Claims (manufacturer decides, retailer follows)               |
| `/integrations/`                            | retailer        | Veevo Tech SMS and SMTP settings, message log                 |
| `/p/<unit id>/`                             | public          | Customer product page (QR target)                             |
| `/d/<token>/`                               | delivery person | Private handover page                                         |
| `/admin/`                                   | staff           | Django Admin                                                  |

## Going to production (summary)

1. Set `DJANGO_DEBUG=false`, a strong `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
   `DJANGO_CSRF_TRUSTED_ORIGINS`, `SITE_URL` (https), `HMAC_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`.
2. Use the SMTP email backend and `MESSAGING_MODE=live`; each retailer saves their own Veevo Tech key
   and SMTP details under _Settings → Integrations_.
3. Run `python manage.py collectstatic`, serve with a WSGI server (e.g. gunicorn) behind HTTPS,
   and serve `/static/` from the web server. Uploaded files under `media/` need a persistent disk.
4. Run `python manage.py check --deploy`. The only remaining warnings are HSTS subdomains/preload,
   which depend on your domain and are left off deliberately.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md): apps, data model, key flows, security design
- [CODE_GUIDE.md](CODE_GUIDE.md): where everything lives and how to read the code
- [VIVA_GUIDE.md](VIVA_GUIDE.md): explanations and likely examiner questions
- [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md): status, decisions, test results, known limits
