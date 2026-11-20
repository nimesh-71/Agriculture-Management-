import os
import io
import uuid
import random
import string
import unicodedata
import urllib.parse

# ================================================
# QR CODE SETUP
# ================================================
try:
    import qrcode
    from PIL import Image as PILImage
    QRCODE_AVAILABLE = True
    print("✓ qrcode + Pillow available")
except Exception as e:
    QRCODE_AVAILABLE = False
    print("=" * 70)
    print("⚠️  QR CODE UNAVAILABLE")
    print(f"   Reason: {e}")
    print("=" * 70)

# ================================================
# PLAYWRIGHT SETUP
# ================================================
try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
    print("✓ Playwright available")
except Exception as e:
    PLAYWRIGHT_AVAILABLE = False
    print(f"⚠️  Playwright not available: {e}")

from flask import Flask, render_template, request, flash, jsonify, redirect, url_for, send_file, send_from_directory
import psycopg2
from psycopg2.extras import RealDictCursor
from io import BytesIO
from datetime import datetime, date as date_cls
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Spacer, Paragraph, Image as RLImage
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm, mm
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import traceback
import logging
import re
from flask_cors import CORS
from werkzeug.utils import secure_filename

app = Flask(__name__)

try:
    from jinja2 import ChainableUndefined
    app.jinja_env.undefined = ChainableUndefined
    print("✓ Jinja2 ChainableUndefined enabled")
except Exception as e:
    print(f"⚠️  Could not enable ChainableUndefined: {e}")

# ================================================
# CONFIGURATION
# ================================================
app.secret_key = os.environ.get("SECRET_KEY", "agriculture-secret-key-2024")
app.config['SECRET_KEY'] = 'your-secret-key-here-2024'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

CORS(app, origins=["http://localhost:5000", "http://127.0.0.1:5000"], supports_credentials=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "database": os.environ.get("DB_NAME", "agriclture"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", "nkb@207119"),
    "port": os.environ.get("DB_PORT", "5432")
}

UPI_ID = os.environ.get("UPI_ID", "nimeshab@ybl")
UPI_PAYEE_NAME = os.environ.get("UPI_PAYEE_NAME", "Nimesh Agritech")
UPI_NOTE = os.environ.get("UPI_NOTE", "Tractor Payment")

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
if not os.path.exists(TEMPLATES_DIR):
    os.makedirs(TEMPLATES_DIR)

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads', 'bills')
ALLOWED_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png'}
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

DIESEL_UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads', 'diesel')
DIESEL_ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'pdf'}
if not os.path.exists(DIESEL_UPLOAD_FOLDER):
    os.makedirs(DIESEL_UPLOAD_FOLDER)

LOCAL_FONTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')
if not os.path.exists(LOCAL_FONTS_DIR):
    os.makedirs(LOCAL_FONTS_DIR)

# ================================================
# BAG SIZE MAP
# ================================================
BAG_SIZE_MAP = {
    'urea':     45.0,
    'dap':      50.0,
    'mop':      50.0,
    'potash':   50.0,
    'ssp':      50.0,
    'npk':      50.0,
    'zinc':     10.0,
    'sulphur':  50.0,
    'boron':    10.0,
}

def get_bag_size_for_product(product_name):
    if not product_name:
        return None
    key = str(product_name).lower().strip()
    for keyword, bag_kg in BAG_SIZE_MAP.items():
        if keyword in key:
            return float(bag_kg)
    return None

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def normalize_name(s):
    if s is None:
        return ""
    return unicodedata.normalize('NFC', str(s).strip())

def fmt_time_12h(v):
    if v is None:
        return ''
    try:
        if hasattr(v, 'strftime'):
            return v.strftime('%I:%M %p').lstrip('0')
        s = str(v).strip()
        for fmt in ('%H:%M:%S', '%H:%M'):
            try:
                t = datetime.strptime(s, fmt).time()
                return t.strftime('%I:%M %p').lstrip('0')
            except ValueError:
                continue
        return s
    except Exception:
        return str(v)

def fmt_duration(v):
    if v is None:
        return ''
    try:
        if hasattr(v, 'total_seconds'):
            ts = v.total_seconds()
            return f"{int(ts // 3600)}h {int((ts % 3600) // 60)}m"
        s = str(v).strip()
        parts = s.split(':')
        if len(parts) >= 2:
            h = int(parts[0])
            m = int(parts[1])
            return f"{h}h {m}m"
        return s
    except Exception:
        return str(v)

# ================================================
# FONT SETUP
# ================================================
def get_hindi_font_name():
    for name, path in [
        ('NotoSansDevanagari', os.path.join(LOCAL_FONTS_DIR, 'NotoSansDevanagari-Regular.ttf')),
        ('NotoSansDevanagari', 'C:/Windows/Fonts/NotoSansDevanagari-Regular.ttf'),
        ('NirmalaUI', 'C:/Windows/Fonts/Nirmala.ttf'),
        ('Mangal', 'C:/Windows/Fonts/mangal.ttf'),
        ('ArialUni', 'C:/Windows/Fonts/arialuni.ttf'),
        ('NotoSansDevanagari', '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf'),
        ('Lohit', '/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf'),
        ('FreeSans', '/usr/share/fonts/truetype/freefont/FreeSans.ttf'),
    ]:
        if not path or not os.path.exists(path):
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            print(f"✓ Hindi font registered: {name}")
            return name
        except Exception:
            continue
    print("⚠️  No Hindi font found — falling back to Helvetica")
    return 'Helvetica'

def get_bold_font_name():
    for name, path in [
        ('Arial-Bold', 'C:/Windows/Fonts/arialbd.ttf'),
        ('NirmalaUI-Bold', 'C:/Windows/Fonts/NirmalaB.ttf'),
        ('DejaVuSans-Bold', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        ('FreeSansBold', '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf'),
    ]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                continue
    return HINDI_FONT

def get_mono_font_name():
    for name, path in [
        ('CourierNew-Bold', 'C:/Windows/Fonts/courbd.ttf'),
        ('CourierNew', 'C:/Windows/Fonts/cour.ttf'),
        ('DejaVuSansMono-Bold', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'),
        ('DejaVuSansMono', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'),
        ('FreeMonoBold', '/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf'),
        ('FreeMono', '/usr/share/fonts/truetype/freefont/FreeMono.ttf'),
    ]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                continue
    return 'Courier'

def get_rupee_font_name():
    for name, path in [
        ('DejaVuSans', 'C:/Windows/Fonts/DejaVuSans.ttf'),
        ('DejaVuSans', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        ('FreeSans', '/usr/share/fonts/truetype/freefont/FreeSans.ttf'),
        ('NotoSansDevanagari', os.path.join(LOCAL_FONTS_DIR, 'NotoSansDevanagari-Regular.ttf')),
    ]:
        if os.path.exists(path):
            try:
                try:
                    pdfmetrics.registerFont(TTFont(name, path))
                except Exception:
                    pass
                return name
            except Exception:
                continue
    return HINDI_FONT

HINDI_FONT = get_hindi_font_name()
BOLD_FONT = get_bold_font_name()
MONO_FONT = get_mono_font_name()
RUPEE_FONT = get_rupee_font_name()

# ================================================
# FORMATTING
# ================================================
def format_currency(value):
    try:
        return "Rs. 0.00" if value is None else f"Rs. {float(value):,.2f}"
    except (ValueError, TypeError, AttributeError):
        return "Rs. 0.00"

def format_number(value):
    try:
        return "0.00" if value is None else f"{float(value):,.2f}"
    except (ValueError, TypeError, AttributeError):
        return "0.00"

def sanitize_filename(text):
    if not text:
        return "report"
    text = re.sub(r'[^\x00-\x7F]+', '_', text)
    text = re.sub(r'[\\/*?:"<>|]', "_", text)
    text = text.replace(' ', '_')
    text = re.sub(r'_+', '_', text)
    return text.strip('_') or "report"

# ================================================
# FINANCIAL YEAR SETTINGS
#   Agriculture (everything except sugarcane): 1 June  -> 31 May  (next year)
#   Sugarcane                                : 1 Nov   -> 31 Dec  (next year)
# Change the (month, day) pairs below if the rules change.
# ================================================
AGRI_FY_START = (6, 1)
AGRI_FY_END = (5, 31)            # falls in the following calendar year
SUGARCANE_FY_START = (11, 1)
SUGARCANE_FY_END = (12, 31)      # falls in the following calendar year

def _fy_bounds(kind):
    if kind == 'sugarcane':
        return SUGARCANE_FY_START, SUGARCANE_FY_END
    return AGRI_FY_START, AGRI_FY_END

def fy_range(kind, start_year):
    """(start_date, end_date) of the financial year that begins in start_year."""
    (sm, sd), (em, ed) = _fy_bounds(kind)
    return date_cls(start_year, sm, sd), date_cls(start_year + 1, em, ed)

def current_fy_start_year(kind, today=None):
    t = today or date_cls.today()
    (sm, sd), _ = _fy_bounds(kind)
    return t.year if (t.month, t.day) >= (sm, sd) else t.year - 1

def fy_options(kind, back=7):
    """Dropdown options, newest first: value = start year."""
    cur_year = current_fy_start_year(kind)
    out = []
    for y in range(cur_year, cur_year - back - 1, -1):
        start, end = fy_range(kind, y)
        if kind == 'sugarcane':
            label = f"{start.strftime('%b %Y')} to {end.strftime('%b %Y')}"
        else:
            label = f"{y}-{str(y + 1)[-2:]}  ({start.strftime('%b %Y')} to {end.strftime('%b %Y')})"
        out.append({'value': y, 'label': label,
                    'from': start.isoformat(), 'to': end.isoformat()})
    return out

def resolve_fy_dates(kind, from_date, to_date, fy_value):
    """If a financial year is chosen and no manual dates were typed, use the FY range."""
    fy_value = str(fy_value or '').strip()
    if fy_value.isdigit() and not from_date and not to_date:
        start, end = fy_range(kind, int(fy_value))
        return start.isoformat(), end.isoformat()
    return from_date, to_date

app.jinja_env.filters['format_currency'] = format_currency
app.jinja_env.filters['format_number'] = format_number
app.jinja_env.filters['fmt_time_12h'] = fmt_time_12h

@app.context_processor
def inject_template_variables():
    return {
        'datetime': datetime,
        'db_connected': check_db_connection(),
        'now': datetime.now,
        'current_year': datetime.now().year,
        'format_currency': format_currency,
        'format_number': format_number,
        'fy_options_agri': fy_options('agri'),
        'fy_options_sugarcane': fy_options('sugarcane'),
    }

# ================================================
# DATABASE
# ================================================
def get_db_connection():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.autocommit = False
        conn.set_client_encoding('UTF8')
        return conn
    except Exception as e:
        logger.error(f"Database connection error: {e}")
        return None

def check_db_connection():
    try:
        conn = get_db_connection()
        if conn:
            conn.close()
            return True
        return False
    except Exception:
        return False

# ================================================
# HELPER QUERIES
# ================================================
def get_batayidars():
    conn = get_db_connection()
    if not conn: return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_crops():
    conn = get_db_connection()
    if not conn: return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT crop FROM crop ORDER BY crop")
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_farmers_from_database():
    conn = get_db_connection()
    if not conn: return []
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT name_batayidar FROM tractor WHERE name_batayidar IS NOT NULL
            UNION SELECT DISTINCT name_batayidar FROM threshar
            UNION SELECT DISTINCT name_batayidar FROM master_batayidar
            ORDER BY name_batayidar
        """)
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_crops_from_database():
    conn = get_db_connection()
    if not conn: return []
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT crop FROM tractor WHERE crop IS NOT NULL
            UNION SELECT DISTINCT crop FROM threshar
            UNION SELECT DISTINCT crop FROM crop
            ORDER BY crop
        """)
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_fertilizer_products():
    conn = get_db_connection()
    if not conn: return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT product_name FROM fertilizer_purchase WHERE product_name IS NOT NULL AND product_name != '' ORDER BY product_name")
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_fertilizer_stock():
    conn = get_db_connection()
    if not conn: return []
    try:
        cur = conn.cursor()
        cur.execute("""SELECT product_name, current_quantity, display_unit, bag_capacity
                       FROM fertilizer_stock WHERE current_quantity > 0.001
                       ORDER BY product_name""")
        rows = cur.fetchall()
        cur.close(); conn.close()

        stock = []
        for r in rows:
            product_name = r[0]
            qty          = float(r[1] or 0)
            display_unit = r[2] or 'KG'
            bag_capacity = float(r[3] or 50.0)

            known_bag = get_bag_size_for_product(product_name)
            if known_bag:
                bag_capacity = known_bag

            if bag_capacity > 0:
                full_bags = int(qty // bag_capacity)
                remaining = round(qty - (full_bags * bag_capacity), 2)
            else:
                full_bags = 0
                remaining = qty

            is_urea = 'urea' in str(product_name).lower()

            stock.append({
                'product_name':     product_name,
                'current_quantity': qty,
                'display_unit':     display_unit,
                'bag_capacity':     bag_capacity,
                'full_bags':        full_bags,
                'remaining':        remaining,
                'is_urea':          is_urea,
                'qty':              qty,
                'quantity':         qty,
                'stock_qty':        qty,
                'total':            qty,
                'qty_in_kg':        qty,
                'total_kg':         qty,
                'total_qty':        qty,
                'qty_kg':           qty,
                'quantity_kg':      qty,
                'bags':             full_bags,
                'total_bags':       full_bags,
                'bag_count':        full_bags,
                'num_bags':         full_bags,
                'bags_full':        full_bags,
                'remaining_kg':     remaining,
                'remaining_qty':    remaining,
                'loose_kg':         remaining,
                'leftover':         remaining,
                'left':             remaining,
                'unit':             display_unit,
                'capacity':         bag_capacity,
                'bag_size':         bag_capacity,
                'bag_capacity_kg':  bag_capacity,
                'bag_weight':       bag_capacity,
            })
        return stock
    except Exception as e:
        logger.error(f"get_fertilizer_stock error: {e}")
        return []

def get_medicine_names_from_purchase():
    conn = get_db_connection()
    if not conn: return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT m_name FROM medicine_purchase ORDER BY m_name")
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_weedicide_names_from_purchase():
    conn = get_db_connection()
    if not conn: return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT m_name FROM weedicide_purchase ORDER BY m_name")
        result = [row[0] for row in cur.fetchall()]
        cur.close(); conn.close()
        return result
    except Exception:
        return []

def get_medicine_stock():
    conn = get_db_connection()
    if not conn: return []
    try:
        cur = conn.cursor()
        cur.execute("""SELECT medicine_name, current_quantity, unit
                       FROM medicine_stock WHERE current_quantity > 0.001
                       ORDER BY medicine_name""")
        rows = cur.fetchall()
        cur.close(); conn.close()

        stock = []
        for r in rows:
            stock.append({
                'medicine_name':    r[0],
                'current_quantity': float(r[1] or 0),
                'unit':             r[2] or 'ml'
            })
        return stock
    except Exception as e:
        logger.error(f"get_medicine_stock error: {e}")
        return []

# ================================================
# CROP DETECTION
# ================================================
def is_wheat_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['wheat', 'गेहूं', 'गेहूँ', 'gehu', 'gehoon',
                                'गेनहू', 'genhu', 'गेनूद', 'genud', 'गेनू', 'genu',
                                'गेहु', 'gehun', 'गेन्हू', 'गेहू', 'गज्ञा'])

def is_chana_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['chana', 'चना', 'channa', 'chan'])

def is_paddy_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['paddy', 'धान', 'dhaan', 'dhan'])

def is_moong_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['moong', 'मूंग', 'mung', 'moog'])

def calculate_seed_return(crop_name, seed_qty):
    try:
        if not seed_qty: return 0
        if not crop_name: return float(seed_qty)
        if is_wheat_crop(crop_name): return float(seed_qty) * 1.5
        if is_chana_crop(crop_name): return float(seed_qty) * 1.5
        if is_paddy_crop(crop_name): return float(seed_qty) * 2
        if is_moong_crop(crop_name): return float(seed_qty) * 2
        return float(seed_qty)
    except Exception:
        return float(seed_qty) if seed_qty else 0

def calculate_koota(crop_name, seed_qty):
    try:
        if not seed_qty: return 0
        if not crop_name: return 0
        if is_wheat_crop(crop_name): return float(seed_qty)
        if is_chana_crop(crop_name): return float(seed_qty) / 2
        return 0
    except Exception:
        return 0

