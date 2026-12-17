# ClaimBridge architecture

## 1. Shape of the system

ClaimBridge is a **modular Django monolith**: one Django project (`config/`) and one deployable web
application, split into apps that each own one business area. Pages are rendered on the server with
Django templates; JavaScript only improves them (toasts, modals, the POS product list and cart, OTP boxes). Every rule that
matters is enforced on the server and, where possible, also in PostgreSQL.

```
Browser ──HTTP──► Django (config/urls.py)
                     │
   ┌─────────────────┼───────────────────────────────────────────────┐
   │ core      accounts   catalog   sales   warranties   deliveries  │
   │ portal    integrations   dashboard                               │
   └─────────────────┼───────────────────────────────────────────────┘
                     ▼
               PostgreSQL  ◄── constraints, indexes, row locks
                     │
   Veevo Tech SMS API (HTTPS)   Retailer / platform SMTP servers
```

## 2. Apps

| App | Responsibility | Main files |
|---|---|---|
| `core` | Shared helpers: crypto (HMAC, Fernet), CNIC/phone normalisation, access decorators, rate limiting, date maths, template tags, error pages, landing page, go-live checks, old-demo-data cleanup | `crypto.py`, `identifiers.py`, `access.py`, `ratelimit.py`, `templatetags/ui.py` |
| `accounts` | Custom email-login `User`, `Organization` (manufacturer or retailer), `Partnership`; registration, email verification, login, password reset, profile, connection workflow | `models.py`, `services.py`, `views.py` |
| `catalog` | `Category`, `ProductModel` (SKU, price to retailer, retail price), `RetailStock`, `StockMovement` (with the price at allocation); allocation and adjustment | `services.py` |
| `sales` | `Customer`, `Order` (the bill), `Sale` (one unit, its own unit ID); cart POS, product search API, bills & profit, sales history, printable documents | `services.py` (`register_order`) |
| `warranties` | `Warranty` snapshot, `Claim`, `ClaimEvent`; claims workflow; QR / card / sticker generation | `services.py`, `documents.py` |
| `deliveries` | `DeliveryContact`, `Delivery`, `OTPChallenge`; dispatch, handover OTP, public agent page | `services.py`, `otp.py` |
| `portal` | Public customer pages: product page, CNIC + OTP verification, private warranty page, claims | `views.py` |
| `integrations` | Retailer's encrypted SMS/SMTP settings, `MessageAttempt` log, developer outbox | `services.py` |
| `dashboard` | Role dashboards, the manufacturer report (units and sales value) and the retailer report (sales, cost, profit) | `services.py` |

Business logic lives in each app's **`services.py`**, not in views. Views handle HTTP (forms, messages,
redirects); services change data inside transactions and raise a friendly error (`SaleError`,
`StockError`, `ClaimError`, …) when a rule is broken. This keeps the rules testable without a browser.

## 3. Data model

```
User 1──1 Organization (role = manufacturer | retailer)
Organization(manufacturer) 1──* Partnership *──1 Organization(retailer)
Organization(manufacturer) 1──* Category 1──* ProductModel
ProductModel 1──* RetailStock *──1 Organization(retailer)   RetailStock 1──* StockMovement
Organization(retailer) 1──* Customer 1──* Order 1──* Sale *──1 ProductModel
Sale 1──1 Warranty 1──* Claim 1──* ClaimEvent
Order 1──* Delivery *──1 DeliveryContact      Delivery/Sale 1──* OTPChallenge
Organization(retailer) 1──1 RetailerMessagingSettings, 1──* MessageAttempt
```

**Order vs Sale.** An `Order` is one checkout at the counter: one customer, one payment, one handover
(pickup or one delivery) and one printed bill (`INV-000123`). It holds one `Sale` row **per physical
unit**, so 2 fans + 1 washer = 1 order with 3 sales, 3 unit IDs, 3 QR stickers and 3 warranties.
A warranty, claim or portal lookup is always about one unit, never the whole bill.

