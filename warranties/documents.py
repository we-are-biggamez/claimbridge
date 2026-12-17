"""
Printable documents: QR code, warranty card and QR sticker (PRD FR-04).

How it works
------------
* QR code   The `qrcode` library turns the permanent public URL of a sold unit
            (e.g. https://claimbridge.pk/p/482017395621/) into a black and white
            matrix. Any normal phone camera can read it. The URL contains ONLY the
            12-digit unit ID, never a CNIC or OTP.
* PNG       Pillow draws the card/sticker on a blank high-resolution canvas
            (300 dots per inch) using the ClaimBridge fonts and colours.
* PDF       ReportLab creates a PDF page and places that high-resolution PNG on it
            at its real printed size, so PDF and PNG always look identical.

Documents are generated on demand from the database every time they are downloaded.
That is why a reprint always shows the SAME unit ID, and why the card automatically
changes from "Provisional" to "Active" once a delivery is verified.

Privacy: no CNIC, phone number, email, address or OTP is ever drawn on a document.
"""

import io
import textwrap
from functools import lru_cache

import qrcode
from django.conf import settings
from django.utils import formats
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_M
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas

# Brand colours (same values as static/css/tokens.css and the Figma design system)
NAVY = "#0F172A"
TEAL = "#0D9488"
TEAL_SOFT = "#F0FDFA"
SLATE_500 = "#64748B"
SLATE_700 = "#334155"
BORDER = "#E2E8F0"
AMBER = "#B45309"
AMBER_SOFT = "#FFFBEB"
RED = "#B91C1C"

DPI = 300
FONT_DIR = settings.BASE_DIR / "static" / "fonts"


# ---------------------------------------------------------------------------
# Fonts
# ---------------------------------------------------------------------------
@lru_cache(maxsize=64)
def font(family: str, size: int, weight: int = 400):
    """
    Load a variable font at a given weight. Manrope is used for headings and
    Inter for body text (the same fonts as the website). Falls back to DejaVu
    if the font file is missing.
    """
    path = FONT_DIR / f"{family}.ttf"
    try:
        f = ImageFont.truetype(str(path), size)
        axes = f.get_variation_axes()
        values = []
        for axis in axes:
            name = axis.get("name", b"")
            name = name.decode() if isinstance(name, bytes) else str(name)
            if name.lower().startswith("weight"):
                values.append(weight)
            elif name.lower().startswith("optical"):
                values.append(max(axis["minimum"], min(axis["maximum"], 14)))
            else:
                values.append(axis["default"])
        f.set_variation_by_axes(values)
        return f
    except Exception:
        bold = "-Bold" if weight >= 600 else ""
        return ImageFont.truetype(f"DejaVuSans{bold}.ttf", size)


def _text_width(draw, text, fnt):
    return draw.textlength(text, font=fnt)


def _fit(draw, text, fnt, max_width):
    """Shorten text with an ellipsis so it fits in max_width pixels."""
    if _text_width(draw, text, fnt) <= max_width:
        return text
    while text and _text_width(draw, text + "…", fnt) > max_width:
        text = text[:-1]
    return text + "…"


# ---------------------------------------------------------------------------
# QR code
# ---------------------------------------------------------------------------
def qr_image(url: str, box_size: int = 20) -> Image.Image:
    """
    Create a QR code image for a URL.

    ERROR_CORRECT_M lets the code still scan when ~15% of it is scratched or dirty,
    which matters for a sticker on an appliance. border=4 is the "quiet zone"
    required by the QR standard for reliable scanning.
    """
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=box_size, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


def qr_png_bytes(sale) -> bytes:
    buf = io.BytesIO()
    qr_image(sale.public_url, box_size=16).save(buf, format="PNG", dpi=(DPI, DPI))
    return buf.getvalue()


