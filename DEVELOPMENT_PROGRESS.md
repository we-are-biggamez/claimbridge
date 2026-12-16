# ClaimBridge development progress

Last updated: 16 Dec 2026

## Status

**MVP complete and tested locally.** All PRD v4.0 MVP modules are implemented on Django 5.2 + PostgreSQL 16,
the automated test suite passes, and the main flow was exercised end to end in a real browser.

## Completed modules

| Module | PRD | State |
|---|---|---|
| Registration (manufacturer / retailer), email verification, login with throttling, logout, password reset, password change, business profile with logo | FR-01 | Done |
| Manufacturer ↔ retailer connections: discover, request with message, approve / reject with note, revoke, withdraw, history | FR-01 | Done |
| Categories, product models (SKU, barcode, image, warranty months, coverage terms), activate / deactivate | FR-02 | Done |
| Stock allocation to approved retailers, adjustments with reason, movement history, retailer stock view | FR-02 | Done |
| POS: manufacturer select, live SKU/barcode lookup (fetch), customer details with consent, cash / bank transfer, pickup / delivery, delivery person assignment | FR-03 | Done |
| Atomic sale with row lock, random unique 12-digit unit ID with retry, idempotency key | FR-03 | Done |
| QR code, warranty card and QR sticker as PNG and PDF; printable receipt; warranty email | FR-03 | Done |
| Warranty snapshot, activation rules (pickup now, delivery after OTP), expiry | FR-04 | Done |
| Deliveries: dispatch private link by SMS, resend / reassign, cancel, new delivery after cancel, delivery contacts | FR-05 | Done |
| Customer portal: public product page, CNIC + OTP (SMS or email), 30-minute private access, card download, close session | FR-06 | Done |
| Delivery person page: send code to customer, verify OTP, confirmation page | FR-07 | Done |
| Claims: submit with photo/PDF, one open claim per warranty, manufacturer review / resolve / reject with reason, timeline, retailer read-only view | FR-08/09 | Done |
| Retailer messaging settings (Veevo Tech SMS key, SMTP), encrypted, test buttons, message log, developer outbox | FR-10 | Done |
| Dashboards for both roles, manufacturer report (30 / 90 / 365 days) | FR-11 | Done |
| Django Admin for all models | — | Done |
| Demo data command `seed_demo` | — | Removed for the live system (16 Dec 2026); `remove_demo` deletes old demo data |
| Documentation: README, ARCHITECTURE, CODE_GUIDE, VIVA_GUIDE, this file | — | Done |
| UI rebuilt to match the Figma file *ClaimBridge – MVP Product Design v4.0* (see below) | — | Done |

## Test results (actually executed)

| Check | Command | Result |
|---|---|---|
| System check | `python manage.py check` | No issues |
| Migrations up to date | `python manage.py makemigrations --check --dry-run` | No changes detected |
| Deploy check (production env vars) | `python manage.py check --deploy` | 2 warnings: HSTS include-subdomains and preload (deliberately off, domain-specific) |
| Automated tests | `python manage.py test --noinput` | **66 tests, all passed** (≈40 s on PostgreSQL 16) |
| Static analysis | `pyflakes` over all non-migration code | Clean |
| Page crawl (Django test client) | every manufacturer (29) and retailer (33) page | All 200/302; expected 403/404 for cross-role and other-organisation URLs |
| Browser end-to-end (Playwright + Chrome) | POS sale with delivery → link → wrong OTP → right OTP → portal wrong CNIC → right CNIC → OTP → claim → card PDF → manufacturer reject without reason (blocked) → resolve | Passed, no JavaScript console errors |
| Responsive check | 26 pages at 390 px and 768 px | No horizontal overflow after fixes |
| Re-run after the Figma rework (16 Dec 2026) | all of the above | 66 tests passed; crawl, end-to-end and width checks passed with the same expected 403/404s; no console errors on any screenshotted page |

Test coverage by area: accounts (registration, verification, throttling, open redirect, roles, data
isolation, partnership workflow), catalog (allocation, adjustment, DB constraints, SKU uniqueness, product
form, SKU lookup API), sales (stock, unit ID format and collision retry, idempotency, out of stock,
revoked partnership, CNIC privacy, POS validation, documents, cross-retailer 404, two-thread last-unit race),
deliveries (dispatch, correct/wrong/expired/locked/reused code, re-dispatch, cancel, expired link, foreign
contact), portal (public page privacy, gating, CNIC, OTP, session binding, claim, close session),
warranties (end-date maths, leap years, expiry, claim rules, transitions, rejection reason, isolation).