# ================================================
# PRODUCTION ENTRIES HELPERS (NEW)
# ================================================
def parse_production_entries(raw_texts):
    """Turn raw_entries strings like '34, 45 50' into a flat list of floats."""
    values = []
    for raw in raw_texts:
        if not raw:
            continue
        for part in str(raw).replace(',', ' ').split():
            try:
                values.append(float(part))
            except ValueError:
                continue
    return values


def build_production_grid_html(values, pairs_per_row=None, avail_mm=134.0):
    """Multi-column grid of (slip no, qty) pairs as an HTML table.
    Column widths are computed from the data (digit counts) and the number of
    pairs per row is chosen so the grid fills the available width."""
    if not values:
        return '<p style="text-align:center;color:#666;">No production entries</p>'

    CHAR_MM = 1.6        # approx width of one character at 8.5pt
    PAD_MM = 1.8         # cell padding allowance
    slip_chars = len(str(len(values)))
    qty_chars = max(len(f"{v:,.2f}") for v in values)
    slip_w = slip_chars * CHAR_MM + PAD_MM
    qty_w = qty_chars * CHAR_MM + PAD_MM
    pair_w = slip_w + qty_w

    if not pairs_per_row:
        pairs_per_row = int(avail_mm // pair_w)
        pairs_per_row = max(3, min(12, pairs_per_row))
        pairs_per_row = min(pairs_per_row, len(values))

    total_w = pair_w * pairs_per_row
    slip_pct = slip_w / total_w * 100
    qty_pct = qty_w / total_w * 100
    colgroup = "<colgroup>" + (
        f"<col style='width:{slip_pct:.2f}%'><col style='width:{qty_pct:.2f}%'>"
    ) * pairs_per_row + "</colgroup>"

    pairs = [(i, v) for i, v in enumerate(values, 1)]
    while len(pairs) % pairs_per_row != 0:
        pairs.append((None, None))

    head = "".join("<th class='slip'>#</th><th class='num'>Qty</th>" for _ in range(pairs_per_row))
    body = ""
    for i in range(0, len(pairs), pairs_per_row):
        cells = ""
        for slip, qty in pairs[i:i + pairs_per_row]:
            if slip is None:
                cells += "<td class='slip'></td><td class='num'></td>"
            else:
                cells += f"<td class='slip'>{slip}</td><td class='num'>{qty:,.2f}</td>"
        body += f"<tr>{cells}</tr>"

    return (f"<table class='prod-grid'>{colgroup}<thead><tr>{head}</tr></thead>"
            f"<tbody>{body}</tbody></table>")


# ================================================
# QR CODE HELPER
# ================================================
def build_upi_qr_image(amount, note=UPI_NOTE, size_cm=3.2):
    if not QRCODE_AVAILABLE:
        raise RuntimeError("qrcode/Pillow not available. Run: pip install pillow")
    amt_str = f"{float(amount or 0):.2f}"
    from urllib.parse import quote
    upi_url = (
        f"upi://pay?pa={quote(UPI_ID)}"
        f"&pn={quote(UPI_PAYEE_NAME)}"
        f"&am={amt_str}"
        f"&cu=INR"
        f"&tn={quote(note)}"
    )
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=10, border=1)
    qr.add_data(upi_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return RLImage(buf, width=size_cm*cm, height=size_cm*cm), upi_url, amt_str

# ================================================
# PDF HEADER HELPER
# ================================================
def build_pdf_header():
    from reportlab.platypus import Flowable

    class HeaderFlowable(Flowable):
        def __init__(self, width, height=1.6*cm):
            Flowable.__init__(self)
            self.width = width
            self.height = height

        def wrap(self, availWidth, availHeight):
            self.width = availWidth
            return (self.width, self.height)

        def draw(self):
            c = self.canv
            h = self.height
            y_bottom = 0

            tile_size = 1.1 * cm
            tile_x = 0
            tile_y = y_bottom + (h - tile_size) / 2.0
            c.setFillColor(colors.HexColor('#3F6B33'))
            c.setStrokeColor(colors.HexColor('#3F6B33'))
            c.roundRect(tile_x, tile_y, tile_size, tile_size, 4, stroke=0, fill=1)

            c.setFillColor(colors.white)
            c.rect(tile_x + 0.18*cm, tile_y + 0.45*cm, 0.55*cm, 0.28*cm, stroke=0, fill=1)
            c.rect(tile_x + 0.42*cm, tile_y + 0.70*cm, 0.28*cm, 0.22*cm, stroke=0, fill=1)
            c.circle(tile_x + 0.72*cm, tile_y + 0.38*cm, 0.13*cm, stroke=0, fill=1)
            c.circle(tile_x + 0.28*cm, tile_y + 0.28*cm, 0.09*cm, stroke=0, fill=1)
            c.rect(tile_x + 0.50*cm, tile_y + 0.85*cm, 0.06*cm, 0.15*cm, stroke=0, fill=1)

            title_x = tile_x + tile_size + 0.35*cm
            title_y = y_bottom + h * 0.55

            c.setFillColor(colors.HexColor('#26301E'))
            c.setFont(BOLD_FONT, 16)
            c.drawString(title_x, title_y, "Daily Tractor")

            w1 = c.stringWidth("Daily Tractor ", BOLD_FONT, 16)
            c.setFillColor(colors.HexColor('#B9860F'))
            c.drawString(title_x + w1, title_y, "Report")

            c.setFillColor(colors.HexColor('#5B6350'))
            c.setFont(HINDI_FONT, 9)
            c.drawString(title_x, title_y - 0.42*cm,
                         "View records, payments & generate reports")

    return HeaderFlowable

# ================================================
# HOME + STOCK
# ================================================
@app.route("/")
@app.route("/index")
def home():
    farmers = get_farmers_from_database()
    stock = get_fertilizer_stock()
    return render_template("home.html", farmers=farmers, stock=stock)

@app.route("/stock")
def view_stock():
    stock = get_fertilizer_stock()
    total_items = len(stock)
    total_quantity = sum(item['current_quantity'] for item in stock) if stock else 0
    return render_template("stock.html", stock=stock, total_items=total_items, total_quantity=total_quantity)

@app.route("/stock/initialize", methods=["POST"])
def initialize_stock():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('view_stock'))
    try:
        cur = conn.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS fertilizer_stock (
                        stock_id SERIAL PRIMARY KEY,
                        product_name VARCHAR(150) UNIQUE NOT NULL,
                        current_quantity NUMERIC(12,2) DEFAULT 0 NOT NULL,
                        unit VARCHAR(50) DEFAULT 'KG',
                        display_unit VARCHAR(20) DEFAULT 'KG',
                        bag_capacity NUMERIC(12,2) DEFAULT 50.0,
                        reorder_level NUMERIC(12,2) DEFAULT 10,
                        last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        conn.commit()
        cur.execute("DELETE FROM fertilizer_stock")
        cur.execute("""INSERT INTO fertilizer_stock (product_name, current_quantity, unit, display_unit, bag_capacity)
                       SELECT product_name, SUM(qty), 'KG', MAX(unit), 50.0
                       FROM fertilizer_purchase
                       WHERE product_name IS NOT NULL AND product_name != ''
                       GROUP BY product_name
                       ON CONFLICT (product_name) DO UPDATE SET
                           current_quantity = EXCLUDED.current_quantity,
                           unit = EXCLUDED.unit,
                           display_unit = EXCLUDED.display_unit,
                           bag_capacity = EXCLUDED.bag_capacity,
                           last_updated = CURRENT_TIMESTAMP""")
        conn.commit()
        cur.close(); conn.close()
        flash("Stock initialized successfully!", "success")
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
    return redirect(url_for('view_stock'))

@app.route("/stock/update", methods=["POST"])
def update_stock_manual():
    product_name = request.form.get('product_name', '').strip()
    new_quantity = request.form.get('new_quantity', '').strip()
    display_unit = request.form.get('display_unit', 'KG').strip()
    bag_capacity = request.form.get('bag_capacity', '').strip()
    if not product_name or not new_quantity:
        flash("Product name and quantity are required", "error")
        return redirect(url_for('view_stock'))
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('view_stock'))
    try:
        cur = conn.cursor()
        qty = float(new_quantity)
        cur.execute("SELECT stock_id FROM fertilizer_stock WHERE product_name = %s", (product_name,))
        if cur.fetchone():
            cur.execute("""UPDATE fertilizer_stock SET current_quantity = %s, display_unit = %s,
                           bag_capacity = %s, last_updated = CURRENT_TIMESTAMP
                           WHERE product_name = %s""",
                        (qty, display_unit, float(bag_capacity) if bag_capacity else 50.0, product_name))
        else:
            cur.execute("""INSERT INTO fertilizer_stock (product_name, current_quantity, unit, display_unit, bag_capacity)
                           VALUES (%s, %s, 'KG', %s, %s)""",
                        (product_name, qty, display_unit, float(bag_capacity) if bag_capacity else 50.0))
        conn.commit()
        cur.close(); conn.close()
        flash(f"Stock updated for {product_name}", "success")
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
    return redirect(url_for('view_stock'))