**Prices and profit.** The manufacturer sets two prices on each product: `trade_price` (*price to
retailer*, what the shop pays the manufacturer) and `retail_price` (suggested price for the customer,
pre-filled in the POS). Each `Sale` stores `selling_price` (what the customer actually paid for that unit)
and `unit_cost` (the trade price **copied at the moment of sale**), so later price changes never rewrite
history. Retailer profit = `selling_price − unit_cost`; `Order.total_amount` / `total_cost` are the sums.
Allocations store `StockMovement.unit_price` too, so the manufacturer sees the value of stock supplied.
On screen, cost, profit and sales totals are wrapped by the `|secret` template filter and show as
“PKR •••••” until the owner presses the eye button in the top bar (per browser tab, auto-hides after
2 minutes). ClaimBridge records prices; it does not take payments, calculate tax or settle money between businesses.

### Integrity rules enforced by PostgreSQL

| Constraint | Table | Rule |
|---|---|---|
| `unique_open_partnership` | Partnership | at most one pending/approved connection per pair (conditional unique) |
| `unique_sku_per_manufacturer` | ProductModel | SKU unique within one manufacturer |
| `warranty_months_range` | ProductModel | 1–120 months |
| `unique_stock_per_retailer_product` | RetailStock | one stock row per retailer and product |
| `stock_available_not_negative` | RetailStock | `available >= 0` |
| `stock_counters_consistent` | RetailStock | `available = allocated - sold` |
| `unique_customer_per_retailer` | Customer | one customer per retailer and CNIC digest |
| `unit_id` UNIQUE + `unit_id_is_12_digits` | Sale | globally unique 12-digit text |
| `idempotency_key` UNIQUE | Order (and Sale) | the same POS form cannot create two bills |
| `selling_price_not_negative` | Sale | price >= 0 |
| `product_prices_not_negative` | ProductModel | both prices >= 0 |
| `order_totals_not_negative` | Order | totals >= 0 |
| `warranty_dates_consistent` | Warranty | both dates empty, or end after start |
| `one_open_delivery_per_order` | Delivery | at most one pending/assigned delivery per bill |
| `otp_target_matches_purpose` | OTPChallenge | delivery codes point to a delivery, portal codes to a sale |
| `one_open_claim_per_warranty` | Claim | at most one submitted/in-review claim |
| `rejected_claim_needs_reason` | Claim | a rejected claim must have a note |

`PROTECT` foreign keys stop sales, customers and claims from disappearing when a related row is deleted.
Indexes cover the list pages (`retailer, -created_at`, `product, -created_at`, status columns).

## 4. Key flows

### 4.1 Registering a sale (`sales/services.py::register_order`)

The POS page lists the shop's stock (search by name, model, SKU or barcode via
`GET /sales/api/lookup/`). The cashier adds products to a cart, changes quantities, and may lower a
price (a discount). The cart is sent as one hidden JSON field, `items = [{product, qty, price}]`, which
`POSForm.clean_items` checks against the shop's own stock. Then one `transaction.atomic()` block:

1. Return the existing order if this `idempotency_key` was already used (double click / refresh).
2. Check every product is active and its manufacturer partnership is **approved**.
3. `SELECT … FOR UPDATE` every stock row in the cart (in id order, so two cashiers cannot deadlock),
   refuse if any `available < qty`, then subtract. A second cashier selling the last unit waits for the
   lock and then sees 0.
4. Create or update the `Customer` (CNIC stored only as an HMAC digest plus last 4 digits).
5. Create the `Order`, then for **each unit**: a `Sale` with a random 12-digit ID from `secrets` (a
   savepoint retries on the rare collision), `unit_cost = trade_price`, a `StockMovement` and a
   `Warranty` snapshot (pickup: active today; delivery: pending).
6. Save the order totals and, for home delivery, one `Delivery` for the whole order.

`register_sale` is kept as a one-unit shortcut used by tests.

SMS and email are sent **after** the transaction commits, so a provider outage never undoes a sale; the
delivery simply stays *Pending* with the error shown for retry.

