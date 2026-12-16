"""
`python manage.py seed_demo` fills the database with realistic demonstration data.

It is kept separate from the application logic: it only CALLS the normal
services (allocate_stock, register_sale, dispatch, submit_claim...) so the demo
data goes through exactly the same rules as real use. A few dates are then moved
into the past so the dashboards show a six-month history.

Run with --reset to delete the previous demo businesses first.
All CNIC numbers and phone numbers are synthetic (PRD: "use synthetic CNICs").
"""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Organization, User
from accounts.services import request_partnership, respond
from catalog.models import Category, ProductModel
from catalog.services import adjust_stock, allocate_stock
from core.dates import warranty_end_date
from deliveries.models import Delivery, DeliveryContact
from deliveries.services import dispatch
from integrations.services import get_settings
from sales.models import Sale
from sales.services import register_sale
from warranties.models import Claim, ClaimEvent
from warranties.services import submit_claim, update_claim_status

PASSWORD = "ClaimBridge@2026"
DEMO_DOMAIN = ".example"   # reserved domain: demo emails can never reach a real mailbox

COVERAGE_FAN = ("Covers motor, capacitor and switch faults under normal domestic use. "
                "Excludes physical damage, damage from voltage fluctuation or water, and repairs by unauthorised technicians.")
COVERAGE_AC = ("Compressor covered for 36 months; other parts and PCB for 12 months of the term. Installation by authorised "
               "installer required. Excludes gas refilling after the first year, physical damage and voltage damage.")
COVERAGE_GENERAL = ("Covers manufacturing defects in parts and workmanship under normal household use. Excludes physical damage, "
                    "misuse, consumable parts and repairs by unauthorised technicians.")

CUSTOMERS = [
    ("Ayesha Siddiqui", "35202-4821936-2", "03214567812", "ayesha.s@mail.example"),
    ("Usman Raza", "35201-7712093-5", "03331234987", ""),
    ("Fatima Noor", "33100-5544321-8", "03005551234", "fatima.noor@mail.example"),
    ("Hamza Javed", "35202-9081726-3", "03124449988", "hamza.j@mail.example"),
    ("Mariam Aslam", "35202-3344556-6", "03451122334", ""),
    ("Bilal Hussain", "33100-6677889-1", "03017788990", "bilal.h@mail.example"),
    ("Zainab Ali", "35201-2211334-4", "03216655443", "zainab.ali@mail.example"),
    ("Omar Farooq", "35202-8899001-7", "03334455667", ""),
    ("Hira Khalid", "33100-1029384-0", "03009988776", "hira.k@mail.example"),
    ("Saad Mehmood", "35202-5647382-9", "03127766554", ""),
]