def _logo_or_initials(org, size):
    """A square brand mark: the uploaded logo if there is one, otherwise initials on teal."""
    if org.logo:
        try:
            with org.logo.open("rb") as fh:
                img = Image.open(fh).convert("RGBA")
            img.thumbnail((size, size))
            tile = Image.new("RGBA", (size, size), (255, 255, 255, 255))
            tile.paste(img, ((size - img.width) // 2, (size - img.height) // 2), img)
            return tile
        except Exception:
            pass
    tile = Image.new("RGBA", (size, size), TEAL)
    d = ImageDraw.Draw(tile)
    f = font("Manrope", int(size * 0.42), 800)
    text = org.initials or "CB"
    w = d.textlength(text, font=f)
    d.text(((size - w) / 2, size * 0.24), text, font=f, fill="white")
    return tile


def _rounded_paste(base, img, xy, radius):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.size[0] - 1, img.size[1] - 1), radius=radius, fill=255)
    base.paste(img, xy, mask)


# ---------------------------------------------------------------------------
# Warranty card
# ---------------------------------------------------------------------------
CARD_W, CARD_H = 1800, 1080   # 152 x 91 mm at 300 dpi


def warranty_card_image(sale) -> Image.Image:
    """Draw the warranty card for one sale and return it as a Pillow image."""
    warranty = sale.warranty
    manufacturer = sale.product.manufacturer
    retailer = sale.retailer

    img = Image.new("RGB", (CARD_W, CARD_H), "white")
    d = ImageDraw.Draw(img)

    # --- header band -----------------------------------------------------------------
    d.rectangle((0, 0, CARD_W, 220), fill=NAVY)
    d.rectangle((0, 220, CARD_W, 228), fill=TEAL)
    _rounded_paste(img, _logo_or_initials(manufacturer, 120).convert("RGB"), (70, 50), 24)
    d.text((220, 58), _fit(d, manufacturer.name, font("Manrope", 54, 800), 900), font=font("Manrope", 54, 800), fill="white")
    d.text((222, 130), f"Sold by {retailer.name}", font=font("Inter", 32, 500), fill="#99F6E4")
    label = "WARRANTY CARD"
    lf = font("Manrope", 30, 800)
    d.text((CARD_W - 70 - _text_width(d, label, lf), 62), label, font=lf, fill="#5EEAD4")

    # status pill
    status = warranty.status
    pill = {"active": ("ACTIVE", "#CCFBF1", "#115E59"), "pending": ("PROVISIONAL · PENDING DELIVERY", AMBER_SOFT, AMBER),
            "expired": ("EXPIRED", "#FEE2E2", RED)}[status]
    pf = font("Inter", 26, 700)
    pw = _text_width(d, pill[0], pf) + 48
    d.rounded_rectangle((CARD_W - 70 - pw, 120, CARD_W - 70, 176), radius=28, fill=pill[1])
    d.text((CARD_W - 70 - pw + 24, 132), pill[0], font=pf, fill=pill[2])

    # --- product ------------------------------------------------------------------------
    left, top = 70, 280
    d.text((left, top), _fit(d, warranty.product_name, font("Manrope", 62, 800), 1060), font=font("Manrope", 62, 800), fill=NAVY)
    d.text((left, top + 84), f"Model {warranty.model_name}  ·  SKU {warranty.sku}", font=font("Inter", 30, 500), fill=SLATE_500)

    # --- detail grid ----------------------------------------------------------------------
    date_fmt = lambda value: formats.date_format(value, "j M Y") if value else "—"
    if warranty.start_date:
        coverage = f"{date_fmt(warranty.start_date)} – {date_fmt(warranty.end_date)}"
    else:
        coverage = "Starts on verified delivery"
    rows = [
        ("UNIT ID", sale.grouped_unit_id, True),
        ("REFERENCE", sale.reference, False),
        ("CUSTOMER", sale.customer.full_name, False),
        ("PURCHASE DATE", date_fmt(sale.created_at.date()), False),
        ("WARRANTY", f"{warranty.duration_months} months", False),
        ("COVERAGE", coverage, False),
    ]
    col_w = 530
    for i, (label, value, mono) in enumerate(rows):
        x = left + (i % 2) * col_w
        y = top + 160 + (i // 2) * 112
        d.text((x, y), label, font=font("Inter", 22, 700), fill=SLATE_500)
        vf = font("Manrope", 40, 800) if mono else font("Inter", 32, 600)
        d.text((x, y + 34), _fit(d, value, vf, col_w - 30), font=vf, fill=NAVY if mono else SLATE_700)

    # --- coverage terms -------------------------------------------------------------------
    box_top = top + 500
    d.rounded_rectangle((left, box_top, left + 1060, box_top + 190), radius=20, fill=TEAL_SOFT, outline="#99F6E4", width=2)
    d.text((left + 28, box_top + 20), "COVERAGE TERMS", font=font("Inter", 21, 700), fill="#115E59")
    tf = font("Inter", 24, 400)
    lines = textwrap.wrap(" ".join(warranty.coverage_terms.split()), width=82)[:4]
    if len(textwrap.wrap(" ".join(warranty.coverage_terms.split()), width=82)) > 4:
        lines[-1] = lines[-1][:78] + "…"
    for n, line in enumerate(lines):
        d.text((left + 28, box_top + 56 + n * 31), line, font=tf, fill=SLATE_700)

    # --- QR code --------------------------------------------------------------------------
    qr = qr_image(sale.public_url, box_size=12).resize((500, 500), Image.NEAREST)
    qx, qy = CARD_W - 70 - 540, 290
    d.rounded_rectangle((qx, qy, qx + 540, qy + 640), radius=28, outline=BORDER, width=3, fill="white")
    img.paste(qr, (qx + 20, qy + 16))
    cf = font("Inter", 24, 600)
    cap = "Scan to view warranty & claims"
    d.text((qx + (540 - _text_width(d, cap, cf)) / 2, qy + 530), cap, font=cf, fill=SLATE_500)
    idf = font("Manrope", 36, 800)
    d.text((qx + (540 - _text_width(d, sale.grouped_unit_id, idf)) / 2, qy + 572), sale.grouped_unit_id, font=idf, fill=NAVY)

    # --- footer --------------------------------------------------------------------------
    d.line((0, CARD_H - 90, CARD_W, CARD_H - 90), fill=BORDER, width=2)
    support = f"Support: {manufacturer.public_support_phone}  ·  {manufacturer.public_support_email}"
    d.text((left, CARD_H - 62), _fit(d, support, font("Inter", 24, 500), 1200), font=font("Inter", 24, 500), fill=SLATE_700)
    brand = "Verified by ClaimBridge"
    bf = font("Manrope", 24, 800)
    d.text((CARD_W - 70 - _text_width(d, brand, bf), CARD_H - 62), brand, font=bf, fill=TEAL)

    if status == "pending":
        # Diagonal watermark so a provisional card can never be mistaken for an active one.
        wm = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        wd = ImageDraw.Draw(wm)
        wf = font("Manrope", 150, 800)
        text = "PROVISIONAL"
        wd.text(((CARD_W - wd.textlength(text, font=wf)) / 2 - 200, CARD_H / 2 - 60), text, font=wf, fill=(180, 83, 9, 34))
        wm = wm.rotate(14, resample=Image.BICUBIC)
        img = Image.alpha_composite(img.convert("RGBA"), wm).convert("RGB")

    # outer border
    ImageDraw.Draw(img).rectangle((0, 0, CARD_W - 1, CARD_H - 1), outline=BORDER, width=3)
    return img


# ---------------------------------------------------------------------------
# QR sticker
# ---------------------------------------------------------------------------
STICKER_W, STICKER_H = 600, 830   # about 50 x 70 mm at 300 dpi


def sticker_image(sale) -> Image.Image:
    """High-contrast sticker: QR, 12-digit ID, product/model and scan instruction. No personal data."""
    img = Image.new("RGB", (STICKER_W, STICKER_H), "white")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((6, 6, STICKER_W - 7, STICKER_H - 7), radius=30, outline="black", width=6)

    hf = font("Manrope", 34, 800)
    head = "SCAN FOR WARRANTY"
    d.text(((STICKER_W - _text_width(d, head, hf)) / 2, 34), head, font=hf, fill="black")

    qr = qr_image(sale.public_url, box_size=10).resize((480, 480), Image.NEAREST)
    img.paste(qr, ((STICKER_W - 480) // 2, 84))

    idf = font("Manrope", 50, 800)
    d.text(((STICKER_W - _text_width(d, sale.grouped_unit_id, idf)) / 2, 572), sale.grouped_unit_id, font=idf, fill="black")
    pf = font("Inter", 28, 700)
    name = _fit(d, sale.product.name, pf, STICKER_W - 70)
    d.text(((STICKER_W - _text_width(d, name, pf)) / 2, 648), name, font=pf, fill="black")
    mf = font("Inter", 24, 500)
    model = _fit(d, f"Model {sale.product.model_name}", mf, STICKER_W - 70)
    d.text(((STICKER_W - _text_width(d, model, mf)) / 2, 690), model, font=mf, fill="#222222")
    d.line((60, 740, STICKER_W - 60, 740), fill="black", width=2)
    ff = font("Inter", 21, 600)
    foot = "Use your phone camera · ClaimBridge"
    d.text(((STICKER_W - _text_width(d, foot, ff)) / 2, 758), foot, font=ff, fill="black")
    return img


# ---------------------------------------------------------------------------
# PNG / PDF exporters
# ---------------------------------------------------------------------------
def _png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(DPI, DPI))
    return buf.getvalue()


def warranty_card_png(sale) -> bytes:
    return _png_bytes(warranty_card_image(sale))


def sticker_png(sale) -> bytes:
    return _png_bytes(sticker_image(sale))


def _draw_card_page(c, sale):
    """One A4 page with the card at its real size (152 x 91 mm) and a cutting guide."""
    page_w, page_h = A4
    w, h = CARD_W / DPI * 25.4 * mm, CARD_H / DPI * 25.4 * mm
    x, y = (page_w - w) / 2, page_h - h - 30 * mm
    c.drawImage(ImageReader(warranty_card_image(sale)), x, y, width=w, height=h)
    c.setDash(3, 3)
    c.setStrokeColorRGB(0.6, 0.6, 0.6)
    c.rect(x - 3 * mm, y - 3 * mm, w + 6 * mm, h + 6 * mm)
    c.setFont("Helvetica", 9)
    c.setFillColorRGB(0.4, 0.4, 0.4)
    c.drawCentredString(page_w / 2, y - 10 * mm, "Cut along the dotted line. Keep this card with your purchase receipt.")
    c.drawCentredString(page_w / 2, y - 15 * mm, f"Unit ID {sale.grouped_unit_id}  ·  {sale.public_url}")
    c.showPage()


def warranty_cards_pdf(sales, title="Warranty cards") -> bytes:
    """One PDF with a card page for every unit (used for a whole bill)."""
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.setTitle(title)
    for sale in sales:
        _draw_card_page(c, sale)
    c.save()
    return buf.getvalue()


def warranty_card_pdf(sale) -> bytes:
    return warranty_cards_pdf([sale], title=f"Warranty card {sale.unit_id}")


def stickers_pdf(sales, title="QR stickers") -> bytes:
    """Sticker-sized pages (50 x 69 mm), one per unit, for label printers."""
    buf = io.BytesIO()
    w, h = STICKER_W / DPI * 25.4 * mm, STICKER_H / DPI * 25.4 * mm
    c = pdf_canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle(title)
    for sale in sales:
        c.drawImage(ImageReader(sticker_image(sale)), 0, 0, width=w, height=h)
        c.showPage()
    c.save()
    return buf.getvalue()


def sticker_pdf(sale) -> bytes:
    return stickers_pdf([sale], title=f"QR sticker {sale.unit_id}")