## Bugs found and fixed during testing

- Delivery person saw "Link not found" after a correct OTP → link digest is now kept (read-only) after
  delivery or cancellation.
- Open redirect through the hidden `next` field on three POST views → added `core.access.safe_next`.
- `register_sale` trusted callers to pass a normalised CNIC → it now normalises itself.
- Mobile dashboard overflowed horizontally at 390 px (CSS grid `1fr` minimum) → `minmax(0, 1fr)`.
- Unordered pagination warnings, topbar menu visible on desktop, icon overlap in selects.

## Independent decisions

- **Code location:** the project lives in the ClaimBridge project files (`claimbridge/` folder and a zip),
  because no Git repository was provided.
- **Figma gaps:** only the design system, public site and four manufacturer screens existed in Figma. All
  other screens were designed in code with the same tokens (navy #0F172A, teal #0D9488, soft teal #F0FDFA,
  canvas #F8FAFC, Manrope / Inter) and the same components.
- **One owner account per organisation** (as in the PRD MVP); staff sub-accounts are future work.
- **Messaging modes:** `simulate` by default so the system is fully demonstrable without paid SMS; `live`
  uses each retailer's own Veevo Tech key and SMTP server.
- **Privacy:** manufacturers see only the customer's name; contact details and masked CNIC stay with the
  selling retailer.
- **Documents generated on demand** instead of stored files: always current and nothing to clean up.
- **Rate limiting** uses Django's database cache so it works across processes without Redis.

## Figma design rework (16 Dec 2026)

The interface was rebuilt to follow the Figma file *ClaimBridge – MVP Product Design v4.0*. Functionality was
kept; tests were re-run afterwards (see the table above).

- **Design system** (`static/css/app.css`): Figma colour tokens (navy 900, slate, teal 600/700/50, status
  tints), Manrope headings / Inter body, radii 8 / 12 / 24 px, elevations, 3 px teal focus ring, 40 px buttons,
  44 px inputs, 56 px table rows, 64 px top bar.
- **App shell**: white sidebar with organisation card, *Workspace* navigation with counters, profile and
  sign-out at the foot; top bar with search, Help menu and a notifications bell.
- **Public site**: landing page (hero with product photo and floating cards, categories, how it works,
  features, product ID / QR section, lookup band, footer), new pages Setup guide, Privacy and Contact.
- **Auth**: log-in and registration with a photo panel; role choice cards; three-section registration form
  with live title; *Registration received* page.
- **Manufacturer screens**: Overview (stats, partner stock by SKU, needs attention, activity timeline,
  recent sales), product catalogue grid/table, product details, add/edit product with live preview.
- **Other screens**: product lookup result / not found, print documents toolbar (warranty card, QR sticker,
  sale receipt), customer portal header, renamed pages to match the design (Point of sale, Stock allocation,
  Stock movements, Retailer requests, Manufacturers, Warranties, Profile settings).
- **Behaviour changes that came with the design**:
  - Registration asks for business name, contact email, phone, city, logo, address and (manufacturers)
    warranty support contacts. New businesses stay **pending activation** until the platform admin uses the
    *Activate selected businesses* action in Django Admin, which emails the owner.
  - `Organization.legal_name` added (migration `accounts/0002_organization_legal_name`).
  - Minimum password length is now 10 characters.
  - (since removed) `seed_demo` created the Nova catalogue from the design (pedestal fans, washer, refrigerator, AC,
    microwave draft) with product photos from `static/img/photos/`.

## Known limitations

- The Veevo Tech request format (`hash`, `receivernum`, `sendernum`, `textmessage` posted to
  `VEEVO_SMS_URL`) follows Veevo Tech's published v3 API style but could not be verified against a live
  account. Test it with *Settings → Integrations → Send test SMS* before going live.
- SMS and email are sent during the web request (no background queue). A slow provider makes that request
  slower; failures are recorded and can be retried.
- No returns, refunds or stock restoration on cancelled deliveries (out of MVP scope per PRD).
- Reports are on-screen only (no CSV export).

## Next steps

1. Run against a real Veevo Tech account and SMTP server in `live` mode.
2. Add a task queue (e.g. Celery or Django-Q) for messages.
3. Staff accounts per organisation with roles (cashier, manager).
4. CSV export for reports and sales history.
5. Deploy to a host with HTTPS and managed PostgreSQL.