class Command(BaseCommand):
    help = "Create demonstration manufacturers, retailers, products, stock, sales, deliveries and claims."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo data first")

    def handle(self, *args, **options):
        random.seed(2026)
        if User.objects.filter(email__endswith=DEMO_DOMAIN).exists():
            if not options["reset"]:
                self.stdout.write(self.style.WARNING("Demo data already exists. Use --reset to recreate it."))
                return
            self._reset()
        with transaction.atomic():
            self._create()
        self._print_summary()

    # ------------------------------------------------------------------
    def _reset(self):
        demo_orgs = Organization.objects.filter(owner__email__endswith=DEMO_DOMAIN)
        # Delete in dependency order (sales are PROTECTed against accidental deletion).
        Claim.objects.filter(warranty__sale__retailer__in=demo_orgs).delete()
        Sale.objects.filter(retailer__in=demo_orgs).delete()
        Delivery.objects.filter(sale__retailer__in=demo_orgs).delete()
        demo_orgs.delete()
        User.objects.filter(email__endswith=DEMO_DOMAIN).delete()
        self.stdout.write("Previous demo data removed.")

    def _user(self, email, name, staff=False):
        if staff:
            return User.objects.create_superuser(email=email, password=PASSWORD, full_name=name)
        return User.objects.create_user(email=email, password=PASSWORD, full_name=name, email_verified=True)

    def _org(self, email, owner_name, role, **fields):
        return Organization.objects.create(owner=self._user(email, owner_name), role=role, contact_email=email, **fields)

    def _create(self):
        self._user(f"admin@claimbridge{DEMO_DOMAIN}", "Platform Admin", staff=True)

        # --- businesses ----------------------------------------------------------
        nova = self._org(f"imran@novaappliances{DEMO_DOMAIN}", "Imran Qureshi", "manufacturer", name="Nova Appliances",
                         phone="+924235761200", city="Lahore", address="Plot 14, Sundar Industrial Estate, Lahore",
                         description="Fans, air conditioners and kitchen appliances engineered for Pakistani summers.",
                         support_phone="+923111668200", support_email=f"care@novaappliances{DEMO_DOMAIN}",
                         website="https://novaappliances.example")
        zenith = self._org(f"zara@zenithhome{DEMO_DOMAIN}", "Zara Malik", "manufacturer", name="Zenith Home Electronics",
                           phone="+922134560010", city="Karachi", address="SITE Area, Karachi",
                           description="Refrigerators, washing machines and LED televisions.",
                           support_phone="+923001110022", support_email=f"support@zenithhome{DEMO_DOMAIN}")
        self._org(f"info@crescentcool{DEMO_DOMAIN}", "Adeel Shah", "manufacturer", name="Crescent Cooling Systems",
                  phone="+924125500100", city="Faisalabad", description="Room coolers and water dispensers.")
        city = self._org(f"sana@cityelectronics{DEMO_DOMAIN}", "Sana Tariq", "retailer", name="City Electronics",
                         phone="+923004567891", city="Lahore", address="Shop 22, Hall Road, Lahore",
                         description="Home appliance showroom on Hall Road since 2009.")
        faisal = self._org(f"owner@alfaisalhome{DEMO_DOMAIN}", "Faisal Iqbal", "retailer", name="Al-Faisal Home Appliances",
                           phone="+923217654320", city="Faisalabad", address="Main Susan Road, Faisalabad")
        karachi = self._org(f"hello@karachidigital{DEMO_DOMAIN}", "Kamran Siddiqui", "retailer", name="Karachi Digital Mart",
                            phone="+923332221100", city="Karachi", address="Saddar Electronics Market, Karachi")

        imran, zara = nova.owner, zenith.owner

        # --- partnerships --------------------------------------------------------------
        for retailer, manufacturer in [(city, nova), (faisal, nova), (faisal, zenith), (city, zenith)]:
            respond(request_partnership(retailer, manufacturer, f"{retailer.name} would like to sell your products."), manufacturer, True)
        request_partnership(karachi, nova, "We run three outlets in Saddar and want to stock Nova fans for the summer season.")

        # --- catalog ---------------------------------------------------------------------
        # The Nova catalogue matches the Figma "Product catalog" screen, with the
        # same studio photos (static/img/photos/, copied into media/products/).
        fans = Category.objects.create(manufacturer=nova, name="Fans")
        washers = Category.objects.create(manufacturer=nova, name="Washing machines")
        nova_fridges = Category.objects.create(manufacturer=nova, name="Refrigerators")
        acs = Category.objects.create(manufacturer=nova, name="Air conditioners")
        kitchen = Category.objects.create(manufacturer=nova, name="Kitchen appliances")
        fan = self._product(nova, fans, "Nova Pedestal Fan", "NPF-18 Breeze", "NOV-FAN-01", 12, COVERAGE_FAN,
                            "pedestal-fan-white", barcode="8964000123456",
                            description="18-inch pedestal fan with copper motor, 3 speeds and wide oscillation.")
        graphite = self._product(nova, fans, "Nova Pedestal Fan Graphite", "NPF-18 Graphite", "NOV-FAN-02", 12, COVERAGE_FAN,
                                "pedestal-fan-charcoal", description="The NPF-18 pedestal fan in a graphite finish.")
        nova_washer = self._product(nova, washers, "Nova Front-Load Washer 8 kg", "NFW-8 Inverter", "NOV-WM-08", 24, COVERAGE_GENERAL,
                                    "washing-machine", description="8 kg front-load washing machine with inverter motor.")
        nova_fridge = self._product(nova, nova_fridges, "Nova FrostFree Refrigerator 18 cu ft", "NRF-18 FrostFree", "NOV-RF-18", 36,
                                    COVERAGE_GENERAL, "refrigerator", description="18 cu ft side-by-side frost-free refrigerator.")
        ac = self._product(nova, acs, "Nova Inverter AC 1.5 Ton", "NIA-15 DC", "NOV-AC-15", 36, COVERAGE_AC,
                           "air-conditioner", description="1.5 ton DC inverter split air conditioner.")
        # A draft product (inactive): it cannot be allocated or sold until it is activated.
        self._product(nova, kitchen, "Nova Grill Microwave 25 L", "NMW-25 Grill", "NOV-MW-25", 12, COVERAGE_GENERAL,
                      "microwave", is_active=False, description="25 litre microwave oven with grill.")
        fridges = Category.objects.create(manufacturer=zenith, name="Refrigerators")
        laundry = Category.objects.create(manufacturer=zenith, name="Laundry")
        fridge = self._product(zenith, fridges, "Zenith Frost-Free Refrigerator", "ZR-420 Inverter", "ZEN-RF-420", 24,
                               COVERAGE_GENERAL, "refrigerator")
        washer = self._product(zenith, laundry, "Zenith Automatic Washer 8kg", "ZW-8 Turbo", "ZEN-WM-08", 24,
                               COVERAGE_GENERAL, "washing-machine")

        # --- stock allocations ----------------------------------------------------------------
        alloc = [(nova, city, fan, 20, imran), (nova, city, graphite, 15, imran), (nova, city, ac, 8, imran), (nova, city, nova_washer, 10, imran), (nova, faisal, nova_fridge, 5, imran),
                 (nova, faisal, fan, 25, imran), (nova, faisal, ac, 6, imran), (zenith, faisal, fridge, 10, zara),
                 (zenith, faisal, washer, 12, zara), (zenith, city, fridge, 6, zara)]
        for m, r, p, q, u in alloc:
            allocate_stock(manufacturer=m, retailer=r, product=p, quantity=q, user=u, note="Opening stock · DC-" + str(1000 + q))
        from catalog.models import RetailStock
        adjust_stock(manufacturer=nova, stock=RetailStock.objects.get(retailer=faisal, product=fan), change=-2,
                     reason="2 units returned damaged in transit", user=imran)

        # --- messaging settings (simulated mode needs saved settings, like production) ----
        for retailer in (city, faisal):
            cfg = get_settings(retailer)
            cfg.set_sms_api_key("demo-veevo-api-key-0000")
            cfg.smtp_host, cfg.smtp_port, cfg.smtp_username = "smtp.mail.example", 587, retailer.contact_email
            cfg.set_smtp_password("demo-app-password")
            cfg.smtp_from_email = retailer.contact_email
            cfg.save()

        bilal = DeliveryContact.objects.create(retailer=city, name="Bilal Ahmed", mobile="+923009871234")
        DeliveryContact.objects.create(retailer=city, name="Rizwan Khan", mobile="+923214433221")
        DeliveryContact.objects.create(retailer=faisal, name="Naveed Akhtar", mobile="+923006655443")

        # --- historical sales (spread over the last six months) ----------------------------
        now = timezone.now()
        history = [(faisal, fan, 165), (faisal, ac, 150), (faisal, fridge, 130), (city, nova_washer, 120), (faisal, washer, 98),
                   (city, graphite, 92), (faisal, fan, 75), (city, ac, 64), (faisal, fridge, 51), (city, graphite, 40),
                   (faisal, washer, 33), (city, nova_washer, 21), (faisal, fan, 12), (city, fridge, 9), (city, graphite, 4)]
        old_sales = []
        for i, (retailer, product, days_ago) in enumerate(history):
            name, cnic, mobile, email = CUSTOMERS[i % len(CUSTOMERS)]
            sale = self._sale(retailer, product, name, cnic, mobile, email, price=self._price(product), fulfilment="pickup")
            when = now - timedelta(days=days_ago, hours=random.randint(0, 6))
            self._backdate(sale, when)
            old_sales.append(sale)

        # One very old sale whose 12-month warranty has already expired.
        expired = self._sale(faisal, fan, "Tariq Mehmood", "35202-1112223-4", "03015556677", "",
                             price=Decimal("16500"), fulfilment="pickup")
        self._backdate(expired, now - timedelta(days=400))

        # --- THE demo sale from the brief: NOV-FAN-01, unit 482 017 395 621 -------------------
        main = self._sale(city, fan, "Ahmed Khan", "35202-1234567-1", "03001234567", f"ahmed.khan@mail{DEMO_DOMAIN}",
                          price=Decimal("18500"), fulfilment="delivery", address="House 7, Street 3, Model Town, Lahore",
                          map_link="https://maps.google.com/?q=Model+Town+Lahore")
        Sale.objects.filter(pk=main.pk).update(unit_id="482017395621")
        main.refresh_from_db()
        sold_at = timezone.make_aware(datetime.combine(timezone.localdate(), time(11, 42)))
        delivered_at = timezone.make_aware(datetime.combine(timezone.localdate(), time(15, 12)))
        Sale.objects.filter(pk=main.pk).update(created_at=sold_at)
        Delivery.objects.filter(sale=main).update(contact=bilal, status="delivered", dispatched_at=sold_at + timedelta(minutes=30),
                                                  delivered_at=delivered_at, delivered_by_name="Bilal Ahmed")
        main.warranty.activate(timezone.localdate())

        # A delivery that is ASSIGNED right now: its private link is in the developer outbox.
        open_sale = self._sale(city, ac, "Nadia Hassan", "35202-7654321-0", "03219876543", f"nadia.h@mail{DEMO_DOMAIN}",
                               price=Decimal("164000"), fulfilment="delivery", address="Flat 3B, Gulberg III, Lahore")
        dispatch(open_sale.deliveries.get(), bilal)
        # A delivery still PENDING (no delivery person assigned yet).
        self._sale(city, graphite, "Kashif Anwar", "35202-2468013-5", "03335557799", "", price=Decimal("19200"),
                   fulfilment="delivery", address="12-C, Johar Town, Lahore")

        # --- claims ----------------------------------------------------------------------
        c1 = submit_claim(old_sales[7].warranty, "The indoor unit makes a loud rattling noise when the compressor starts, and cooling stops after about 20 minutes.")
        update_claim_status(c1, nova, "in_review", "Technician visit scheduled for Thursday. Please keep the unit accessible.", imran)
        c2 = submit_claim(old_sales[3].warranty, "The drum stops mid-cycle and the display shows error E21 when the machine tries to drain.")
        update_claim_status(c2, nova, "in_review", "", imran)
        update_claim_status(c2, nova, "resolved", "Drain pump replaced under warranty at the Lahore service centre.", imran)
        c3 = submit_claim(old_sales[12].warranty, "The fan oscillation knob broke and the fan does not rotate side to side.")
        update_claim_status(c3, nova, "rejected", "The knob shows impact damage, which is excluded from coverage. A paid repair has been offered.", imran)
        submit_claim(old_sales[9].warranty, "Fan wobbles at high speed and makes a ticking sound from the motor housing.")
        # Space the claim dates out realistically.
        for claim, days in [(c1, 6), (c2, 40), (c3, 5)]:
            Claim.objects.filter(pk=claim.pk).update(created_at=now - timedelta(days=days))
            ClaimEvent.objects.filter(claim=claim, status="submitted").update(created_at=now - timedelta(days=days))

    # ------------------------------------------------------------------
    @staticmethod
    def _product(manufacturer, category, name, model_name, sku, months, coverage, photo, **extra):
        """Create a product model and attach its studio photo from static/img/photos/."""
        product = ProductModel(manufacturer=manufacturer, category=category, name=name, model_name=model_name,
                               sku=sku, warranty_months=months, coverage_terms=coverage, **extra)
        path = Path(settings.BASE_DIR) / "static" / "img" / "photos" / f"{photo}.webp"
        with open(path, "rb") as fh:
            product.image.save(f"{sku.lower()}.webp", File(fh), save=False)
        product.save()
        return product

    @staticmethod
    def _price(product):
        return {"NOV-FAN-01": Decimal("18500"), "NOV-FAN-02": Decimal("19200"), "NOV-AC-15": Decimal("164000"),
                "NOV-WM-08": Decimal("142000"), "NOV-RF-18": Decimal("215000"), "ZEN-RF-420": Decimal("189000"), "ZEN-WM-08": Decimal("128500")}[product.sku]

    def _sale(self, retailer, product, name, cnic, mobile, email, price, fulfilment, address="", map_link=""):
        import uuid

        from core.identifiers import normalize_cnic, normalize_pk_mobile
        sale, _ = register_sale(
            retailer=retailer, user=retailer.owner, product=product,
            customer_data={"full_name": name, "mobile": normalize_pk_mobile(mobile), "email": email, "cnic": normalize_cnic(cnic)},
            sale_data={"selling_price": price, "payment_method": random.choice(["cash", "bank_transfer"]),
                       "payment_reference": "", "fulfilment": fulfilment, "delivery_address": address, "map_link": map_link},
            idempotency_key=uuid.uuid4().hex,
        )
        return sale

    @staticmethod
    def _backdate(sale, when):
        """Move a pickup sale and its warranty into the past (demo history only)."""
        Sale.objects.filter(pk=sale.pk).update(created_at=when)
        w = sale.warranty
        start = timezone.localtime(when).date()
        type(w).objects.filter(pk=w.pk).update(start_date=start, end_date=warranty_end_date(start, w.duration_months), activated_at=when)
        from catalog.models import StockMovement
        StockMovement.objects.filter(sale=sale).update(created_at=when)

    def _print_summary(self):
        self.stdout.write(self.style.SUCCESS("\nDemo data created. All accounts use the password: " + PASSWORD))
        rows = [
            ("Platform admin (Django Admin)", f"admin@claimbridge{DEMO_DOMAIN}"),
            ("Manufacturer · Nova Appliances", f"imran@novaappliances{DEMO_DOMAIN}"),
            ("Manufacturer · Zenith Home Electronics", f"zara@zenithhome{DEMO_DOMAIN}"),
            ("Retailer · City Electronics (Lahore)", f"sana@cityelectronics{DEMO_DOMAIN}"),
            ("Retailer · Al-Faisal Home Appliances", f"owner@alfaisalhome{DEMO_DOMAIN}"),
            ("Retailer · Karachi Digital Mart (pending)", f"hello@karachidigital{DEMO_DOMAIN}"),
        ]
        for label, email in rows:
            self.stdout.write(f"  {label:<44} {email}")
        self.stdout.write("\nCustomer portal demo: open /p/482017395621/ and verify with CNIC 35202-1234567-1.")
        self.stdout.write("The OTP appears in the retailer's Developer Outbox (City Electronics > Integrations > Dev outbox).\n")