### 4.2 Home delivery handover

1. Retailer dispatches to a delivery contact: a random 256-bit link token is SMSed; only its SHA-256
   digest is stored, with a 24-hour expiry. Re-dispatching replaces the digest and invalidates old codes.
2. At the door the delivery person taps *Send code*. The customer receives a 6-digit OTP (HMAC-hashed in
   the database, 5-minute expiry, 5 attempts, 60 s resend cooldown, 5 sends / 15 failures per 30 min).
3. The customer reads the code to the delivery person, who enters it. `confirm_handover` locks the
   delivery row, verifies the code, marks it *Delivered* and activates the warranty of **every unit on
   the bill** from today.

### 4.3 Customer portal

`/p/<unit id>/` is public and shows only product, seller and warranty status. Private pages need:
CNIC match (constant-time digest comparison, generic error, IP and per-unit throttling) → OTP to the
registered mobile (or email) bound to the browser session (`session_ref`) → 30 minutes of access for that
unit only. The customer can then download the card, and submit/track claims.

### 4.4 Claims

`submitted → in_review → resolved | rejected` (manufacturer may also resolve/reject directly from
submitted). Allowed transitions are listed in `Claim.ALLOWED_TRANSITIONS`; every change writes a
`ClaimEvent` for the timeline. Only the product's manufacturer can change status.

## 5. Security design

| Concern | Implementation |
|---|---|
| Secrets | `.env` via python-dotenv; settings refuse to start in production without `DJANGO_SECRET_KEY`, `HMAC_SECRET_KEY`, `FIELD_ENCRYPTION_KEY` |
| Passwords | Django PBKDF2 hashing and password validators |
| Login abuse | 5 failed logins per IP+email per 15 minutes |
| Email ownership | Signed one-time verification link before first login |
| Roles | `manufacturer_required`, `retailer_required`, `business_required` decorators (`core/access.py`) → 403 |
| Object-level access | Every query filters by `request.org`; another organisation's object gives 404 |
| CSRF / XSS / clickjacking | Django CSRF middleware, auto-escaping templates, `X-Frame-Options: DENY` |
| Open redirects | `next` values checked with `url_has_allowed_host_and_scheme` (`safe_next`) |
| Personal data | CNIC never stored in clear (HMAC + last 4); phones/emails masked in SMS logs; delivery page omits CNIC |
| Third-party secrets | Retailer SMS keys and SMTP passwords encrypted with Fernet; only masked values displayed |
| OTP | HMAC-hashed, purpose- and target-bound, expiry, attempt and send limits, single use |
| Uploads | Real image/PDF type checks with Pillow and a 5 MB limit; claim attachments served only through an authorised view |
| Media | Only logos and product photos are public; everything else needs a permission check |
| Duplicate submissions | Idempotency key on sales, disabled submit buttons, DB unique constraints |
| Production cookies | Secure, HttpOnly session cookies, HSTS and SSL redirect when `DEBUG=false` |

## 6. Messaging modes

`MESSAGING_MODE=simulate` (default in development) records each SMS/email in `MessageAttempt` with its
body and shows it in **Dev outbox**; nothing leaves the machine. `live` posts SMS to Veevo Tech
(`VEEVO_SMS_URL`) with the retailer's own key, and sends email through the retailer's SMTP server.
Message bodies are not stored in live mode.

## 7. Frontend

`templates/base.html` → three layouts (`layouts/app.html` for dashboards, `auth.html`, `portal.html`).
Reusable pieces live in `templates/components/` (sidebar, topbar, form field, empty state, pagination…).
`static/css/app.css` implements the Figma design tokens (navy `#0F172A`, teal `#0D9488`, Manrope headings,
Inter body). `static/js/app.js` provides behaviour through `data-*` attributes, so templates need no inline
scripts. `static/js/pos.js` loads the product list with `fetch`, keeps the cart, works out the total as the cashier
types (never cost or profit: the customer can see that screen), and writes the cart into the hidden `items` field on submit.