# ================================================
# GET FERTILIZER PRICE
# ================================================
@app.route("/get_fertilizer_price")
def get_fertilizer_price():
    product_name   = request.args.get('product_name', '').strip()
    requested_unit = (request.args.get('unit') or 'KG').strip()

    if not product_name:
        return jsonify({'price': None, 'error': 'Product name required'})

    conn = get_db_connection()
    if not conn:
        return jsonify({'price': None, 'error': 'Database connection failed'})

    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT rate, unit, qty
            FROM fertilizer_purchase
            WHERE product_name = %s
            ORDER BY i_date DESC, sl_no DESC
            LIMIT 1
        """, (product_name,))
        row = cur.fetchone()
        cur.close(); conn.close()

        if not row:
            return jsonify({'price': None, 'error': 'Price not found'})

        rate        = float(row[0] or 0)
        stored_unit = (row[1] or '').strip()
        stored_qty  = float(row[2] or 0)

        bag_kg = get_bag_size_for_product(product_name)
        if not bag_kg and stored_unit.lower() == 'bag' and stored_qty > 0:
            bag_kg = stored_qty

        if bag_kg and bag_kg > 0 and rate > 0:
            price_per_kg = rate / bag_kg

            if requested_unit.upper() in ('KG', 'KGS', 'KILOGRAM', 'KILOGRAMS'):
                return jsonify({
                    'price':        price_per_kg,
                    'unit':         'KG',
                    'display_rate': rate,
                    'display_unit': 'bag',
                    'bag_kg':       bag_kg,
                })
            elif requested_unit.lower() == 'bag':
                return jsonify({
                    'price':        rate,
                    'unit':         'bag',
                    'display_rate': rate,
                    'display_unit': 'bag',
                    'bag_kg':       bag_kg,
                })
            elif requested_unit.lower() == 'g':
                return jsonify({
                    'price':        price_per_kg / 1000,
                    'unit':         'g',
                    'display_rate': rate,
                    'display_unit': 'bag',
                    'bag_kg':       bag_kg,
                })

        return jsonify({
            'price':        rate,
            'unit':         stored_unit or 'KG',
            'display_rate': rate,
            'display_unit': stored_unit or 'KG',
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'price': None, 'error': str(e)})

# ================================================
# FERTILIZER PURCHASE
# ================================================
@app.route("/fertilizer_purchase_form")
def fertilizer_purchase_form():
    return render_template("fertilizer_purchase_form.html")

@app.route("/fertilizer_purchase_list")
def fertilizer_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, i_date, permit_no, product_name, qty, rate, unit, amount, bill_path, farmer_name
                       FROM fertilizer_purchase ORDER BY i_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("fertilizer_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/fertilizer_purchase", methods=["POST"])
def insert_fertilizer_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_purchase_form'))
    cur = conn.cursor()
    try:
        i_date = request.form.get('i_date', '')
        permit_no = request.form.get('permit_no', '')
        farmer_name = request.form.get('farmer_name', '').strip()
        
        if not i_date or not permit_no or not farmer_name:
            flash('Date, permit number, and farmer name are required', 'error')
            return redirect(url_for('fertilizer_purchase_form'))
            
        bill_path = None
        if 'bill_file' in request.files:
            file = request.files['bill_file']
            if file and file.filename != '' and allowed_file(file.filename):
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                filename = secure_filename(file.filename)
                name, ext = os.path.splitext(filename)
                unique_filename = f"{name}_{timestamp}{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, unique_filename))
                bill_path = f"/static/uploads/bills/{unique_filename}"
        for key in request.form.keys():
            if key.startswith('product_name_'):
                num = key.split('_')[-1]
                product_name = request.form.get(f'product_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                rate = request.form.get(f'rate_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'KG').strip()
                if product_name and qty and rate:
                    cur.execute("""INSERT INTO fertilizer_purchase
                                   (i_date, permit_no, farmer_name, product_name, qty, rate, unit, bill_path)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                                (i_date, permit_no, farmer_name, product_name, float(qty), float(rate), unit, bill_path))
        conn.commit()
        flash('✅ Fertilizer purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('fertilizer_purchase_form'))

# ================================================
# FERTILIZER USES
# ================================================
@app.route("/fertilizer_uses_form")
def fertilizer_uses_form():
    return render_template("fertilizer_uses_form.html",
                          names=get_batayidars(),
                          crops=get_crops(),
                          stock=get_fertilizer_stock(),
                          fertilizer_products=get_fertilizer_products())

@app.route("/insert/fertilizer_uses", methods=["POST"])
def insert_fertilizer_uses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_uses_form'))
    cur = conn.cursor()
    try:
        i_date = request.form.get('i_date', '')
        name_batayidar = request.form.get('name_batayidar', '')
        crop = request.form.get('crop', '')
        if not i_date or not name_batayidar or not crop:
            flash('All fields are required', 'error')
            return redirect(url_for('fertilizer_uses_form'))
        for key in request.form.keys():
            if key.startswith('product_name_'):
                num = key.split('_')[-1]
                product_name = request.form.get(f'product_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                price = request.form.get(f'price_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'KG').strip()
                if product_name and qty and price:
                    cur.execute("""INSERT INTO fertilizer_uses
                                   (i_date, name_batayidar, crop, product_name, qty, price, unit)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                                (i_date, name_batayidar, crop, product_name, float(qty), float(price), unit))
        conn.commit()
        flash('✅ Fertilizer usage record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('fertilizer_uses_form'))

# ================================================
# MEDICINE
# ================================================
@app.route("/medicine_purchase_form")
def medicine_purchase_form():
    return render_template("medicine_purchase_form.html")

@app.route("/medicine_purchase_list")
def medicine_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, p_date, m_name, qty, unit_qty, unit,
                              (qty * unit_qty) as total_qty, price, amount, bill_path, medi_use_for
                       FROM medicine_purchase ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("medicine_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/medicine_purchase", methods=["POST"])
def insert_medicine_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('medicine_purchase_form'))
    cur = conn.cursor()
    try:
        p_date = request.form.get('p_date', '')
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('medicine_purchase_form'))
        bill_path = None
        if 'bill_file' in request.files:
            file = request.files['bill_file']
            if file and file.filename != '' and allowed_file(file.filename):
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                filename = secure_filename(file.filename)
                name, ext = os.path.splitext(filename)
                unique_filename = f"{name}_{timestamp}{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, unique_filename))
                bill_path = f"/static/uploads/bills/{unique_filename}"
        for key in request.form.keys():
            if key.startswith('m_name_'):
                num = key.split('_')[-1]
                m_name = request.form.get(f'm_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'ml')
                price = request.form.get(f'price_{num}', '').strip()
                medi_use_for = request.form.get(f'medi_use_for_{num}', '').strip()
                if m_name and qty and unit_qty and price:
                    cur.execute("""INSERT INTO medicine_purchase
                                   (p_date, m_name, qty, unit_qty, unit, price, bill_path, medi_use_for)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                                (p_date, m_name, float(qty), float(unit_qty), unit, float(price), bill_path, medi_use_for or None))
        conn.commit()
        flash('✅ Medicine purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('medicine_purchase_form'))

@app.route("/medicine_uses_form")
def medicine_uses_form():
    return render_template("medicine_uses_form.html",
                          names=get_batayidars(),
                          crops=get_crops(),
                          medicine_names=get_medicine_names_from_purchase(),
                          medicine_stock=get_medicine_stock())

@app.route("/insert/medicine_uses", methods=["POST"])
def insert_medicine_uses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('medicine_uses_form'))
    cur = conn.cursor()
    try:
        p_date = request.form.get('p_date', '')
        name_batayidar = request.form.get('name_batayidar', '')
        crop = request.form.get('crop', '')
        if not p_date or not name_batayidar or not crop:
            flash('All fields are required', 'error')
            return redirect(url_for('medicine_uses_form'))
        for key in request.form.keys():
            if key.startswith('medicine_name_'):
                num = key.split('_')[-1]
                medicine_name = request.form.get(f'medicine_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'ml')
                purchase_price = request.form.get(f'purchase_price_{num}', '').strip()
                
                if medicine_name and qty and unit_qty and purchase_price:
                    total_qty_used = float(qty) * float(unit_qty)
                    price_per_unit = float(purchase_price) / float(unit_qty)
                    amount = total_qty_used * price_per_unit

                    cur.execute("""INSERT INTO medicine_uses
                                   (p_date, name_batayidar, crop, medicine_name, qty, unit_qty, unit, price, amount)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                                (p_date, name_batayidar, crop, medicine_name,
                                 float(qty), float(unit_qty), unit, float(purchase_price), amount))
        conn.commit()
        flash('✅ Medicine usage record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('medicine_uses_form'))

@app.route("/initialize_medicine_stock", methods=["POST"])
def initialize_medicine_stock_route():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('medicine_uses_form'))
    
    try:
        cur = conn.cursor()
        
        cur.execute("""CREATE TABLE IF NOT EXISTS medicine_stock (
                        stock_id SERIAL PRIMARY KEY,
                        medicine_name VARCHAR(150) UNIQUE NOT NULL,
                        current_quantity NUMERIC(12,2) DEFAULT 0 NOT NULL,
                        unit VARCHAR(50) DEFAULT 'ml',
                        last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        conn.commit()

        cur.execute("DELETE FROM medicine_stock")

        cur.execute("""
            INSERT INTO medicine_stock (medicine_name, current_quantity, unit)
            SELECT m_name, SUM(qty * unit_qty), MAX(unit)
            FROM medicine_purchase
            WHERE m_name IS NOT NULL AND m_name != ''
            GROUP BY m_name
            ON CONFLICT (medicine_name) DO UPDATE SET
                current_quantity = EXCLUDED.current_quantity,
                unit = EXCLUDED.unit,
                last_updated = CURRENT_TIMESTAMP
        """)
        
        conn.commit()
        flash("✅ Medicine stock initialized successfully!", "success")
        
    except Exception as e:
        conn.rollback()
        flash(f"Error initializing stock: {str(e)}", "error")
        traceback.print_exc()
    finally:
        cur.close()
        conn.close()
        
    return redirect(url_for('medicine_uses_form'))

@app.route("/get_medicine_purchase_details")
def get_medicine_purchase_details():
    medicine_name = request.args.get('medicine_name', '').strip()
    if not medicine_name:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Medicine name required'})

    conn = get_db_connection()
    if not conn:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Database connection failed'})

    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT price, unit_qty, unit
            FROM medicine_purchase
            WHERE m_name = %s
            ORDER BY p_date DESC, sl_no DESC
            LIMIT 1
        """, (medicine_name,))
        row = cur.fetchone()
        cur.close(); conn.close()

        if not row:
            return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Price not found'})

        return jsonify({
            'price':    float(row[0] or 0),
            'unit_qty': float(row[1] or 0),
            'unit':     row[2] or 'ml'
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': str(e)})

# ================================================
# WEEDICIDE
# ================================================
@app.route("/weedicide_purchase_form")
def weedicide_purchase_form():
    return render_template("weedicide_purchase_form.html")

@app.route("/weedicide_purchase_list")
def weedicide_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, p_date, m_name, qty, unit_qty, unit,
                              (qty * unit_qty) as total_qty, price, amount, bill_path
                       FROM weedicide_purchase ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("weedicide_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/weedicide_purchase", methods=["POST"])
def insert_weedicide_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('weedicide_purchase_form'))
    cur = conn.cursor()
    try:
        p_date = request.form.get('p_date', '')
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('weedicide_purchase_form'))
        bill_path = None
        if 'bill_file' in request.files:
            file = request.files['bill_file']
            if file and file.filename != '' and allowed_file(file.filename):
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                filename = secure_filename(file.filename)
                name, ext = os.path.splitext(filename)
                unique_filename = f"{name}_{timestamp}{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, unique_filename))
                bill_path = f"/static/uploads/bills/{unique_filename}"
        for key in request.form.keys():
            if key.startswith('m_name_'):
                num = key.split('_')[-1]
                m_name = request.form.get(f'm_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'ml')
                price = request.form.get(f'price_{num}', '').strip()
                if m_name and qty and unit_qty and price:
                    cur.execute("""INSERT INTO weedicide_purchase
                                   (p_date, m_name, qty, unit_qty, unit, price, bill_path)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                                (p_date, m_name, float(qty), float(unit_qty), unit, float(price), bill_path))
        conn.commit()
        flash('✅ Weedicide purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('weedicide_purchase_form'))

@app.route("/weedicide_uses_form")
def weedicide_uses_form():
    return render_template("weedicide_uses_form.html",
                          names=get_batayidars(),
                          crops=get_crops(),
                          weedicide_names=get_weedicide_names_from_purchase())

@app.route("/insert/weedicide_uses", methods=["POST"])
def insert_weedicide_uses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('weedicide_uses_form'))
    cur = conn.cursor()
    try:
        p_date = request.form.get('p_date', '')
        name_batayidar = request.form.get('name_batayidar', '')
        crop = request.form.get('crop', '')
        if not p_date or not name_batayidar or not crop:
            flash('All fields are required', 'error')
            return redirect(url_for('weedicide_uses_form'))
        for key in request.form.keys():
            if key.startswith('medicine_name_'):
                num = key.split('_')[-1]
                medicine_name = request.form.get(f'medicine_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'ml')
                purchase_price = request.form.get(f'purchase_price_{num}', '').strip()
                if medicine_name and qty and unit_qty and purchase_price:
                    total_qty_used = float(qty) * float(unit_qty)
                    price_per_unit = float(purchase_price) / float(unit_qty)
                    amount = total_qty_used * price_per_unit
                    cur.execute("""INSERT INTO weedicide_uses
                                   (p_date, name_batayidar, crop, medicine_name, qty, unit_qty, unit, price, amount)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                                (p_date, name_batayidar, crop, medicine_name,
                                 float(qty), float(unit_qty), unit, float(purchase_price), amount))
        conn.commit()
        flash('✅ Weedicide usage record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('weedicide_uses_form'))

# ================================================
# SUGARCANE
# ================================================
@app.route("/sugarcane_form")
def sugarcane_form():
    return render_template("sugarcane_form.html", names=get_batayidars())

@app.route("/sugarcane_list")
def sugarcane_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                              transport_charge, t_amount, harvesting_charge, h_amount, net_amount,
                              name_batayidar, reasion, receipt
                       FROM sugarcane_n ORDER BY s_date DESC, sl_no DESC""")
        entries = cur.fetchall()
        cur.close(); conn.close()
        return render_template("sugarcane_list.html", entries=entries)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/sugarcane_n", methods=["POST"])
def insert_sugarcane_n():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_form'))
    cur = conn.cursor()
    try:
        receipt_path = None
        if 'receipt_file' in request.files:
            file = request.files['receipt_file']
            if file and file.filename != '' and allowed_file(file.filename):
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                filename = secure_filename(file.filename)
                name, ext = os.path.splitext(filename)
                unique_filename = f"{name}_{timestamp}{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, unique_filename))
                receipt_path = f"/static/uploads/bills/{unique_filename}"
        cur.execute("""INSERT INTO sugarcane_n
                       (s_date, slipno, vehicle, contractor, net_wet, rate,
                        transport_charge, harvesting_charge, name_batayidar, reasion, receipt)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (request.form['s_date'], request.form['slipno'],
                     request.form['vehicle'], request.form['contractor'],
                     request.form['net_wet'], request.form['rate'],
                     request.form['transport_charge'], request.form['harvesting_charge'],
                     request.form['name_batayidar'], request.form.get('reasion', ''), receipt_path))
        conn.commit()
        flash('✅ Sugarcane record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_form'))

@app.route("/sugarcane_transport_form")
def sugarcane_transport_form():
    return render_template("sugarcane_transport_form.html")

@app.route("/insert/sugarcane_transport", methods=["POST"])
def insert_sugarcane_transport():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_transport_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO sugarcane_transport (i_date, slip_no, i_name, wet, transport_charge) VALUES (%s,%s,%s,%s,%s)",
                    (request.form['i_date'], request.form['slip_no'],
                     request.form['i_name'], request.form['wet'],
                     request.form['transport_charge']))
        conn.commit()
        flash('✅ Transport record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_transport_form'))

# ================================================
# SUGARCANE REPORT
# ================================================
@app.route("/sugarcane_report", methods=["GET", "POST"])
def sugarcane_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return render_template("sugarcane.html", farmers=[], selected_farmer=None)
    try:
        cur = conn.cursor()
        selected_farmer = request.form.get('farmer', '')
        from_date = request.form.get('from_date', '').strip()
        to_date = request.form.get('to_date', '').strip()
        selected_fy = request.form.get('fy', '').strip()
        from_date, to_date = resolve_fy_dates('sugarcane', from_date, to_date, selected_fy)

        cur.execute("SELECT DISTINCT name_batayidar FROM sugarcane_n ORDER BY name_batayidar")
        farmers = [row[0] for row in cur.fetchall()]

        sugarcane_transactions = []
        fertilizer_transactions = []
        medicine_transactions = []
        s_amount = s_net_wet = s_t_amt = s_tc = s_h_amt = s_net_amount = 0.0
        f_total = m_total = 0.0

        if selected_farmer:
            sc_where = "WHERE name_batayidar = %s"
            sc_params = [selected_farmer]
            if from_date:
                sc_where += " AND s_date >= %s"
                sc_params.append(from_date)
            if to_date:
                sc_where += " AND s_date <= %s"
                sc_params.append(to_date)

            cur.execute(f"""SELECT s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                                  transport_charge, t_amount, harvesting_charge, h_amount, net_amount
                           FROM sugarcane_n {sc_where}
                           ORDER BY s_date DESC, sl_no DESC""", tuple(sc_params))
            sugarcane_transactions = cur.fetchall()
            for t in sugarcane_transactions:
                s_amount += float(t[6] or 0)
                s_net_wet += float(t[4] or 0)
                s_t_amt += float(t[8] or 0)
                s_tc += float(t[7] or 0)
                s_h_amt += float(t[10] or 0)
                s_net_amount += float(t[11] or 0)

            f_where = "WHERE name_batayidar = %s"
            f_params = [selected_farmer]
            if from_date:
                f_where += " AND i_date >= %s"
                f_params.append(from_date)
            if to_date:
                f_where += " AND i_date <= %s"
                f_params.append(to_date)

            cur.execute(f"""SELECT i_date, product_name, qty, price, amount
                           FROM fertilizer_uses {f_where}
                           ORDER BY i_date DESC""", tuple(f_params))
            fertilizer_transactions = cur.fetchall()
            f_total = sum(float(t[4] or 0) for t in fertilizer_transactions)

            m_where = "WHERE name_batayidar = %s"
            m_params = [selected_farmer]
            if from_date:
                m_where += " AND p_date >= %s"
                m_params.append(from_date)
            if to_date:
                m_where += " AND p_date <= %s"
                m_params.append(to_date)

            cur.execute(f"""SELECT p_date, medicine_name, qty, price, amount
                           FROM medicine_uses {m_where}
                           ORDER BY p_date DESC""", tuple(m_params))
            medicine_transactions = cur.fetchall()
            m_total = sum(float(t[4] or 0) for t in medicine_transactions)

        total_expenses = s_t_amt + f_total + m_total
        net_amount = s_amount - total_expenses
        half_harvest = s_h_amt / 2
        quarter_share = net_amount / 4
        farmer_share = quarter_share - half_harvest

        cur.close(); conn.close()
        return render_template("sugarcane.html",
            farmers=farmers, selected_farmer=selected_farmer,
            from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            sugarcane_transactions=sugarcane_transactions,
            fertilizer_transactions=fertilizer_transactions,
            medicine_transactions=medicine_transactions,
            s_amount=s_amount, s_net_wet=s_net_wet, s_t_amt=s_t_amt,
            s_tc=s_tc, s_h_amt=s_h_amt, s_net_amount=s_net_amount,
            f_total=f_total, m_total=m_total,
            total_expenses=total_expenses, net_amount=net_amount,
            net_price=net_amount, quarter_share=quarter_share,
            half_harvest=half_harvest, farmer_share=farmer_share)
    except Exception as e:
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
        try: conn.close()
        except: pass
        return render_template("sugarcane.html",
            farmers=[], selected_farmer=None, from_date='', to_date='',
            sugarcane_transactions=[], fertilizer_transactions=[],
            medicine_transactions=[], s_amount=0, s_net_wet=0, s_t_amt=0,
            s_tc=0, s_h_amt=0, s_net_amount=0, f_total=0, m_total=0,
            total_expenses=0, net_amount=0, net_price=0,
            quarter_share=0, half_harvest=0, farmer_share=0)

@app.route("/download-sugarcane-pdf")
def download_sugarcane_pdf():
    try:
        if not PLAYWRIGHT_AVAILABLE:
            flash("Playwright not available.", "error")
            return redirect(url_for('sugarcane_report'))
        farmer = request.args.get('farmer', '')
        from_date = request.args.get('from_date', '').strip()
        to_date = request.args.get('to_date', '').strip()

        if not farmer:
            flash("Please select a farmer first", "error")
            return redirect(url_for('sugarcane_report'))
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('sugarcane_report'))
        cur = conn.cursor()

        sc_where = "WHERE name_batayidar = %s"
        sc_params = [farmer]
        if from_date:
            sc_where += " AND s_date >= %s"
            sc_params.append(from_date)
        if to_date:
            sc_where += " AND s_date <= %s"
            sc_params.append(to_date)

        cur.execute(f"""SELECT s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                              transport_charge, t_amount, harvesting_charge, h_amount, net_amount
                       FROM sugarcane_n {sc_where}
                       ORDER BY s_date DESC, sl_no DESC""", tuple(sc_params))
        sugarcane_rows = cur.fetchall()

        f_where = "WHERE name_batayidar = %s"
        f_params = [farmer]
        if from_date:
            f_where += " AND i_date >= %s"
            f_params.append(from_date)
        if to_date:
            f_where += " AND i_date <= %s"
            f_params.append(to_date)

        cur.execute(f"""SELECT i_date, product_name, qty, price, amount
                       FROM fertilizer_uses {f_where}
                       ORDER BY i_date DESC""", tuple(f_params))
        fertilizer_rows = cur.fetchall()

        m_where = "WHERE name_batayidar = %s"
        m_params = [farmer]
        if from_date:
            m_where += " AND p_date >= %s"
            m_params.append(from_date)
        if to_date:
            m_where += " AND p_date <= %s"
            m_params.append(to_date)

        cur.execute(f"""SELECT p_date, medicine_name, qty, price, amount
                       FROM medicine_uses {m_where}
                       ORDER BY p_date DESC""", tuple(m_params))
        medicine_rows = cur.fetchall()
        cur.close(); conn.close()

        s_amount = sum(float(r[6] or 0) for r in sugarcane_rows)
        s_net_wet = sum(float(r[4] or 0) for r in sugarcane_rows)
        s_t_amt = sum(float(r[8] or 0) for r in sugarcane_rows)
        s_h_amt = sum(float(r[10] or 0) for r in sugarcane_rows)
        s_tc = sum(float(r[7] or 0) for r in sugarcane_rows)
        s_net_amount = sum(float(r[11] or 0) for r in sugarcane_rows)
        f_total = sum(float(r[4] or 0) for r in fertilizer_rows)
        m_total = sum(float(r[4] or 0) for r in medicine_rows)
        total_expenses = s_t_amt + f_total + m_total
        net_amount = s_amount - total_expenses
        half_harvest = s_h_amt / 2
        quarter_share = net_amount / 4
        farmer_share = quarter_share - half_harvest

        def _d(v): return v.strftime('%d/%m/%y') if v else ''
        def _n(v):
            try: return f"{float(v or 0):,.2f}"
            except: return "0.00"
        def _esc(v):
            s = str(v) if v is not None else ''
            return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        sc_rows = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_esc(r[1])}</td>
            <td>{_esc(r[2])}</td><td>{_esc(r[3])}</td>
            <td class="num">{_n(r[4])}</td><td class="num">{_n(r[5])}</td>
            <td class="num">Rs. {_n(r[6])}</td><td class="num">{_n(r[7])}</td>
            <td class="num">{_n(r[8])}</td><td class="num">{_n(r[9])}</td>
            <td class="num">{_n(r[10])}</td><td class="num">{_n(r[11])}</td>
        </tr>""" for r in sugarcane_rows)

        f_rows = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_esc(r[1])}</td>
            <td class="num">{_n(r[2])}</td><td class="num">Rs. {_n(r[3])}</td>
            <td class="num">Rs. {_n(r[4])}</td>
        </tr>""" for r in fertilizer_rows)

        m_rows = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_esc(r[1])}</td>
            <td class="num">{_n(r[2])}</td><td class="num">Rs. {_n(r[3])}</td>
            <td class="num">Rs. {_n(r[4])}</td>
        </tr>""" for r in medicine_rows)

        print_date = datetime.now().strftime('%d/%m/%Y %H:%M')
        date_range_str = ""
        if from_date and to_date:
            date_range_str = f" &nbsp;|&nbsp; <b>Period:</b> {from_date} to {to_date}"
        elif from_date:
            date_range_str = f" &nbsp;|&nbsp; <b>From:</b> {from_date}"
        elif to_date:
            date_range_str = f" &nbsp;|&nbsp; <b>To:</b> {to_date}"

        html = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"><style>
@page {{ size: A4 landscape; margin: 8mm; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: "Noto Sans Devanagari", "Nirmala UI", "Mangal", sans-serif;
        font-size: 10pt; color: #1f2d24; }}
.cols {{ display: flex; gap: 10px; }}
.left {{ flex: 0 0 72%; }}
.right {{ flex: 1; }}
h2 {{ font-size: 12pt; padding: 5px 8px; background: #e6ebe0;
      border-left: 3px solid #4a7c4e; margin: 8px 0 0 0; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9pt; margin-bottom: 8px; }}
thead th {{ background: #d9e2d3; padding: 4px 3px; text-align: left;
            font-size: 8.5pt; border: 1px solid #b8c8b0; }}
tbody td {{ padding: 3px 4px; border: 1px solid #d9e2d3; font-size: 8.5pt; }}
td.num, th.num {{ text-align: right; }}
tr.total td {{ font-weight: 700; background: #f0f4ee; border-top: 1.2px solid #4a7c4e; }}
h3 {{ font-size: 11pt; padding: 5px 8px; background: #e6ebe0;
      border-left: 3px solid #4a7c4e; margin: 0 0 6px 0; }}
.summary-card {{ background: #f6f8f5; border: 1px solid #d9e2d3;
                 padding: 4px 8px; margin-bottom: 3px; }}
.summary-card .label {{ font-size: 8pt; color: #666; text-transform: uppercase; }}
.summary-card .value {{ font-size: 12pt; font-weight: 700; color: #2e6b3e; }}
.farmer-box {{ background: #e8f1e4; border: 1.5px solid #4a7c4e;
               padding: 6px 10px; margin-top: 6px; }}
.farmer-box .value {{ font-size: 15pt; font-weight: 700; color: #2e6b3e; }}
.page-header {{ display: flex; align-items: center; gap: 10px;
    padding-bottom: 8px; margin-bottom: 10px; border-bottom: 2px solid #4a7c4e; }}
.header-title {{ font-size: 20pt; font-weight: 700; color: #2e6b3e; }}
.report-info {{ display: flex; justify-content: space-between;
    font-size: 10pt; margin: -4px 0 10px 0; }}
</style></head><body>
<div class="page-header"><div class="header-title">Sugarcane Report</div></div>
<div class="report-info">
    <span><b>Farmer:</b> {farmer}{date_range_str}</span>
    <span><b>Date:</b> {print_date}</span>
</div>
<div class="cols">
<div class="left">
    <h2>SUGARCANE TRANSACTIONS</h2>
    <table><thead><tr>
        <th>Date</th><th>Slip No</th><th>Vehicle</th><th>Contractor</th>
        <th class="num">Net Wet</th><th class="num">Rate</th>
        <th class="num">Amount</th><th class="num">Transport</th>
        <th class="num">T.Amount</th><th class="num">Harvesting</th>
        <th class="num">H.Amount</th><th class="num">Net Amount</th>
    </tr></thead><tbody>
        {sc_rows or '<tr><td colspan="12" style="text-align:center;">No records</td></tr>'}
        <tr class="total"><td colspan="4"><b>TOTAL</b></td>
            <td class="num"><b>{_n(s_net_wet)}</b></td><td></td>
            <td class="num"><b>Rs. {_n(s_amount)}</b></td>
            <td class="num"><b>{_n(s_tc)}</b></td>
            <td class="num"><b>Rs. {_n(s_t_amt)}</b></td><td></td>
            <td class="num"><b>Rs. {_n(s_h_amt)}</b></td>
            <td class="num"><b>Rs. {_n(s_net_amount)}</b></td>
        </tr>
    </tbody></table>
    <h2>FERTILIZER TRANSACTIONS</h2>
    <table><thead><tr><th>Date</th><th>Product</th>
        <th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th>
    </tr></thead><tbody>
        {f_rows or '<tr><td colspan="5" style="text-align:center;">No records</td></tr>'}
        <tr class="total"><td colspan="4"><b>Total</b></td>
            <td class="num"><b>Rs. {_n(f_total)}</b></td></tr>
    </tbody></table>
    <h2>MEDICINE TRANSACTIONS</h2>
    <table><thead><tr><th>Date</th><th>Medicine</th>
        <th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th>
    </tr></thead><tbody>
        {m_rows or '<tr><td colspan="5" style="text-align:center;">No records</td></tr>'}
        <tr class="total"><td colspan="4"><b>Total</b></td>
            <td class="num"><b>Rs. {_n(m_total)}</b></td></tr>
    </tbody></table>
</div>
<div class="right">
    <h3>FINANCIAL SUMMARY</h3>
    <div class="summary-card"><div class="label">Total Harvest Revenue</div>
        <div class="value">Rs. {s_amount:,.2f}</div></div>
    <div class="summary-card"><div class="label">Total Net Weight</div>
        <div class="value">{s_net_wet:,.2f}</div></div>
    <div class="summary-card"><div class="label">Transport Charges</div>
        <div class="value">Rs. {s_t_amt:,.2f}</div></div>
    <div class="summary-card"><div class="label">Fertilizer</div>
        <div class="value">Rs. {f_total:,.2f}</div></div>
    <div class="summary-card"><div class="label">Medicine</div>
        <div class="value">Rs. {m_total:,.2f}</div></div>
    <div class="summary-card"><div class="label">Total Expenses</div>
        <div class="value">Rs. {total_expenses:,.2f}</div></div>
    <div class="summary-card"><div class="label">Net Amount</div>
        <div class="value">Rs. {net_amount:,.2f}</div></div>
    <div class="summary-card"><div class="label">Quarter Share</div>
        <div class="value">Rs. {quarter_share:,.2f}</div></div>
    <div class="summary-card"><div class="label">Half Harvest</div>
        <div class="value">Rs. {half_harvest:,.2f}</div></div>
    <div class="farmer-box"><div class="label">FARMER FINAL SHARE:</div>
        <div class="value">Rs. {farmer_share:,.2f}</div></div>
</div>
</div></body></html>"""

        with sync_playwright() as p:
            browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page()
            page.set_content(html, wait_until='domcontentloaded')
            page.evaluate("() => document.fonts && document.fonts.ready")
            pdf_bytes = page.pdf(format='A4', landscape=True, print_background=True,
                                 margin={'top': '8mm', 'bottom': '8mm',
                                         'left': '8mm', 'right': '8mm'})
            browser.close()

        return send_file(BytesIO(pdf_bytes), as_attachment=True,
                        download_name=f"sugarcane_report_{sanitize_filename(farmer)}_{datetime.now().strftime('%Y%m%d')}.pdf",
                        mimetype='application/pdf')
    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for('sugarcane_report'))

# ================================================
# TRACTOR DAILY
# ================================================
@app.route("/tractor_daily_form")
def tractor_daily_form():
    reason_options = [
        ('बखरनी', 'बखरनी (Bakharani)'),
        ('प्लाऊ', 'प्लाऊ (Plough)'),
        ('ट्राली', 'ट्राली (Trolley)'),
        ('रोटरवेटर', 'रोटरवेटर (Rotavator)'),
        ('कैच व्हील', 'कैच व्हील (Cage Wheel )'),
        ('घारे', 'घारे (Ghare)')
    ]

    entries = []
    conn = get_db_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT sl_no, s_date, iname, phone, start_time, stop_time,
                       total_time, rate, amount, advance_amount, balance_amount,
                       reason, paid, COALESCE(remaining_balance, 0)
                FROM daily_tractor
                ORDER BY s_date DESC, sl_no DESC
                LIMIT 200
            """)
            for r in cur.fetchall():
                tt = r[6]
                if tt is not None and hasattr(tt, 'total_seconds'):
                    ts = tt.total_seconds()
                    duration = f"{int(ts // 3600)}h {int((ts % 3600) // 60)}m"
                else:
                    duration = str(tt) if tt else '0h 0m'

                entries.append({
                    'sl_no': r[0],
                    's_date': r[1],
                    'iname': r[2],
                    'phone': r[3],
                    'start_time': r[4],
                    'stop_time': r[5],
                    'total_time': duration,
                    'rate': float(r[7] or 0),
                    'amount': float(r[8] or 0),
                    'advance_amount': float(r[9] or 0),
                    'balance_amount': float(r[10] or 0),
                    'reason': r[11],
                    'paid': bool(r[12]),
                    'remaining_balance': float(r[13] or 0),
                })
            cur.close()
        except Exception as e:
            logger.error(f"Error fetching daily_tractor entries: {e}")
            traceback.print_exc()
        finally:
            conn.close()

    return render_template("tractor_daily_form.html",
                           names=get_batayidars(),
                           reason_options=reason_options,
                           entries=entries)

@app.route("/insert/daily_tractor", methods=["POST"])
def insert_tractor_daily():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_daily_form'))
    cur = conn.cursor()
    try:
        s_date = request.form.get('s_date')
        iname = request.form.get('iname')
        start_time = request.form.get('start_time')
        stop_time = request.form.get('stop_time')
        rate = float(request.form.get('rate', 0))
        advance_amount = float(request.form.get('advance_amount', 0))
        reason = request.form.get('reason', '').strip()
        phone = request.form.get('phone', '').strip()
        cur.execute("""INSERT INTO daily_tractor
                       (s_date, iname, start_time, stop_time, rate, advance_amount, reason, phone)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (s_date, iname, start_time, stop_time, rate, advance_amount, reason, phone))
        conn.commit()
        flash('✅ Tractor record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        traceback.print_exc()
    finally:
        cur.close(); conn.close()
    return redirect(url_for('tractor_daily_form'))

@app.route("/tractor_entries_pdf", methods=["POST"])
def tractor_entries_pdf():
    try:
        if not PLAYWRIGHT_AVAILABLE:
            flash("Playwright not available.", "error")
            return redirect(url_for('tractor_daily_form'))

        selected = request.form.getlist("selected")
        if not selected:
            flash("Please select at least one record.", "warning")
            return redirect(url_for('tractor_daily_form'))

        try:
            sl_nos = [int(s) for s in selected]
        except ValueError:
            flash("Invalid selection.", "error")
            return redirect(url_for('tractor_daily_form'))

        conn = get_db_connection()
        if not conn:
            flash("Database connection failed.", "error")
            return redirect(url_for('tractor_daily_form'))

        cur = conn.cursor()
        cur.execute("""
            SELECT sl_no, s_date, iname, phone, start_time, stop_time,
                   total_time, rate, amount, advance_amount, balance_amount,
                   reason, paid, COALESCE(remaining_balance, 0)
            FROM daily_tractor
            WHERE sl_no = ANY(%s)
            ORDER BY s_date ASC, sl_no ASC
        """, (sl_nos,))
        rows = cur.fetchall()
        cur.close(); conn.close()

        if not rows:
            flash("No records found for the selection.", "warning")
            return redirect(url_for('tractor_daily_form'))

        def _d(v): return v.strftime('%d-%m-%Y') if v else ''
        def _t(v): return fmt_time_12h(v)
        def _n(v):
            try: return f"{float(v or 0):,.2f}"
            except: return "0.00"
        def _esc(v):
            s = str(v) if v is not None else ''
            return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        cards_html = ""
        for r in rows:
            remaining = float(r[13] or 0)
            original = float(r[10] or 0)
            shown_balance = 0.0 if r[12] else (remaining if remaining > 0 else original)

            cards_html += f"""
            <div class="card">
                <div class="row"><span class="lbl">नाम</span><span class="sep">:</span><span class="val">{_esc(r[2])}</span></div>
                <div class="row"><span class="lbl">तारीख</span><span class="sep">:</span><span class="val">{_d(r[1])}</span></div>
                <div class="row"><span class="lbl">चालू</span><span class="sep">:</span><span class="val">{_t(r[4])}</span></div>
                <div class="row"><span class="lbl">बंद</span><span class="sep">:</span><span class="val">{_t(r[5])}</span></div>
                <div class="row"><span class="lbl">रेट</span><span class="sep">:</span><span class="val">Rs. {_n(r[7])}</span></div>
                <div class="row"><span class="lbl">कुल</span><span class="sep">:</span><span class="val">Rs. {_n(r[8])}</span></div>
                <div class="row"><span class="lbl">एडवांस</span><span class="sep">:</span><span class="val">Rs. {_n(r[9])}</span></div>
                <div class="row"><span class="lbl">कारण</span><span class="sep">:</span><span class="val">{_esc(r[11])}</span></div>
                <div class="row grand"><span class="lbl">वाकी</span><span class="sep">:</span><span class="val">Rs. {shown_balance:,.2f}</span></div>
            </div>
            """

        print_date = datetime.now().strftime('%d/%m/%Y %I:%M %p')

        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
    font-family: "Noto Sans Devanagari", "Nirmala UI", "Mangal", "Arial", sans-serif;
    font-size: 10pt;
    color: #000;
    width: 76mm;
    margin: 0;
    padding: 0;
}}

.page-header {{
    text-align: center;
    padding-bottom: 2mm;
    margin-bottom: 2mm;
    border-bottom: 1px dashed #000;
}}
.page-header .title {{
    font-size: 12pt;
    font-weight: 700;
    color: #000;
    letter-spacing: 0.3px;
}}
.page-header .meta {{
    font-size: 8pt;
    color: #333;
    margin-top: 0.5mm;
}}

.card {{
    padding: 1mm 0;
    margin-bottom: 2mm;
    page-break-inside: avoid;
}}
.row {{
    display: flex;
    align-items: flex-start;
    font-size: 10pt;
    line-height: 1.2;
    padding: 0.3mm 0;
}}
.row .lbl {{
    width: 32%;
    font-weight: 700;
    color: #000;
}}
.row .sep {{
    width: 5%;
    text-align: center;
    color: #000;
}}
.row .val {{
    width: 63%;
    color: #000;
    word-break: break-word;
}}
.row.grand {{
    border-top: 1px dashed #000;
    margin-top: 1mm;
    padding-top: 1mm;
    font-weight: 700;
    color: #000;
}}
.card + .card {{
    border-top: 1px dashed #aaa;
    padding-top: 2mm;
}}
</style></head><body>

<div class="page-header">
    <div class="title">Tractor Report</div>
    <div class="meta">{print_date}</div>
</div>

{cards_html}

</body></html>"""

        est_height_mm = 20 + (len(rows) * 48) + 10
        if est_height_mm < 60:
            est_height_mm = 60

        with sync_playwright() as p:
            browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page()
            page.set_viewport_size({'width': 302, 'height': 1200})
            page.set_content(html, wait_until='domcontentloaded')
            page.evaluate("() => document.fonts && document.fonts.ready")

            pdf_bytes = page.pdf(
                width='80mm',
                height=f'{est_height_mm}mm',
                print_background=True,
                margin={'top': '3mm', 'bottom': '3mm', 'left': '2mm', 'right': '2mm'},
            )
            browser.close()

        return send_file(
            BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=f"tractor_report_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
            mimetype='application/pdf'
        )
    except Exception as e:
        traceback.print_exc()
        flash(f"Error generating PDF: {str(e)}", "error")
        return redirect(url_for('tractor_daily_form'))


@app.route("/daily_tractor_report")
def daily_tractor_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))

    try:
        cur = conn.cursor()
        selected_farmer = request.args.get('farmer_name', '')
        show_full = request.args.get('show_full_statement', 'false') == 'true'

        cur.execute("SELECT DISTINCT iname FROM daily_tractor WHERE iname IS NOT NULL ORDER BY iname")
        farmer_names = [row[0] for row in cur.fetchall()]

        query = """SELECT sl_no, s_date, iname, phone, start_time, stop_time,
                          total_time, rate, amount, advance_amount, balance_amount,
                          reason, paid, COALESCE(remaining_balance, 0)
                   FROM daily_tractor WHERE 1=1"""
        params = []
        if selected_farmer:
            query += " AND iname = %s"
            params.append(selected_farmer)
        if not show_full:
            query += " AND COALESCE(paid, FALSE) = FALSE"
        query += " ORDER BY s_date DESC, sl_no DESC"
        cur.execute(query, params)
        rows = cur.fetchall()

        processed_rows = []
        total_amount = 0.0
        advance_amount = 0.0
        balance_amount = 0.0
        paid_records = 0
        unpaid_records = 0

        for row in rows:
            duration = ""
            if row[6] is not None and hasattr(row[6], 'total_seconds'):
                ts = row[6].total_seconds()
                duration = f"{int(ts // 3600)}h {int((ts % 3600) // 60)}m"
            elif row[6] is not None:
                duration = str(row[6])

            is_paid = bool(row[12])
            original_balance = float(row[10] or 0)
            remaining = float(row[13] or 0)

            if is_paid:
                effective_outstanding = 0.0
            elif remaining > 0:
                effective_outstanding = remaining
            else:
                effective_outstanding = original_balance

            processed_rows.append({
                'sl_no': row[0], 's_date': row[1], 'iname': row[2],
                'phone': row[3] or '',
                'start_time': row[4], 'stop_time': row[5], 'duration': duration,
                'rate': float(row[7] or 0),
                'amount': float(row[8] or 0),
                'advance_amount': float(row[9] or 0),
                'balance_amount': original_balance,
                'remaining_balance': effective_outstanding,
                'reason': row[11] or '',
                'paid': is_paid
            })

            if not is_paid:
                total_amount += float(row[8] or 0)
                advance_amount += float(row[9] or 0)
                balance_amount += effective_outstanding
                unpaid_records += 1
            else:
                paid_records += 1

        payment_history = []
        total_paid = 0.0
        if selected_farmer:
            cur.execute("""SELECT submitted_at, amount, payment_method, payment_notes,
                                  confirmation_no, status
                           FROM payment_verification WHERE farmer_name = %s
                           ORDER BY submitted_at DESC""", (selected_farmer,))
            for p in cur.fetchall():
                payment_history.append({
                    'date': p[0].strftime('%d-%m-%Y %H:%M') if p[0] else '',
                    'amount': float(p[1] or 0),
                    'method': (p[2] or '').upper(),
                    'notes': p[3] or '',
                    'confirmation_no': p[4] or '',
                    'status': p[5] or ''
                })
                total_paid += float(p[1] or 0)

        cur.close(); conn.close()

        return render_template("daily_tractor_report.html",
            rows=processed_rows,
            farmer_names=farmer_names,
            selected_farmer=selected_farmer,
            show_full=show_full,
            total_amount=total_amount,
            advance_amount=advance_amount,
            balance_amount=balance_amount,
            paid_records=paid_records,
            unpaid_records=unpaid_records,
            payment_history=payment_history,
            total_paid=total_paid,
            upi_id=UPI_ID,
            upi_payee_name=UPI_PAYEE_NAME)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for('home'))

# ================================================
# WHATSAPP TRACTOR REPORT
# ================================================
@app.route("/send_whatsapp_tractor")
def send_whatsapp_tractor():
    farmer = request.args.get('farmer_name', '')
    if not farmer:
        flash("Please select a farmer first.", "error")
        return redirect(url_for('daily_tractor_report'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('daily_tractor_report'))

    cur = conn.cursor()
    try:
        # 1. Fetch the phone number from the database (Casting to text to avoid numeric errors)
        cur.execute("""
            SELECT phone::text FROM daily_tractor 
            WHERE iname = %s AND phone IS NOT NULL AND phone::text != '' 
            ORDER BY s_date DESC LIMIT 1
        """, (farmer,))
        phone_row = cur.fetchone()
        
        # 2. Validate phone number
        if not phone_row or not phone_row[0]:
            flash(f"WhatsApp number not found for {farmer}. Please ensure a phone number is entered in their tractor records.", "error")
            return redirect(url_for('daily_tractor_report', farmer_name=farmer))
        
        phone = str(phone_row[0]).strip()

        # 3. Clean the phone number (ensure it has 91 for India)
        # Removes spaces, dashes, plus signs, and decimal points (in case numeric type added ".0")
        phone = phone.replace("+", "").replace(" ", "").replace("-", "").replace(".0", "")
        
        # If the number is exactly 10 digits, add 91 to the front
        if len(phone) == 10:
            phone = "91" + phone

        # 4. Fetch all unpaid records for this farmer to build the message
        cur.execute("""
            SELECT s_date, reason, amount, advance_amount, 
                   COALESCE(NULLIF(remaining_balance, 0), balance_amount) AS outstanding
            FROM daily_tractor
            WHERE iname = %s AND COALESCE(paid, FALSE) = FALSE
            ORDER BY s_date ASC
        """, (farmer,))
        unpaid_rows = cur.fetchall()
        
        if not unpaid_rows:
            flash(f"No unpaid records found for {farmer}.", "warning")
            return redirect(url_for('daily_tractor_report', farmer_name=farmer))

        total_due = sum(float(r[4] or 0) for r in unpaid_rows)

        # 5. Build the message
        message = f"*Daily Tractor Statement*\n\n"
        message += f"Namaste {farmer},\n"
        message += f"Here is your pending balance summary:\n\n"
        
        for r in unpaid_rows:
            date_str = r[0].strftime('%d-%m-%Y') if r[0] else ''
            message += f"• {date_str} | {r[1]} | Due: ₹{float(r[4]):.2f}\n"
            
        message += f"\n💵 *Total Pending Balance:* ₹{total_due:,.2f}\n\n"
        message += "Please clear the dues at your earliest convenience.\n\n"
        message += f"*Pay via UPI:* {UPI_ID}\n"
        message += f"Payee: {UPI_PAYEE_NAME}"

        # 6. Encode and redirect
        encoded_message = urllib.parse.quote(message)
        whatsapp_url = f"https://wa.me/{phone}?text={encoded_message}"
        
        return redirect(whatsapp_url)

    except Exception as e:
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for('daily_tractor_report', farmer_name=farmer))
    finally:
        cur.close()
        conn.close()

# ================================================
# RECORD PAYMENT
# ================================================
@app.route("/record_payment", methods=["POST"])
def record_payment():
    farmer = (request.form.get("farmer") or "").strip()
    method = (request.form.get("method") or "CASH").upper()
    notes  = (request.form.get("notes") or "").strip()
    redirect_to_full = request.form.get("show_full", "false") == "true"

    try:
        amount = float(request.form.get("amount") or 0)
    except (ValueError, TypeError):
        amount = 0

    back = redirect(url_for("daily_tractor_report",
                            farmer_name=farmer,
                            show_full_statement=str(redirect_to_full).lower()))

    if not farmer:
        flash("Farmer name is required", "error")
        return back
    if amount <= 0:
        flash("Amount must be greater than zero", "error")
        return back

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return back

    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM daily_tractor WHERE iname = %s", (farmer,))
        if cur.fetchone()[0] == 0:
            conn.rollback()
            flash(f"❌ Farmer '{farmer}' not found in daily_tractor.", "error")
            return back

        cur.execute("""
            SELECT sl_no,
                   COALESCE(NULLIF(remaining_balance, 0), balance_amount) AS outstanding
            FROM daily_tractor
            WHERE iname = %s
              AND COALESCE(paid, FALSE) = FALSE
              AND COALESCE(NULLIF(remaining_balance, 0), balance_amount) > 0
            ORDER BY s_date ASC, sl_no ASC
        """, (farmer,))
        unpaid_rows = cur.fetchall()

        if not unpaid_rows:
            conn.rollback()
            flash(f"No unpaid records found for {farmer}.", "warning")
            return back

        total_due = sum(float(r[1] or 0) for r in unpaid_rows)

        if amount > total_due + 0.01:
            conn.rollback()
            flash(f"Amount Rs.{amount:,.2f} exceeds total due Rs.{total_due:,.2f}.", "error")
            return back

        confirmation_no = "PAY-" + datetime.now().strftime("%Y%m%d%H%M%S%f") + "-" + \
                          "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
        merchant_txn_id = "TXN-" + uuid.uuid4().hex[:12].upper()
        sl_no_list = ",".join(str(r[0]) for r in unpaid_rows)

        cur.execute("""
            INSERT INTO payment_verification
                (confirmation_no, merchant_txn_id, farmer_name, amount,
                 payment_method, payment_notes, status,
                 submitted_at, verified_at, verified_by,
                 sl_no_list, auto_generated, webhook_received,
                 retry_count, upi_intent_used)
            VALUES (%s, %s, %s, %s,
                    %s, %s, 'VERIFIED',
                    NOW(), NOW(), 'SYSTEM',
                    %s, TRUE, FALSE,
                    0, %s)
            RETURNING id
        """, (confirmation_no, merchant_txn_id, farmer, amount,
              method.lower(), notes,
              sl_no_list, method == 'UPI'))
        verification_id = cur.fetchone()[0]

        remaining_to_pay = float(amount)
        fully_paid_count = 0
        partial_count = 0

        for (sl_no, outstanding) in unpaid_rows:
            outstanding = float(outstanding or 0)
            if outstanding <= 0 or remaining_to_pay <= 0:
                break

            applied = min(outstanding, remaining_to_pay)
            remaining_to_pay -= applied
            leftover = round(outstanding - applied, 2)

            cur.execute("""
                INSERT INTO payment_transactions
                    (sl_no, payment_date, amount, method, transaction_id, notes)
                VALUES (%s, NOW(), %s, %s, %s, %s)
            """, (sl_no, applied, method.lower(),
                  merchant_txn_id, notes or f"Payment for Slip #{sl_no}"))

            if leftover <= 0.001:
                cur.execute("""
                    UPDATE daily_tractor
                    SET paid = TRUE, remaining_balance = 0,
                        verification_id = %s, payment_verified_at = NOW()
                    WHERE sl_no = %s
                """, (verification_id, sl_no))
                fully_paid_count += 1
            else:
                cur.execute("""
                    UPDATE daily_tractor
                    SET paid = FALSE, remaining_balance = %s,
                        verification_id = %s, payment_verified_at = NOW()
                    WHERE sl_no = %s
                """, (leftover, verification_id, sl_no))
                partial_count += 1

        conn.commit()

        summary_parts = []
        if fully_paid_count:
            summary_parts.append(f"{fully_paid_count} record(s) fully paid")
        if partial_count:
            summary_parts.append(f"{partial_count} partially paid")

        flash(
            f"✅ Payment of Rs.{amount:,.2f} recorded for {farmer} "
            f"({', '.join(summary_parts) if summary_parts else 'no records touched'}). "
            f"Confirmation: {confirmation_no}",
            "success"
        )
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f"Error recording payment: {str(e)}", "error")
    finally:
        cur.close(); conn.close()

    return back

# ================================================
# DAILY TRACTOR PDF
# ================================================
@app.route("/download_daily_tractor_pdf")
def download_daily_tractor_pdf():
    try:
        farmer_name = request.args.get('farmer_name', '')
        show_full = request.args.get('show_full', 'false') == 'true'
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('daily_tractor_report'))
        cur = conn.cursor()

        query = """SELECT sl_no, s_date, iname, phone, start_time, stop_time,
                          total_time, rate, amount, advance_amount, balance_amount,
                          reason, paid, COALESCE(remaining_balance, 0)
                   FROM daily_tractor WHERE 1=1"""
        params = []
        if farmer_name:
            query += " AND iname = %s"
            params.append(farmer_name)
        if not show_full:
            query += " AND COALESCE(paid, FALSE) = FALSE"
        query += " ORDER BY s_date DESC, sl_no DESC"
        cur.execute(query, params)
        tractor_rows = cur.fetchall()

        if farmer_name:
            cur.execute("""SELECT submitted_at, amount, payment_method, payment_notes,
                                  confirmation_no, status
                           FROM payment_verification WHERE farmer_name = %s
                           ORDER BY submitted_at DESC""", (farmer_name,))
        else:
            cur.execute("""SELECT submitted_at, amount, payment_method, payment_notes,
                                  confirmation_no, status
                           FROM payment_verification
                           ORDER BY submitted_at DESC LIMIT 50""")
        payment_rows = cur.fetchall()
        cur.close(); conn.close()

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4),
                               topMargin=8*mm, bottomMargin=8*mm,
                               leftMargin=8*mm, rightMargin=8*mm)
        styles = getSampleStyleSheet()
        elements = []

        section_style = ParagraphStyle('Sec', parent=styles['Normal'], fontName=HINDI_FONT,
                                       fontSize=15, spaceAfter=8, spaceBefore=12)
        summary_style = ParagraphStyle('Sum', parent=styles['Normal'], fontName=HINDI_FONT,
                                       fontSize=12, leading=18)

        total_amount = 0.0
        total_advance = 0.0
        total_balance = 0.0
        for r in tractor_rows:
            if not r[12]:
                total_amount += float(r[8] or 0)
                total_advance += float(r[9] or 0)
                remaining = float(r[13] or 0)
                original = float(r[10] or 0)
                total_balance += remaining if remaining > 0 else original

        total_paid = sum(float(p[1] or 0) for p in payment_rows)
        payable_amount = round(total_balance, 2)
        amt_str = f"{payable_amount:.2f}"

        qr_img = None
        if QRCODE_AVAILABLE and payable_amount > 0:
            try:
                qr_img, _, _ = build_upi_qr_image(payable_amount, size_cm=2.6)
            except Exception as qerr:
                print(f"⚠️ QR generation failed: {qerr}")

        HeaderFlowable = build_pdf_header()
        elements.append(HeaderFlowable(doc.width))
        elements.append(Spacer(1, 0.10*inch))

        divider = Table([[""]], colWidths=[doc.width], rowHeights=[1])
        divider.setStyle(TableStyle([
            ('LINEBELOW', (0,0), (-1,-1), 1.2, colors.HexColor('#3F6B33')),
            ('TOPPADDING', (0,0), (-1,-1), 0),
            ('BOTTOMPADDING', (0,0), (-1,-1), 0),
        ]))
        elements.append(divider)
        elements.append(Spacer(1, 0.10*inch))

        meta = (f"Report Date: {datetime.now().strftime('%d %B %Y at %I:%M %p')}"
                f" &nbsp;|&nbsp; <b>Farmer:</b> {farmer_name or 'All Farmers'}")
        elements.append(Paragraph(meta, ParagraphStyle(
            'Meta', parent=styles['Normal'], fontSize=11, alignment=1,
            spaceAfter=10, fontName=HINDI_FONT,
            textColor=colors.HexColor('#333333'), leading=14)))

        if qr_img is not None:
            head_style = ParagraphStyle('H', parent=styles['Normal'], fontName=HINDI_FONT,
                                        fontSize=11, alignment=2, textColor=colors.HexColor('#1a1a1a'),
                                        leading=13)
            upi_style = ParagraphStyle('U', parent=styles['Normal'], fontName=MONO_FONT,
                                       fontSize=10, alignment=2, textColor=colors.HexColor('#d32f2f'),
                                       leading=13)
            payee_style = ParagraphStyle('P', parent=styles['Normal'], fontName=HINDI_FONT,
                                         fontSize=10, alignment=2, textColor=colors.HexColor('#1a1a1a'),
                                         leading=13)
            amt_style = ParagraphStyle('A', parent=styles['Normal'], fontName=RUPEE_FONT,
                                       fontSize=12, alignment=2, textColor=colors.HexColor('#2E7D32'),
                                       leading=14)

            right_rows = [
                [Paragraph("Pay via UPI", head_style)],
                [Paragraph(f"UPI ID: <b>{UPI_ID}</b>", upi_style)],
                [Paragraph(f"Payee: {UPI_PAYEE_NAME}", payee_style)],
                [Paragraph(f"Amount: Rs.{amt_str}", amt_style)],
            ]
            right_tbl = Table(right_rows, colWidths=[23.0*cm], rowHeights=[0.55*cm]*4)
            right_tbl.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN', (0,0), (-1,-1), 'RIGHT'),
                ('LEFTPADDING', (0,0), (-1,-1), 0),
                ('RIGHTPADDING', (0,0), (-1,-1), 0),
                ('TOPPADDING', (0,0), (-1,-1), 0),
                ('BOTTOMPADDING', (0,0), (-1,-1), 0),
            ]))

            qr_cell = Table([[qr_img]], colWidths=[3.2*cm], rowHeights=[3.2*cm])
            qr_cell.setStyle(TableStyle([
                ('ALIGN', (0,0), (-1,-1), 'LEFT'),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('LEFTPADDING', (0,0), (-1,-1), 0),
                ('RIGHTPADDING', (0,0), (-1,-1), 0),
                ('TOPPADDING', (0,0), (-1,-1), 0),
                ('BOTTOMPADDING', (0,0), (-1,-1), 0),
            ]))
            card_tbl = Table([[qr_cell, right_tbl]], colWidths=[3.6*cm, 23.4*cm])
            card_tbl.setStyle(TableStyle([
                ('BOX', (0,0), (-1,-1), 0.8, colors.HexColor('#2E7D32')),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN',  (0,0), (0,0), 'LEFT'),
                ('ALIGN',  (1,0), (1,0), 'RIGHT'),
                ('LEFTPADDING',  (0,0), (0,0), 6),
                ('RIGHTPADDING', (0,0), (0,0), 2),
                ('LEFTPADDING',  (1,0), (1,0), 0),
                ('RIGHTPADDING', (1,0), (1,0), 10),
                ('TOPPADDING',   (0,0), (-1,-1), 4),
                ('BOTTOMPADDING',(0,0), (-1,-1), 4),
            ]))
            elements.append(card_tbl)
            elements.append(Spacer(1, 0.18*inch))

        if tractor_rows:
            elements.append(Paragraph("TRACTOR RECORDS", section_style))
            data = [['#', 'Date', 'Start', 'Stop', 'Time', 'Rate', 'Amount',
                     'Advance', 'Balance', 'Reason', 'Phone', 'Status']]
            for i, row in enumerate(tractor_rows, 1):
                duration = "00:00"
                if row[6] and hasattr(row[6], 'total_seconds'):
                    ts = row[6].total_seconds()
                    duration = f"{int(ts // 3600):02d}:{int((ts % 3600) // 60):02d}"
                remaining = float(row[13] or 0)
                original = float(row[10] or 0)
                shown_balance = 0.0 if row[12] else (remaining if remaining > 0 else original)
                data.append([
                    str(i),
                    row[1].strftime('%d-%m-%Y') if row[1] else '',
                    fmt_time_12h(row[4]),
                    fmt_time_12h(row[5]),
                    duration,
                    f"Rs.{float(row[7] or 0):.2f}",
                    f"Rs.{float(row[8] or 0):.2f}",
                    f"Rs.{float(row[9] or 0):.2f}",
                    f"Rs.{shown_balance:.2f}",
                    str(row[11] or ''),
                    str(row[3] or '-'),
                    "PAID" if row[12] else "UNPAID"
                ])
            col_widths = [0.7*cm, 1.8*cm, 1.6*cm, 1.6*cm, 1.5*cm, 1.9*cm,
                          2.3*cm, 2.3*cm, 2.4*cm, 4.2*cm, 2.9*cm, 2.0*cm]
            tbl = Table(data, colWidths=col_widths, repeatRows=1)
            tbl.setStyle(TableStyle([
                ('FONTNAME', (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2c3e50')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('FONTSIZE', (0, 1), (-1, -1), 9),
                ('ALIGN', (0, 1), (-1, -1), 'CENTER'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#bdc3c7')),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8f9fa')]),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            elements.append(tbl)

            elements.append(Spacer(1, 0.22*inch))
            elements.append(Paragraph("Summary", section_style))
            elements.append(Paragraph(
                f"<b>Total Records:</b> {len(tractor_rows)}<br/>"
                f"<b>Total Amount:</b> Rs.{total_amount:,.2f}<br/>"
                f"<b>Total Advance:</b> Rs.{total_advance:,.2f}<br/>"
                f"<b>Total Balance:</b> Rs.{total_balance:,.2f}<br/>"
                f"<b>Total Paid:</b> Rs.{total_paid:,.2f}", summary_style))

        if payment_rows:
            elements.append(Spacer(1, 0.30*inch))
            elements.append(Paragraph("PAYMENT HISTORY", section_style))
            pay_data = [['#', 'Date & Time', 'Method', 'Amount (Rs)', 'Confirmation No', 'Status', 'Notes']]
            for i, p in enumerate(payment_rows, 1):
                pay_data.append([
                    str(i),
                    p[0].strftime('%d-%m-%Y %I:%M %p') if p[0] else '',
                    str(p[2] or '').upper(),
                    f"Rs.{float(p[1] or 0):,.2f}",
                    str(p[4] or ''),
                    str(p[5] or ''),
                    str(p[3] or '')
                ])
            pay_tbl = Table(pay_data, colWidths=[0.8*cm, 3.5*cm, 1.8*cm, 2.6*cm, 4.5*cm, 2.3*cm, 12.5*cm],
                            repeatRows=1)
            pay_tbl.setStyle(TableStyle([
                ('FONTNAME', (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2E7D32')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
                ('ALIGN', (3, 1), (3, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#bdc3c7')),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8f9fa')]),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            elements.append(pay_tbl)

        doc.build(elements)
        buffer.seek(0)
        safe = sanitize_filename(farmer_name) if farmer_name else "all"
        return send_file(buffer, as_attachment=True,
                        download_name=f"tractor_report_{safe}_{datetime.now().strftime('%Y%m%d')}.pdf",
                        mimetype='application/pdf')
    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for('daily_tractor_report'))

# ================================================
# CROP REPORT & PDF  (UPDATED: production entries grid)
# ================================================
def fetch_crop_report_data(farmer, crop, from_date='', to_date=''):
    """All crop-report data for one farmer + crop, optionally limited to a date range."""
    conn = get_db_connection()
    if not conn:
        return None
    try:
        cur = conn.cursor()

        def date_clause(col):
            sql, prm = "", []
            if from_date:
                sql += f" AND {col} >= %s"; prm.append(from_date)
            if to_date:
                sql += f" AND {col} <= %s"; prm.append(to_date)
            return sql, prm

        def fetch(table, cols, date_col, order_by):
            sql, prm = date_clause(date_col)
            cur.execute(f"SELECT {cols} FROM {table} "
                        f"WHERE name_batayidar=%s AND crop=%s{sql} ORDER BY {order_by}",
                        [farmer, crop] + prm)
            return cur.fetchall()

        def total(rows, idx=4):
            return sum(float(r[idx] or 0) for r in rows)

        d = {}
        d['tractor_transactions'] = fetch('tractor', 'sdate, start_time, stop_time, rate, amount, reason', 'sdate', 'sdate')
        d['t_total'] = total(d['tractor_transactions'])
        d['threshar_transactions'] = fetch('threshar', 'sdate, start_time, stop_time, rate, amount, reason', 'sdate', 'sdate')
        d['th_total'] = total(d['threshar_transactions'])
        d['fertilizer_transactions'] = fetch('fertilizer_uses', 'i_date, product_name, qty, price, amount', 'i_date', 'i_date')
        d['f_total'] = total(d['fertilizer_transactions'])
        d['medicine_transactions'] = fetch('medicine_uses', 'p_date, medicine_name, qty, price, amount', 'p_date', 'p_date')
        d['m_total'] = total(d['medicine_transactions'])
        d['weedicide_transactions'] = fetch('weedicide_uses', 'p_date, medicine_name, qty, price, amount', 'p_date', 'p_date')
        d['w_total'] = total(d['weedicide_transactions'])

        s_total = s_total_return = k_total = 0.0
        for row in fetch('seed', 'crop, qty', 'date', 'date'):
            if row[1]:
                s_total += float(row[1])
                s_total_return += calculate_seed_return(row[0], row[1])
                k_total += calculate_koota(row[0], row[1])
        d['s_total'], d['s_total_return'], d['k_total'] = s_total, s_total_return, k_total

        cp_total = 0.0
        raw_texts = []
        for row in fetch('crop_production', 'qty_kg, raw_entries', 'date', 'date'):
            if row[0]:
                cp_total += float(row[0])
            raw_texts.append(row[1])
        d['cp_total'] = cp_total
        d['production_values'] = parse_production_entries(raw_texts)
        cur.close()
        return d
    finally:
        conn.close()

@app.route("/crop_report", methods=["GET", "POST"])
def crop_report():
    from_date = request.form.get("from_date", "").strip()
    to_date = request.form.get("to_date", "").strip()
    selected_fy = request.form.get("fy", "").strip()
    from_date, to_date = resolve_fy_dates('agri', from_date, to_date, selected_fy)
    try:
        farmers = get_farmers_from_database()
        crops = get_crops_from_database()
        selected_farmer = request.form.get("farmer", "")
        selected_crop = request.form.get("crop", "")
        both_selected = bool(selected_farmer and selected_crop)

        data = {
            'tractor_transactions': [], 'threshar_transactions': [], 'fertilizer_transactions': [],
            'medicine_transactions': [], 'weedicide_transactions': [],
            't_total': 0.0, 'th_total': 0.0, 'f_total': 0.0, 'm_total': 0.0, 'w_total': 0.0,
            's_total': 0.0, 's_total_return': 0.0, 'k_total': 0.0, 'cp_total': 0.0,
            'production_values': [],
        }
        if both_selected:
            try:
                fetched = fetch_crop_report_data(selected_farmer, selected_crop, from_date, to_date)
                if fetched:
                    data.update(fetched)
            except Exception as e:
                logger.error(f"Data fetch error: {e}")
                traceback.print_exc()
                flash(f"Error loading data: {str(e)}", "error")

        production_values = data.pop('production_values')
        production_entries = [(i, v) for i, v in enumerate(production_values, 1)]
        net_production = data['cp_total'] - data['s_total_return'] - data['k_total']
        return render_template("crop_report.html",
            farmers=farmers, crops=crops,
            selected_farmer=selected_farmer, selected_crop=selected_crop,
            from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            s_amount=data['s_total'],
            net_production=net_production,
            production_entries=production_entries,
            production_total_qty=sum(production_values),
            both_selected=both_selected, len=len, **data)
    except Exception as e:
        logger.error(f"Report error: {e}")
        flash(f"Error: {str(e)}", "error")
        return render_template("crop_report.html", farmers=[], crops=[],
                               both_selected=False, from_date=from_date, to_date=to_date,
                               selected_fy=selected_fy,
                               production_entries=[], production_total_qty=0)

@app.route("/download-crop-pdf")
def download_crop_pdf():
    try:
        if not PLAYWRIGHT_AVAILABLE:
            flash("Playwright not available.", "error")
            return redirect(url_for('crop_report'))

        farmer = request.args.get('farmer', '')
        crop = request.args.get('crop', '')

        if not farmer or not crop:
            flash("Please select both a farmer and a crop.", "error")
            return redirect(url_for('crop_report'))
        from_date = request.args.get('from_date', '').strip()
        to_date = request.args.get('to_date', '').strip()

        data = fetch_crop_report_data(farmer, crop, from_date, to_date)
        if data is None:
            flash("Database connection failed", "error")
            return redirect(url_for('crop_report'))

        tractor_transactions = data['tractor_transactions']
        threshar_transactions = data['threshar_transactions']
        fertilizer_transactions = data['fertilizer_transactions']
        medicine_transactions = data['medicine_transactions']
        weedicide_transactions = data['weedicide_transactions']
        t_total, th_total, f_total = data['t_total'], data['th_total'], data['f_total']
        m_total, w_total = data['m_total'], data['w_total']
        s_total, s_total_return, k_total = data['s_total'], data['s_total_return'], data['k_total']
        cp_total = data['cp_total']
        production_values = data['production_values']

        total_production = cp_total + s_total_return + k_total
        total_expenses = t_total + th_total + f_total + m_total + w_total
        
        farmer_share_kg = total_production / 3.0
        company_share_kg = (total_production * 2.0) / 3.0
        
        expense1 = t_total + w_total
        expense2 = (f_total / 3.0) + (th_total / 3.0) + (m_total / 3.0)
        
        total_due = expense1 + expense2

        kisan_total_mila = farmer_share_kg + k_total

        def _d(v): return v.strftime('%d/%m/%y') if v else ''
        def _t(v): return fmt_time_12h(v)
        def _calc_duration(start, stop):
            try:
                if not start or not stop:
                    return "0h 0m"
                s = datetime.combine(datetime.today(), start)
                e = datetime.combine(datetime.today(), stop)
                if e < s:
                    e = e.replace(day=e.day + 1)
                diff = e - s
                total_minutes = int(diff.total_seconds() // 60)
                hours = total_minutes // 60
                minutes = total_minutes % 60
                return f"{hours}.{minutes:02d}h"
            except Exception:
                return "0h 0m"

        def _n(v):
            try: return f"{float(v or 0):,.2f}"
            except: return "0.00"
        def _esc(v):
            s = str(v) if v is not None else ''
            return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        tractor_rows_html = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_t(r[1])}</td><td>{_t(r[2])}</td>
            <td>{_calc_duration(r[1], r[2])}</td>
            <td class="num">Rs.{_n(r[3])}</td>
            <td class="num">Rs.{_n(r[4])}</td>
            <td>{_esc(r[5])}</td>
        </tr>""" for r in tractor_transactions)

        threshar_rows_html = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_t(r[1])}</td><td>{_t(r[2])}</td>
            <td>{_calc_duration(r[1], r[2])}</td>
            <td class="num">Rs.{_n(r[3])}</td>
            <td class="num">Rs.{_n(r[4])}</td>
            <td>{_esc(r[5])}</td>
        </tr>""" for r in threshar_transactions)

        m_rows_html = "".join(f"""<tr>
            <td>{_d(r[0])}</td><td>{_esc(r[1])}</td>
            <td class="num">{_n(r[2])}</td><td class="num">Rs. {_n(r[3])}</td>
            <td class="num">Rs. {_n(r[4])}</td>
        </tr>""" for r in medicine_transactions)

        # Production entries: multi-column grid (slip no / qty pairs)
        production_grid_html = build_production_grid_html(production_values)
        production_total_qty = sum(production_values)

        crop_calc_rows = f"""
        <tr><td>बीज</td><td class="num">{_n(s_total)}</td><td>ट्रैक्टर</td><td class="num">Rs. {_n(t_total)}</td></tr>
        <tr><td>उत्पादन</td><td class="num">{_n(cp_total)}</td><td>खाद</td><td class="num">Rs. {_n(f_total)}</td></tr>
        <tr><td>बीज वापस</td><td class="num">{_n(s_total_return)}</td><td>दवाई</td><td class="num">Rs. {_n(m_total)}</td></tr>
        <tr><td>कूटा</td><td class="num">{_n(k_total)}</td><td>कचरा मार</td><td class="num">Rs. {_n(w_total)}</td></tr>
        <tr><td><b>कुल उत्पादन</b></td><td class="num"><b>{_n(total_production)}</b></td><td>थ्रेशर</td><td class="num">Rs. {_n(th_total)}</td></tr>
        <tr class="total"><td colspan="3">कुल खर्च</td><td class="num">Rs. {_n(total_expenses)}</td></tr>
        """

        final_calc_rows = f"""
        <tr><td>किसान भाग (1/3)</td><td class="num">{_n(farmer_share_kg)} kg</td></tr>
        <tr><td>कंपनी भाग (2/3)</td><td class="num">{_n(company_share_kg)} kg</td></tr>
        <tr><td>खर्च 1 (ट्रैक्टर+कचरा मार)</td><td class="num">Rs. {_n(expense1)}</td></tr>
        <tr><td>खर्च 2 (खाद/3+थ्रेशर/3+दवाई/3)</td><td class="num">Rs. {_n(expense2)}</td></tr>
        <tr class="total"><td>किसान से कुल लेना बाकी</td><td class="num">Rs. {_n(total_due)}</td></tr>
        <tr class="total"><td>किसान को कुल मिला (kisan part+koota)</td><td class="num">{_n(kisan_total_mila)} kg</td></tr>
        """

        print_date = datetime.now().strftime('%d/%m/%Y %H:%M')
        period_str = ""
        if from_date and to_date:
            period_str = f" | <b>Period:</b> {from_date} to {to_date}"
        elif from_date:
            period_str = f" | <b>From:</b> {from_date}"
        elif to_date:
            period_str = f" | <b>Up to:</b> {to_date}"

        html = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"><style>
        @page {{ size: A4 landscape; margin: 10mm; }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ font-family: "Noto Sans Devanagari", "Nirmala UI", "Mangal", sans-serif;
                font-size: 9pt; color: #1f2d24; }}
        
        .header {{ display: flex; align-items: center; gap: 8px; border-bottom: 2px solid #4a7c4e; padding-bottom: 8px; margin-bottom: 8px; }}
        .icon {{ width: 36px; height: 36px; background: #4a7c4e; border-radius: 4px; display: flex; align-items: center; justify-content: center; }}
        .icon svg {{ width: 22px; height: 22px; fill: white; }}
        .title-box h1 {{ font-size: 18pt; font-weight: 700; color: #1f2d24; margin: 0; }}
        .title-box p {{ font-size: 9pt; color: #666; margin: 0; }}
        
        .meta-info {{ display: flex; justify-content: space-between; font-size: 9pt; margin-bottom: 10px; }}
        
        .cols {{ display: flex; gap: 10px; }}
        .left-col {{ flex: 1; }}
        .right-col {{ flex: 1; }}
        
        h3 {{ font-size: 11pt; padding: 4px 0; border-bottom: 1px solid #4a7c4e; margin-top: 10px; margin-bottom: 4px; color: #4a7c4e; text-transform: uppercase; }}
        
        table {{ width: 100%; border-collapse: collapse; font-size: 9pt; margin-bottom: 10px; }}
        thead th {{ background: #e6ebe0; padding: 5px 4px; text-align: left; font-weight: 700; border: 1px solid #b8c8b0; font-size: 9pt; }}
        tbody td {{ padding: 5px 4px; border: 1px solid #d9e2d3; font-size: 9pt; }}
        td.num, th.num {{ text-align: right; }}
        tr.total td {{ font-weight: 700; background: #f0f4ee; border-top: 1.5px solid #4a7c4e; }}
        
        .crop-calc-table {{ margin-bottom: 0; }}
        .crop-calc-table + h3 {{ margin-top: 2px; }}
        .final-calc-table {{ margin-bottom: 0; }}
        .final-calc-table + h3 {{ margin-top: 2px; }}
        .crop-calc-table td {{ border: none; border-bottom: 1px solid #e0e0e0; font-size: 9pt; padding: 5px 4px; }}
        .crop-calc-table tr.total td {{ border-top: 1.5px solid #4a7c4e; border-bottom: none; }}
        
        .final-calc-table td {{ border: none; border-bottom: 1px solid #e0e0e0; font-size: 9pt; padding: 5px 4px; }}
        .final-calc-table tr.total td {{ border-top: 1.5px solid #4a7c4e; border-bottom: none; font-size: 10pt; }}
        
        .prod-grid {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
        .prod-grid th, .prod-grid td {{ padding: 3px 1px; white-space: nowrap; overflow: hidden; text-align: center; }}
        .prod-grid th {{ background: #e6ebe0; border: 1px solid #b8c8b0; font-size: 8.5pt; }}
        .prod-grid td {{ border: 1px solid #d9e2d3; font-size: 8.5pt; }}
        .prod-grid th.slip, .prod-grid td.slip {{ border-left: 1.5px solid #4a7c4e; }}
        </style></head><body>
        
        <div class="header">
            <div class="icon">
                <svg viewBox="0 0 24 24"><path d="M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z"/></svg>
            </div>
            <div class="title-box">
                <h1>Crop Production Report</h1>
                <p>View crop production details, expenses, and financial calculations</p>
            </div>
        </div>
        
        <div class="meta-info">
            <span><b>Farmer:</b> {farmer} | <b>Crop:</b> {crop}{period_str}</span>
            <span><b>Date:</b> {print_date}</span>
        </div>
        
        <div class="cols">
            <div class="left-col">
                <h3>TRACTOR</h3>
                <table>
                    <thead><tr>
                        <th>Date</th><th>Start</th><th>Stop</th>
                        <th>Time</th><th class="num">Rate</th><th class="num">Amount</th><th>Purpose</th>
                    </tr></thead>
                    <tbody>
                        {tractor_rows_html or '<tr><td colspan="7" style="text-align:center;">No records</td></tr>'}
                        <tr class="total"><td colspan="6"><b>Total</b></td><td class="num"><b>Rs.{_n(t_total)}</b></td></tr>
                    </tbody>
                </table>
                
                <h3>THRESHER</h3>
                <table>
                    <thead><tr>
                        <th>Date</th><th>Start</th><th>Stop</th>
                        <th>Time</th><th class="num">Rate</th><th class="num">Amount</th><th>Purpose</th>
                    </tr></thead>
                    <tbody>
                        {threshar_rows_html or '<tr><td colspan="7" style="text-align:center;">No records</td></tr>'}
                        <tr class="total"><td colspan="6"><b>Total</b></td><td class="num"><b>Rs.{_n(th_total)}</b></td></tr>
                    </tbody>
                </table>

                <h3>MEDICINE TRANSACTIONS</h3>
                <table>
                    <thead><tr><th>Date</th><th>Medicine</th>
                        <th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th>
                    </tr></thead>
                    <tbody>
                        {m_rows_html or '<tr><td colspan="5" style="text-align:center;">No records</td></tr>'}
                        <tr class="total"><td colspan="4"><b>Total</b></td>
                            <td class="num"><b>Rs. {_n(m_total)}</b></td></tr>
                    </tbody>
                </table>

                <h3>FERTILIZER TRANSACTIONS</h3>
                <table>
                    <thead><tr><th>Date</th><th>Product</th>
                        <th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th>
                    </tr></thead>
                    <tbody>
                        {fertilizer_transactions and "".join(f"<tr><td>{_d(r[0])}</td><td>{_esc(r[1])}</td><td class='num'>{_n(r[2])}</td><td class='num'>Rs. {_n(r[3])}</td><td class='num'>Rs. {_n(r[4])}</td></tr>" for r in fertilizer_transactions) or '<tr><td colspan="5" style="text-align:center;">No records</td></tr>'}
                        <tr class="total"><td colspan="4"><b>Total</b></td>
                            <td class="num"><b>Rs. {_n(f_total)}</b></td></tr>
                    </tbody>
                </table>
            </div>
            
            <div class="right-col">
                <h3>CROP CALCULATION</h3>
                <table class="crop-calc-table">
                    <colgroup>
                        <col style="width: 28%;">
                        <col style="width: 22%;">
                        <col style="width: 22%;">
                        <col style="width: 28%;">
                    </colgroup>
                    <thead><tr><th>ITEM</th><th class="num">QTY (KG)</th><th>ITEM</th><th class="num">AMOUNT</th></tr></thead>
                    <tbody>
                        {crop_calc_rows}
                    </tbody>
                </table>
                
                <h3>FINAL CALCULATIONS</h3>
                <table class="final-calc-table">
                    <colgroup>
                        <col style="width: 55%;">
                        <col style="width: 45%;">
                    </colgroup>
                    <thead><tr><th>ITEM</th><th class="num">VALUE</th></tr></thead>
                    <tbody>
                        {final_calc_rows}
                    </tbody>
                </table>

                <h3>PRODUCTION ENTRIES (Slip No. - Quantity)</h3>
                {production_grid_html}
                <p style="margin-top:4px;font-size:9pt;"><b>Total Entries:</b> {len(production_values)} &nbsp;|&nbsp; <b>Total Quantity:</b> {_n(production_total_qty)} kg</p>
            </div>
        </div>
        
        </body></html>"""

        with sync_playwright() as p:
            browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page()
            page.set_content(html, wait_until='domcontentloaded')
            page.evaluate("() => document.fonts && document.fonts.ready")
            pdf_bytes = page.pdf(format='A4', landscape=True, print_background=True,
                                 margin={'top': '10mm', 'bottom': '10mm',
                                         'left': '10mm', 'right': '10mm'})
            browser.close()

        return send_file(BytesIO(pdf_bytes), as_attachment=True,
                        download_name=f"crop_report_{sanitize_filename(farmer)}_{sanitize_filename(crop)}_{datetime.now().strftime('%Y%m%d')}.pdf",
                        mimetype='application/pdf')

    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for('crop_report'))

# ================================================
# SUGARCANE TRANSPORT REPORT
# ================================================
@app.route("/sugarcane_transport_report")
def sugarcane_transport_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        from_date = request.args.get('from_date', '')
        to_date = request.args.get('to_date', '')
        selected_fy = request.args.get('fy', '').strip()
        from_date, to_date = resolve_fy_dates('sugarcane', from_date, to_date, selected_fy)
        farmer_name = request.args.get('farmer_name', '')
        cur.execute("SELECT DISTINCT i_name FROM sugarcane_transport ORDER BY i_name")
        farmer_names = [row[0] for row in cur.fetchall()]
        query = """SELECT sl_no, i_date, slip_no, i_name, wet, transport_charge, amount
                   FROM sugarcane_transport WHERE 1=1"""
        params = []
        if from_date:
            query += " AND i_date >= %s"; params.append(from_date)
        if to_date:
            query += " AND i_date <= %s"; params.append(to_date)
        if farmer_name:
            query += " AND i_name = %s"; params.append(farmer_name)
        query += " ORDER BY i_date DESC, sl_no DESC"
        cur.execute(query, params)
        rows = cur.fetchall()
        processed_rows = []
        total_wet = total_transport_charge = total_amount = 0
        for row in rows:
            processed_rows.append({
                'sl_no': row[0], 'i_date': row[1], 'slip_no': row[2], 'i_name': row[3],
                'wet': float(row[4] or 0),
                'transport_charge': float(row[5] or 0),
                'amount': float(row[6] or 0)
            })
            total_wet += float(row[4] or 0)
            total_transport_charge += float(row[5] or 0)
            total_amount += float(row[6] or 0)
        cur.close(); conn.close()
        return render_template("sugarcane_transport_report.html",
            rows=processed_rows, farmer_names=farmer_names,
            selected_farmer=farmer_name, from_date=from_date, to_date=to_date,
            selected_fy=selected_fy, total_wet=total_wet, total_transport_charge=total_transport_charge,
            total_amount=total_amount)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

# ================================================
# OTHER FORM ROUTES
# ================================================
@app.route("/tractor_form")
def tractor_form():
    reason_options = [
        ('बखरनी', 'बखरनी (Bakharani)'),
        ('प्लाऊ', 'प्लाऊ (Plough)'),
        ('ट्राली', 'ट्राली (Trolley)'),
        ('रोटरवेटर', 'रोटरवेटर (Rotavator)'),
        ('कैच व्हील', 'कैच व्हील (Cage Wheel )'),
        ('घारे', 'घारे (Ghare)')
    ]
    return render_template("tractor_form.html", names=get_batayidars(), crops=get_crops(), reason_options=reason_options)

@app.route("/insert/tractor", methods=["POST"])
def insert_tractor():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO tractor (sdate, name_batayidar, crop, start_time, stop_time, rate, reason) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (request.form['sdate'], request.form['name_batayidar'], request.form['crop'],
                     request.form['start_time'], request.form['stop_time'],
                     request.form['rate'], request.form['reason']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('tractor_form'))

@app.route("/threshar_form")
def threshar_form():
    return render_template("threshar_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/insert/threshar", methods=["POST"])
def insert_threshar():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('threshar_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO threshar (sdate, name_batayidar, crop, start_time, stop_time, rate, reason) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (request.form['sdate'], request.form['name_batayidar'], request.form['crop'],
                     request.form['start_time'], request.form['stop_time'],
                     request.form['rate'], request.form['reason']))
        conn.commit()
        flash('Thresher record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('threshar_form'))

@app.route("/seed_form")
def seed_form():
    return render_template("seed_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/insert/seed", methods=["POST"])
def insert_seed():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('seed_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO seed (name_batayidar, crop, qty, date) VALUES (%s,%s,%s,%s)",
                    (request.form['name_batayidar'], request.form['crop'],
                     request.form['qty'], request.form['date']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('seed_form'))

@app.route("/crop_form")
def crop_form():
    return render_template("crop_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/insert/crop_production", methods=["POST"])
def insert_crop_production():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('crop_form'))
    
    cur = conn.cursor()
    try:
        name_batayidar = request.form.get('name_batayidar', '').strip()
        crop = request.form.get('crop', '').strip()
        entry_date = request.form.get('entry_date', '').strip()
        raw_text = request.form.get('raw_entries', '').strip()

        print(f"DEBUG -> Name: '{name_batayidar}' | Crop: '{crop}' | Date: '{entry_date}' | Raw: '{raw_text}'")

        if not name_batayidar or not crop or not raw_text:
            flash('All fields are required (Check terminal for details)', 'error')
            return redirect(url_for('crop_form'))

        clean_text = raw_text.replace(',', ' ')
        numbers = clean_text.split()
        total_qty = 0.0
        
        for num in numbers:
            try:
                total_qty += float(num)
            except ValueError:
                pass

        if total_qty <= 0:
            flash('Please enter valid numbers.', 'error')
            return redirect(url_for('crop_form'))

        cur.execute("""
            INSERT INTO crop_production (name_batayidar, crop, qty_kg, date, raw_entries) 
            VALUES (%s, %s, %s, %s, %s)
        """, (name_batayidar, crop, total_qty, entry_date, raw_text))
        
        conn.commit()
        flash(f'✅ Record saved successfully! Total Quantity: {total_qty:,.2f} KG', 'success')
        
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        traceback.print_exc()
    finally:
        cur.close(); 
        conn.close()
        
    return redirect(url_for('crop_form'))

@app.route("/sold_crop_form")
def sold_crop_form():
    return render_template("sold_crop_form.html", crops=get_crops_from_database())

@app.route("/insert/sold_crop", methods=["POST"])
def insert_sold_crop():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sold_crop_form'))
    cur = conn.cursor()
    try:
        idate = request.form.get('idate', '')
        crop = request.form.get('crop', '')
        qty_quintal = request.form.get('qty_quintal', '')
        amount = request.form.get('amount', '')
        if not idate or not crop or not qty_quintal or not amount:
            flash('All fields are required', 'error')
            return redirect(url_for('sold_crop_form'))
        cur.execute("""INSERT INTO sold_crop (idate, crop, qty_quintal, amount)
                       VALUES (%s, %s, %s, %s)""",
                    (idate, crop, float(qty_quintal), float(amount)))
        conn.commit()
        flash('Sold crop record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sold_crop_form'))

@app.route("/labour_payment_form")
def labour_payment_form():
    return render_template("labour_payment_form.html", farmers=get_farmers_from_database())

@app.route("/insert/labour_payment", methods=["POST"])
def insert_labour_payment():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('labour_payment_form'))
    cur = conn.cursor()
    try:
        i_date = request.form.get('i_date', '')
        i_name = request.form.get('i_name', '')
        amount = request.form.get('amount', '')
        reasion = request.form.get('reasion', '').strip()
        if not i_date or not i_name or not amount or not reasion:
            flash('All fields are required', 'error')
            return redirect(url_for('labour_payment_form'))
        cur.execute("""INSERT INTO labour_payment (i_date, i_name, amount, reasion)
                       VALUES (%s, %s, %s, %s)""",
                    (i_date, i_name, float(amount), reasion))
        conn.commit()
        flash('Labour payment record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('labour_payment_form'))

@app.route("/expenses_form")
def expenses_form():
    return render_template("expenses_form.html")

@app.route("/insert/expenses", methods=["POST"])
def insert_expenses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('expenses_form'))
    cur = conn.cursor()
    try:
        idate = request.form.get('idate', '')
        amount = request.form.get('amount', '')
        reasion = request.form.get('reasion', '').strip()
        if not idate or not amount or not reasion:
            flash('All fields are required', 'error')
            return redirect(url_for('expenses_form'))
        cur.execute("""INSERT INTO expenses (idate, amount, reasion)
                       VALUES (%s, %s, %s)""",
                    (idate, float(amount), reasion))
        conn.commit()
        flash('Expense record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('expenses_form'))

# ================================================
# OTHER REPORTS
# ================================================
@app.route("/labour_payment_report")
def labour_payment_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        from_date = request.args.get('from_date', '')
        to_date = request.args.get('to_date', '')
        selected_fy = request.args.get('fy', '').strip()
        from_date, to_date = resolve_fy_dates('agri', from_date, to_date, selected_fy)
        labour_name = request.args.get('labour_name', '')
        reason = request.args.get('reason', '')
        cur.execute("SELECT DISTINCT i_name FROM labour_payment ORDER BY i_name")
        labour_names = [row[0] for row in cur.fetchall()]
        cur.execute("SELECT DISTINCT reasion FROM labour_payment ORDER BY reasion")
        reasons = [row[0] for row in cur.fetchall()]
        query = """SELECT sl_no, i_date, i_name, amount, reasion
                   FROM labour_payment WHERE 1=1"""
        params = []
        if from_date:
            query += " AND i_date >= %s"; params.append(from_date)
        if to_date:
            query += " AND i_date <= %s"; params.append(to_date)
        if labour_name:
            query += " AND i_name = %s"; params.append(labour_name)
        if reason:
            query += " AND reasion = %s"; params.append(reason)
        query += " ORDER BY i_date DESC, sl_no DESC"
        cur.execute(query, params)
        payments = cur.fetchall()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), AVG(amount) FROM labour_payment")
        stats = cur.fetchone()
        cur.execute("SELECT COUNT(DISTINCT i_name) FROM labour_payment")
        unique_labour = cur.fetchone()[0] or 0
        cur.close(); conn.close()
        return render_template("labour_payment_report.html",
            payments=payments, from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            total_payments=stats[0] or 0,
            total_amount=stats[1] or 0, avg_amount=stats[2] or 0,
            unique_labour=unique_labour, labour_names=labour_names, reasons=reasons)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/expenses_report")
def expenses_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()
        from_date = request.args.get('from_date', '')
        to_date = request.args.get('to_date', '')
        selected_fy = request.args.get('fy', '').strip()
        from_date, to_date = resolve_fy_dates('agri', from_date, to_date, selected_fy)
        reason = request.args.get('reason', '')
        cur.execute("SELECT DISTINCT reasion FROM expenses ORDER BY reasion")
        reasons = [row[0] for row in cur.fetchall()]
        query = """SELECT sl_no, idate, amount, reasion
                   FROM expenses WHERE 1=1"""
        params = []
        if from_date:
            query += " AND idate >= %s"; params.append(from_date)
        if to_date:
            query += " AND idate <= %s"; params.append(to_date)
        if reason:
            query += " AND reasion = %s"; params.append(reason)
        query += " ORDER BY idate DESC, sl_no DESC"
        cur.execute(query, params)
        expenses = cur.fetchall()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), AVG(amount) FROM expenses")
        stats = cur.fetchone()
        cur.close(); conn.close()
        return render_template("expenses_report.html",
            expenses=expenses, from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            total_expenses=stats[0] or 0,
            total_amount=stats[1] or 0, avg_amount=stats[2] or 0,
            reasons=reasons)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

# ================================================
# DIESEL PURCHASE
# ================================================
def diesel_allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in DIESEL_ALLOWED_EXTENSIONS

def ensure_diesel_table(conn):
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS diesel_purchase (
                    sl_no SERIAL PRIMARY KEY,
                    purchase_date DATE NOT NULL,
                    product VARCHAR(100) DEFAULT 'Diesel',
                    amount NUMERIC(12,2) NOT NULL,
                    rate NUMERIC(10,2) NOT NULL,
                    total_liter NUMERIC(12,3) GENERATED ALWAYS AS (
                        CASE WHEN rate > 0 THEN ROUND(amount / rate, 3) ELSE 0 END) STORED,
                    bill_image_path VARCHAR(255),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    conn.commit()
    cur.close()

def save_diesel_bill(file_storage):
    """Save uploaded bill; return stored relative path or None."""
    if not file_storage or not file_storage.filename:
        return None
    if not diesel_allowed_file(file_storage.filename):
        return None
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    name, ext = os.path.splitext(secure_filename(file_storage.filename))
    unique_filename = f"{name}_{timestamp}{ext}"
    file_storage.save(os.path.join(DIESEL_UPLOAD_FOLDER, unique_filename))
    return f"/static/uploads/diesel/{unique_filename}"

def delete_diesel_file(path):
    if not path:
        return
    try:
        full = os.path.join(DIESEL_UPLOAD_FOLDER, os.path.basename(path))
        if os.path.exists(full):
            os.remove(full)
    except Exception as e:
        logger.error(f"Could not delete diesel bill file: {e}")

@app.route("/uploads/diesel/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(DIESEL_UPLOAD_FOLDER, filename)

@app.route("/diesel")
def diesel_index():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "danger")
        return redirect(url_for('home'))
    try:
        ensure_diesel_table(conn)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""SELECT sl_no AS id, purchase_date, product, amount, rate, total_liter, bill_image_path
                       FROM diesel_purchase ORDER BY purchase_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        total_amount = sum(float(p['amount'] or 0) for p in purchases)
        total_liters = sum(float(p['total_liter'] or 0) for p in purchases)
        return render_template("diesel_index.html", purchases=purchases,
                               total_amount=total_amount, total_liters=total_liters)
    except Exception as e:
        traceback.print_exc()
        flash(f"Error: {str(e)}", "danger")
        return redirect(url_for('home'))

@app.route("/diesel/add", methods=["GET", "POST"])
def diesel_add():
    if request.method == "POST":
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "danger")
            return redirect(url_for('diesel_add'))
        try:
            ensure_diesel_table(conn)
            purchase_date = request.form.get('purchase_date', '').strip()
            product = request.form.get('product', '').strip() or 'Diesel'
            amount = float(request.form.get('amount') or 0)
            rate = float(request.form.get('rate') or 0)
            if not purchase_date or amount <= 0 or rate <= 0:
                flash("Date, amount and rate are required (greater than zero).", "danger")
                return redirect(url_for('diesel_add'))
            bill_path = save_diesel_bill(request.files.get('bill_image'))
            cur = conn.cursor()
            cur.execute("""INSERT INTO diesel_purchase
                           (purchase_date, product, amount, rate, bill_image_path)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (purchase_date, product, amount, rate, bill_path))
            conn.commit()
            cur.close(); conn.close()
            flash("✅ Diesel purchase added successfully!", "success")
            return redirect(url_for('diesel_index'))
        except Exception as e:
            conn.rollback()
            traceback.print_exc()
            flash(f"Error: {str(e)}", "danger")
            return redirect(url_for('diesel_add'))
    return render_template("diesel_form.html", edit_mode=False, purchase=None, now=datetime.now())

# Alias so existing links in home.html (url_for('add_purchase_route')) keep working
app.add_url_rule("/diesel/add", endpoint="add_purchase_route",
                 view_func=diesel_add, methods=["GET", "POST"])

@app.route("/diesel/edit/<int:purchase_id>", methods=["GET", "POST"])
def diesel_edit(purchase_id):
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "danger")
        return redirect(url_for('diesel_index'))
    try:
        ensure_diesel_table(conn)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""SELECT sl_no AS id, purchase_date, product, amount, rate, total_liter, bill_image_path
                       FROM diesel_purchase WHERE sl_no = %s""", (purchase_id,))
        purchase = cur.fetchone()
        if not purchase:
            cur.close(); conn.close()
            flash("Purchase not found.", "danger")
            return redirect(url_for('diesel_index'))

        if request.method == "POST":
            purchase_date = request.form.get('purchase_date', '').strip()
            product = request.form.get('product', '').strip() or 'Diesel'
            amount = float(request.form.get('amount') or 0)
            rate = float(request.form.get('rate') or 0)
            if not purchase_date or amount <= 0 or rate <= 0:
                cur.close(); conn.close()
                flash("Date, amount and rate are required (greater than zero).", "danger")
                return redirect(url_for('diesel_edit', purchase_id=purchase_id))
            bill_path = purchase['bill_image_path']
            new_path = save_diesel_bill(request.files.get('bill_image'))
            if new_path:
                delete_diesel_file(bill_path)
                bill_path = new_path

            cur.execute("""UPDATE diesel_purchase
                           SET purchase_date=%s, product=%s, amount=%s, rate=%s,
                               bill_image_path=%s
                           WHERE sl_no=%s""",
                        (purchase_date, product, amount, rate, bill_path, purchase_id))
            conn.commit()
            cur.close(); conn.close()
            flash("✅ Diesel purchase updated successfully!", "success")
            return redirect(url_for('diesel_index'))

        cur.close(); conn.close()
        return render_template("diesel_form.html", edit_mode=True, purchase=purchase, now=datetime.now())
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        traceback.print_exc()
        flash(f"Error: {str(e)}", "danger")
        return redirect(url_for('diesel_index'))

@app.route("/diesel/delete/<int:purchase_id>", methods=["POST"])
def diesel_delete(purchase_id):
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "danger")
        return redirect(url_for('diesel_index'))
    try:
        cur = conn.cursor()
        cur.execute("SELECT bill_image_path FROM diesel_purchase WHERE sl_no = %s", (purchase_id,))
        row = cur.fetchone()
        cur.execute("DELETE FROM diesel_purchase WHERE sl_no = %s", (purchase_id,))
        conn.commit()
        cur.close(); conn.close()
        if row:
            delete_diesel_file(row[0])
        flash("Diesel purchase deleted.", "success")
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f"Error: {str(e)}", "danger")
    return redirect(url_for('diesel_index'))

# ================================================
# TOTAL TRACTOR RUNNING TIME  (daily_tractor + tractor)
# ================================================
def _to_time(v):
    """Accept time / datetime / 'HH:MM[:SS]' / 'hh:mm AM' and return a time object (or None)."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.time()
    if hasattr(v, 'hour') and hasattr(v, 'minute'):
        return v
    txt = str(v).strip()
    for fmt in ('%H:%M:%S', '%H:%M', '%I:%M %p', '%I:%M:%S %p', '%I:%M%p'):
        try:
            return datetime.strptime(txt, fmt).time()
        except ValueError:
            continue
    return None

def calc_run_minutes(start, stop, total_time=None):
    """Running time in minutes from start/stop (handles past-midnight); falls back to total_time."""
    s, e = _to_time(start), _to_time(stop)
    if s is not None and e is not None:
        sm = s.hour * 60 + s.minute + s.second / 60.0
        em = e.hour * 60 + e.minute + e.second / 60.0
        diff = em - sm
        if diff < 0:
            diff += 24 * 60
        return diff
    if total_time is not None and hasattr(total_time, 'total_seconds'):
        return total_time.total_seconds() / 60.0
    return 0.0

def fmt_minutes(m):
    m = int(round(m or 0))
    return f"{m // 60}h {m % 60:02d}m"

@app.route("/tractor_running_time")
def tractor_running_time():
    from_date = request.args.get('from_date', '').strip()
    to_date = request.args.get('to_date', '').strip()
    selected_fy = request.args.get('fy', '').strip()
    from_date, to_date = resolve_fy_dates('agri', from_date, to_date, selected_fy)
    farmer = request.args.get('farmer', '').strip()
    source = request.args.get('source', 'all').strip() or 'all'   # all | daily | tractor

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "danger")
        return redirect(url_for('home'))
    try:
        cur = conn.cursor()

        # farmer dropdown: names from both tables
        cur.execute("""SELECT DISTINCT iname FROM daily_tractor WHERE iname IS NOT NULL
                       UNION
                       SELECT DISTINCT name_batayidar FROM tractor WHERE name_batayidar IS NOT NULL
                       ORDER BY 1""")
        farmers = [r[0] for r in cur.fetchall()]

        entries = []

        # ---- daily_tractor ----
        if source in ('all', 'daily'):
            q = """SELECT s_date, iname, start_time, stop_time, total_time, amount, reason
                   FROM daily_tractor WHERE 1=1"""
            params = []
            if from_date:
                q += " AND s_date >= %s"; params.append(from_date)
            if to_date:
                q += " AND s_date <= %s"; params.append(to_date)
            if farmer:
                q += " AND iname = %s"; params.append(farmer)
            cur.execute(q, params)
            for r in cur.fetchall():
                mins = calc_run_minutes(r[2], r[3], r[4])
                entries.append({
                    'date': r[0], 'source': 'Daily Tractor', 'farmer': r[1] or '',
                    'crop': '', 'start': fmt_time_12h(r[2]), 'stop': fmt_time_12h(r[3]),
                    'minutes': mins, 'amount': float(r[5] or 0), 'reason': r[6] or '',
                })

        # ---- tractor ----
        if source in ('all', 'tractor'):
            q = """SELECT sdate, name_batayidar, crop, start_time, stop_time, amount, reason
                   FROM tractor WHERE 1=1"""
            params = []
            if from_date:
                q += " AND sdate >= %s"; params.append(from_date)
            if to_date:
                q += " AND sdate <= %s"; params.append(to_date)
            if farmer:
                q += " AND name_batayidar = %s"; params.append(farmer)
            cur.execute(q, params)
            for r in cur.fetchall():
                mins = calc_run_minutes(r[3], r[4])
                entries.append({
                    'date': r[0], 'source': 'Tractor', 'farmer': r[1] or '',
                    'crop': r[2] or '', 'start': fmt_time_12h(r[3]), 'stop': fmt_time_12h(r[4]),
                    'minutes': mins, 'amount': float(r[5] or 0), 'reason': r[6] or '',
                })
        cur.close(); conn.close()

        entries.sort(key=lambda e: (e['date'] is not None, e['date']), reverse=True)

        total_min = sum(e['minutes'] for e in entries)
        daily_min = sum(e['minutes'] for e in entries if e['source'] == 'Daily Tractor')
        tractor_min = sum(e['minutes'] for e in entries if e['source'] == 'Tractor')
        daily_count = sum(1 for e in entries if e['source'] == 'Daily Tractor')
        tractor_count = sum(1 for e in entries if e['source'] == 'Tractor')
        total_amount = sum(e['amount'] for e in entries)

        # per-farmer breakdown
        by_farmer = {}
        for e in entries:
            f = by_farmer.setdefault(e['farmer'] or '-', {'daily': 0.0, 'tractor': 0.0, 'count': 0})
            if e['source'] == 'Daily Tractor':
                f['daily'] += e['minutes']
            else:
                f['tractor'] += e['minutes']
            f['count'] += 1
        farmer_rows = []
        for name, f in by_farmer.items():
            tot = f['daily'] + f['tractor']
            farmer_rows.append({
                'name': name, 'count': f['count'],
                'daily': fmt_minutes(f['daily']), 'tractor': fmt_minutes(f['tractor']),
                'total': fmt_minutes(tot), 'hours': round(tot / 60.0, 2), 'total_min': tot,
            })
        farmer_rows.sort(key=lambda x: x['total_min'], reverse=True)

        for e in entries:
            e['date_str'] = e['date'].strftime('%d-%m-%Y') if e['date'] else ''
            e['duration'] = fmt_minutes(e['minutes'])

        return render_template("tractor_running_time.html",
            entries=entries, farmer_rows=farmer_rows, farmers=farmers,
            from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            selected_farmer=farmer, source=source,
            total_time=fmt_minutes(total_min), total_hours=round(total_min / 60.0, 2),
            daily_time=fmt_minutes(daily_min), tractor_time=fmt_minutes(tractor_min),
            daily_count=daily_count, tractor_count=tractor_count,
            total_count=len(entries), total_amount=total_amount,
            print_date=datetime.now().strftime('%d-%m-%Y %I:%M %p'))
    except Exception as e:
        try: conn.close()
        except Exception: pass
        traceback.print_exc()
        flash(f"Error: {str(e)}", "danger")
        return redirect(url_for('home'))

# Extra URLs that open the same running-time report
app.add_url_rule("/total_running_tractor", endpoint="total_running_tractor",
                 view_func=tractor_running_time)
app.add_url_rule("/total_tractor_running_time", endpoint="total_tractor_running_time",
                 view_func=tractor_running_time)

# ================================================
# HEALTH CHECK
# ================================================
@app.route("/health")
def health_check():
    return jsonify({
        'status': 'healthy',
        'database_connected': check_db_connection(),
        'hindi_font': HINDI_FONT,
        'rupee_font': RUPEE_FONT,
        'playwright_available': PLAYWRIGHT_AVAILABLE,
        'qrcode_available': QRCODE_AVAILABLE,
        'timestamp': datetime.now().isoformat()
    })

# ================================================
# ENTRY POINT
# ================================================
if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("PDF ENGINE DIAGNOSTIC")
    print("=" * 70)
    print(f"ReportLab Hindi font : {HINDI_FONT}")
    print(f"Rupee font           : {RUPEE_FONT}")
    print(f"Playwright available : {PLAYWRIGHT_AVAILABLE}")
    print(f"QR code available    : {QRCODE_AVAILABLE}")
    print("=" * 70)
    print("\n🌾 AGRICULTURE MANAGEMENT SYSTEM")
    print("🚀 Server running at: http://localhost:5000")
    print("=" * 70)

    app.run(debug=True, port=5000, host="0.0.0.0")