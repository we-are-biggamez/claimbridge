# ClaimBridge code guide

This guide explains where things are and how to read the code. Every Python module starts with a
docstring that explains its purpose, and the important functions explain *why* they do things, not only
*what* they do.

## 1. Folder map

```
claimbridge/
├── manage.py                 Django's command-line entry point
├── requirements.txt          Python packages
├── .env.example              Configuration template (copy to .env)
├── config/                   Project settings
│   ├── settings.py           Reads .env, database, security, OTP limits, messaging mode
│   └── urls.py               Top-level URL map, error handlers, public media
├── core/                     Shared helpers (no business tables)
│   ├── access.py             @manufacturer_required, @retailer_required, @business_required, safe_next
│   ├── crypto.py             HMAC digests, Fernet encryption, random URL tokens
│   ├── identifiers.py        CNIC / Pakistani mobile normalisation and masking, unit-ID grouping
│   ├── validators.py         Upload checks (real images, real PDFs, 5 MB)
│   ├── ratelimit.py          Small counter-based throttle on Django's database cache
│   ├── dates.py              add_months / warranty_end_date
│   ├── context_processors.py Values every template can use (current org, sidebar counts)
│   ├── templatetags/ui.py    {% icon %}, status badges, PKR formatting, unit-ID formatting
│   ├── testing.py            make_world() / sell() used by the test suite
│   └── management/commands/remove_demo.py Deletes old demo data (go-live)
├── accounts/  catalog/  sales/  warranties/  deliveries/  portal/  integrations/  dashboard/
│   ├── models.py             Tables and their constraints
│   ├── services.py           Business rules (transactions, checks)
│   ├── forms.py              Input validation
│   ├── views.py              HTTP: read form → call service → message → redirect/render
│   ├── urls.py               URL patterns of the app
│   ├── admin.py              Django Admin configuration
│   └── tests.py              Automated tests
├── templates/
│   ├── base.html             <html>, CSS/JS includes, toast area, confirm dialog
│   ├── layouts/              app.html (sidebar + topbar), auth.html, portal.html
│   ├── components/           Reusable pieces: sidebar, topbar, field, empty state, pagination…
│   └── <app>/                Page templates per app
└── static/
    ├── css/app.css           Design system (tokens, components, responsive rules)
    ├── js/app.js             Behaviour for data-* attributes (toasts, modals, confirm, OTP…)
    ├── js/pos.js             POS product list, search and cart (fetch + hidden JSON field)
    └── fonts/                Inter and Manrope (SIL Open Font License)
```

## 2. How a request flows (example: the POS)

1. The browser POSTs the form to `/sales/new/`.
2. `config/urls.py` → `sales/urls.py` → `sales.views.pos`.
3. `@retailer_required` (from `core/access.py`) checks login, verified business and the retailer role,
   and sets `request.org`.
4. `POSForm` (`sales/forms.py`) validates: the cart (`items`, a JSON list of product, quantity and
   price that `static/js/pos.js` wrote) only holds products this shop has in stock, CNIC has 13 digits,
   mobile is Pakistani, consent ticked, bank transfers have a reference, deliveries have an address.
5. The view calls `sales.services.register_order(...)`, which does everything in one transaction:
   one `Order` (the bill) and one `Sale` + `Warranty` per unit.
6. On success the view queues messages (`_after_sale`: SMS to delivery person, one warranty email with
   every card attached) and redirects to the bill page (Post/Redirect/Get, so refresh does not resubmit).
7. The template `sales/order.html` lists every unit with its QR sticker and card, plus one-click PDFs
   for all stickers, all cards and the printable customer bill (`sales/bill.html`).

Every other page follows the same pattern: **decorator → form → service → message → redirect**.

## 3. The files to study first

| Priority | File | Why |
|---|---|---|
| 1 | `sales/services.py` | The core transaction: stock lock, unit ID, warranty, delivery |
| 2 | `accounts/models.py` | User, Organization, Partnership and the conditional unique constraint |
| 3 | `catalog/models.py` | Stock table with CHECK constraints |
| 4 | `deliveries/otp.py` | One-time code rules (hashing, expiry, attempts, rate limits) |
| 5 | `deliveries/services.py` | Dispatch link, handover confirmation |
| 6 | `portal/views.py` | CNIC + OTP verification and session access |
| 7 | `core/access.py` | Role decorators and object isolation |
| 8 | `warranties/services.py`, `warranties/models.py` | Claims state machine |
| 9 | `warranties/documents.py` | QR, warranty card and sticker (Pillow + ReportLab) |
| 10 | `templates/layouts/app.html`, `static/js/app.js` | How the UI is put together |

## 4. Conventions

- **Services raise, views catch.** Services raise `SaleError`, `StockError`, `ClaimError`,
  `PartnershipError`, `DeliveryError` with a sentence that is safe to show. Views turn them into form
  errors or toast messages.
- **Isolation by query.** Views never fetch by primary key alone: e.g.
  `get_object_or_404(Partnership, pk=pk, manufacturer=request.org)`. Wrong organisation → 404.
- **POST for changes.** Anything that changes data is a POST with a CSRF token. Dangerous buttons use
  `data-confirm="…"`, which opens the shared confirm dialog.
- **No numbers in templates are invented.** Every statistic comes from a query in `dashboard/services.py`
  or the view.
- **Money** is `DecimalField` in PKR, formatted with the `|pkr` filter.
- **Dates** are stored in UTC and shown in Asia/Karachi time (`TIME_ZONE`).

## 5. Front-end behaviours (`static/js/app.js`)

| Attribute / class | Effect |
|---|---|
| `data-confirm="text"` on a button/form | Shows the confirm dialog before submitting |
| forms (all) | Submit button disabled after first click (double-submit lock) |
| `data-href` on a table row | Whole row is clickable |
| `data-autosubmit` on a select | Submits its form on change (filters) |
| `data-show-when="field=value"` | Shows a block only when another field has a value (e.g. delivery address) |
| `data-otp="field-id"` | Six separate boxes that fill one hidden code field, accept paste, auto-advance and auto-submit |
| `data-modal-open="id"` | Opens the `<dialog>` with that id |
| `data-dropdown`, `data-toggle="sidebar"` | Menus and the mobile sidebar |
| `data-copy`, `data-print` | Copy text to the clipboard, print the page |
| `data-countdown="60"` | Disables the resend button for N seconds |
| `data-preview` on file input | Image preview before upload |
| Django messages | Rendered as toasts that disappear after a few seconds |

## 6. Adding a feature (recipe)

1. Add fields/tables in `models.py`, then `python manage.py makemigrations` and `migrate`.
2. Put the rule in `services.py` inside `transaction.atomic()` if it changes more than one row.
3. Add a form in `forms.py`, a view with the right decorator, and a URL.
4. Create the template by extending `layouts/app.html` and reusing `components/`.
5. Write a test in the app's `tests.py` and run `python manage.py test <app> --noinput`.
