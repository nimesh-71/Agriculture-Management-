from flask import Flask, render_template, request, make_response, flash, jsonify, redirect, url_for, send_file
import psycopg2
from io import BytesIO
from datetime import datetime
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Spacer, Paragraph
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import traceback
import logging
import re
import os
import urllib.parse
from flask_cors import CORS
from werkzeug.utils import secure_filename

app = Flask(__name__)

# ================================================
# CONFIGURATION
# ================================================

app.secret_key = os.environ.get("SECRET_KEY", "agriculture-secret-key-2024")
app.config['SECRET_KEY'] = 'your-secret-key-here-2024'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

CORS(app, origins=["http://localhost:5000", "http://127.0.0.1:5000"], supports_credentials=True)

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "database": os.environ.get("DB_NAME", "agriclture"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", "nkb@207119"),
    "port": os.environ.get("DB_PORT", "5432")
}

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
if not os.path.exists(TEMPLATES_DIR):
    os.makedirs(TEMPLATES_DIR)

# ================================================
# UPLOAD FOLDER CONFIGURATION
# ================================================

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads', 'bills')
ALLOWED_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png'}

# Create upload folder if not exists
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)
    print(f"✓ Created upload folder: {UPLOAD_FOLDER}")

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# ================================================
# HINDI FONT SETUP
# ================================================

def setup_hindi_font():
    font_candidates = [
        ('Mangal',    'C:/Windows/Fonts/mangal.ttf'),
        ('Nirmala',   'C:/Windows/Fonts/Nirmala.ttf'),
        ('NirmalaUI', 'C:/Windows/Fonts/NirmalaUI.ttf'),
        ('ArialUni',  'C:/Windows/Fonts/arialuni.ttf'),
        ('Arial',     'C:/Windows/Fonts/arial.ttf'),
        ('Lohit',     '/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf'),
        ('FreeSans',  '/usr/share/fonts/truetype/freefont/FreeSans.ttf'),
    ]

    for font_name, font_path in font_candidates:
        if os.path.exists(font_path):
            try:
                pdfmetrics.registerFont(TTFont(font_name, font_path))
                print(f"✓ Hindi font registered: {font_name} ({font_path})")
                return font_name
            except Exception as e:
                print(f"✗ Could not register {font_path}: {e}")
                continue

    print("⚠️  No Hindi font found — falling back to Helvetica")
    return 'Helvetica'

HINDI_FONT = setup_hindi_font()

def make_hindi_paragraph_style(base_styles, name='HindiNormal', font_size=10, leading=14, alignment=0, text_color=colors.black):
    style = ParagraphStyle(name, parent=base_styles['Normal'], fontName=HINDI_FONT, fontSize=font_size, leading=leading, alignment=alignment, textColor=text_color)
    return style

def hindi_cell(text, style):
    try:
        safe = str(text) if text is not None else ''
        return Paragraph(safe, style)
    except Exception:
        return str(text) if text is not None else ''

# ================================================
# FORMATTING FUNCTIONS
# ================================================

def format_currency(value):
    try:
        if value is None:
            return "Rs. 0.00"
        return f"Rs. {float(value):,.2f}"
    except (ValueError, TypeError):
        return "Rs. 0.00"

def format_number(value):
    try:
        if value is None:
            return "0.00"
        return f"{float(value):,.2f}"
    except (ValueError, TypeError):
        return "0.00"

def format_time_short(value):
    try:
        if value is None:
            return "00:00"
        if isinstance(value, str) and ':' in value:
            parts = value.split(':')
            if len(parts) >= 2:
                return f"{parts[0].zfill(2)}:{parts[1].zfill(2)}"
        return str(value) if value else "00:00"
    except Exception:
        return "00:00"

def calculate_duration_hours(start_time, stop_time):
    try:
        if not start_time or not stop_time:
            return 0.0
        start_parts = str(start_time).split(':')
        stop_parts  = str(stop_time).split(':')
        start_minutes = int(start_parts[0]) * 60 + int(start_parts[1])
        stop_minutes  = int(stop_parts[0])  * 60 + int(stop_parts[1])
        diff = stop_minutes - start_minutes
        if diff < 0:
            diff += 24 * 60
        return round(diff / 60, 2)
    except Exception:
        return 0.0

def sanitize_filename(text):
    if not text:
        return "report"
    text = re.sub(r'[^\x00-\x7F]+', '_', text)
    text = re.sub(r'[\\/*?:"<>|]', "_", text)
    text = text.replace(' ', '_')
    text = text.replace('-', '_')
    text = re.sub(r'_+', '_', text)
    text = text.strip('_')
    if not text:
        text = "report"
    return text

# ================================================
# REGISTER TEMPLATE FILTERS
# ================================================

app.jinja_env.filters['format_currency'] = format_currency
app.jinja_env.filters['format_number'] = format_number

# ================================================
# CONTEXT PROCESSOR
# ================================================

@app.context_processor
def inject_template_variables():
    return {
        'datetime': datetime,
        'db_connected': check_db_connection(),
        'now': datetime.now,
        'current_year': datetime.now().year,
        'format_currency': format_currency,
        'format_number': format_number,
    }

# ================================================
# DATABASE CONNECTION
# ================================================

def get_db_connection():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.autocommit = True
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
# HELPER FUNCTIONS
# ================================================

def get_batayidars():
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        print(f"ERROR in get_batayidars: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def get_crops():
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT crop FROM crop ORDER BY crop")
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        print(f"Error fetching crops: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def get_farmers_from_database():
    conn = get_db_connection()
    if not conn:
        return []
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT name_batayidar FROM tractor WHERE name_batayidar IS NOT NULL
            UNION SELECT DISTINCT name_batayidar FROM threshar
            UNION SELECT DISTINCT name_batayidar FROM master_batayidar
            ORDER BY name_batayidar
        """)
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        logger.error(f"Error getting farmers: {e}")
        return []
    finally:
        conn.close()

def get_crops_from_database():
    conn = get_db_connection()
    if not conn:
        return []
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT crop FROM tractor WHERE crop IS NOT NULL
            UNION SELECT DISTINCT crop FROM threshar
            UNION SELECT DISTINCT crop FROM crop
            ORDER BY crop
        """)
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        logger.error(f"Error getting crops: {e}")
        return []
    finally:
        conn.close()

def get_medicine_names_from_purchase():
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT m_name FROM medicine_purchase ORDER BY m_name")
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        print(f"Error fetching medicine names: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def get_weedicide_names_from_purchase():
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT m_name FROM weedicide_purchase ORDER BY m_name")
        return [row[0] for row in cur.fetchall()]
    except Exception as e:
        print(f"Error fetching weedicide names: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def calculate_seed_return(crop_name, seed_qty):
    try:
        if not seed_qty:
            return 0
        c = str(crop_name).lower()
        if 'wheat' in c:   return float(seed_qty) * 1.5
        if 'chana' in c:   return float(seed_qty) * 1.5
        if 'paddy' in c:   return float(seed_qty) * 2
        if 'moong' in c:   return float(seed_qty) * 2
        return float(seed_qty)
    except Exception:
        return float(seed_qty) if seed_qty else 0

def calculate_koota(crop_name, seed_qty):
    try:
        if not seed_qty:
            return 0
        c = str(crop_name).lower()
        if 'wheat' in c: return float(seed_qty)
        if 'chana' in c: return float(seed_qty) / 2
        return 0
    except Exception:
        return 0

# ================================================
# HOME PAGE
# ================================================

@app.route("/")
def home():
    farmers = get_farmers_from_database()
    return render_template("home.html", farmers=farmers)

# ================================================
# CROP REPORT FORM PAGE
# ================================================

@app.route("/crop_report", methods=["GET", "POST"])
def crop_report():
    try:
        farmers = get_farmers_from_database()
        crops   = get_crops_from_database()

        selected_farmer = request.form.get("farmer", "")
        selected_crop   = request.form.get("crop", "")

        t_total = th_total = f_total = m_total = w_total = 0.0
        s_total = s_total_return = k_total = cp_total = 0.0

        tractor_transactions    = []
        threshar_transactions   = []
        fertilizer_transactions = []
        medicine_transactions   = []
        weedicide_transactions  = []

        both_selected = bool(selected_farmer and selected_crop)

        if both_selected:
            conn = get_db_connection()
            if conn:
                try:
                    cur = conn.cursor()

                    cur.execute("""SELECT sdate, start_time, stop_time, rate, amount, reason
                                   FROM tractor WHERE name_batayidar=%s AND crop=%s ORDER BY sdate""",
                                (selected_farmer, selected_crop))
                    tractor_transactions = cur.fetchall()
                    cur.execute("SELECT COALESCE(SUM(amount),0) FROM tractor WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    t_total = float(cur.fetchone()[0] or 0)

                    cur.execute("""SELECT sdate, start_time, stop_time, rate, amount, reason
                                   FROM threshar WHERE name_batayidar=%s AND crop=%s ORDER BY sdate""",
                                (selected_farmer, selected_crop))
                    threshar_transactions = cur.fetchall()
                    cur.execute("SELECT COALESCE(SUM(amount),0) FROM threshar WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    th_total = float(cur.fetchone()[0] or 0)

                    cur.execute("""SELECT i_date, product_name, qty, price, amount
                                   FROM fertilizer_uses WHERE name_batayidar=%s AND crop=%s ORDER BY i_date""",
                                (selected_farmer, selected_crop))
                    fertilizer_transactions = cur.fetchall()
                    cur.execute("SELECT COALESCE(SUM(amount),0) FROM fertilizer_uses WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    f_total = float(cur.fetchone()[0] or 0)

                    cur.execute("""SELECT p_date, medicine_name, qty, price, amount
                                   FROM medicine_uses WHERE name_batayidar=%s AND crop=%s ORDER BY p_date""",
                                (selected_farmer, selected_crop))
                    medicine_transactions = cur.fetchall()
                    cur.execute("SELECT COALESCE(SUM(amount),0) FROM medicine_uses WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    m_total = float(cur.fetchone()[0] or 0)

                    cur.execute("""SELECT p_date, medicine_name, qty, price, amount
                                   FROM weedicide_uses WHERE name_batayidar=%s AND crop=%s ORDER BY p_date""",
                                (selected_farmer, selected_crop))
                    weedicide_transactions = cur.fetchall()
                    cur.execute("SELECT COALESCE(SUM(amount),0) FROM weedicide_uses WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    w_total = float(cur.fetchone()[0] or 0)

                    cur.execute("SELECT crop, qty FROM seed WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    for row in cur.fetchall():
                        if row[1]:
                            s_total        += float(row[1])
                            s_total_return += calculate_seed_return(row[0], row[1])
                            k_total        += calculate_koota(row[0], row[1])

                    cur.execute("SELECT qty_kg FROM crop_production WHERE name_batayidar=%s AND crop=%s",
                                (selected_farmer, selected_crop))
                    for row in cur.fetchall():
                        if row[0]:
                            cp_total += float(row[0])

                    cur.close()
                except Exception as e:
                    logger.error(f"Data fetch error: {e}")
                finally:
                    conn.close()

        net_production = cp_total - s_total_return - k_total

        return render_template(
            "crop_report.html",
            farmers=farmers, crops=crops,
            selected_farmer=selected_farmer, selected_crop=selected_crop,
            t_total=t_total, th_total=th_total, f_total=f_total,
            m_total=m_total, w_total=w_total, s_total=s_total,
            s_total_return=s_total_return, k_total=k_total,
            cp_total=cp_total, net_production=net_production,
            tractor_transactions=tractor_transactions,
            threshar_transactions=threshar_transactions,
            fertilizer_transactions=fertilizer_transactions,
            medicine_transactions=medicine_transactions,
            weedicide_transactions=weedicide_transactions,
            both_selected=both_selected, len=len
        )
    except Exception as e:
        logger.error(f"Report error: {e}")
        flash(f"Error: {str(e)}", "error")
        return render_template("crop_report.html", farmers=[], crops=[], both_selected=False)

# ================================================
# CROP REPORT PDF - LANDSCAPE
# ================================================

@app.route("/download-crop-pdf", methods=["GET"])
def download_crop_pdf():
    try:
        farmer_name = request.args.get('farmer', '')
        crop_name = request.args.get('crop', '')

        farmer_name = urllib.parse.unquote(farmer_name)
        crop_name = urllib.parse.unquote(crop_name)

        if not farmer_name or farmer_name == "":
            flash("Farmer name is required", "error")
            return redirect(url_for('crop_report'))

        if not crop_name or crop_name == "":
            flash("Crop name is required", "error")
            return redirect(url_for('crop_report'))

        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('crop_report'))

        try:
            cur = conn.cursor()

            cur.execute("""SELECT sdate, start_time, stop_time, rate, amount, reason
                           FROM tractor WHERE name_batayidar=%s AND crop=%s ORDER BY sdate""",
                        (farmer_name, crop_name))
            tractor_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM tractor WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            t_total = float(cur.fetchone()[0] or 0)

            cur.execute("""SELECT sdate, start_time, stop_time, rate, amount, reason
                           FROM threshar WHERE name_batayidar=%s AND crop=%s ORDER BY sdate""",
                        (farmer_name, crop_name))
            threshar_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM threshar WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            th_total = float(cur.fetchone()[0] or 0)

            cur.execute("""SELECT i_date, product_name, qty, price, amount
                           FROM fertilizer_uses WHERE name_batayidar=%s AND crop=%s ORDER BY i_date""",
                        (farmer_name, crop_name))
            fertilizer_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM fertilizer_uses WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            f_total = float(cur.fetchone()[0] or 0)

            cur.execute("""SELECT p_date, medicine_name, qty, price, amount
                           FROM medicine_uses WHERE name_batayidar=%s AND crop=%s ORDER BY p_date""",
                        (farmer_name, crop_name))
            medicine_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM medicine_uses WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            m_total = float(cur.fetchone()[0] or 0)

            cur.execute("""SELECT p_date, medicine_name, qty, price, amount
                           FROM weedicide_uses WHERE name_batayidar=%s AND crop=%s ORDER BY p_date""",
                        (farmer_name, crop_name))
            weedicide_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM weedicide_uses WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            w_total = float(cur.fetchone()[0] or 0)

            cur.execute("SELECT crop, qty FROM seed WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            s_total = s_total_return = k_total = 0
            for row in cur.fetchall():
                if row[1]:
                    s_total        += float(row[1])
                    s_total_return += calculate_seed_return(row[0], row[1])
                    k_total        += calculate_koota(row[0], row[1])

            cur.execute("SELECT qty_kg FROM crop_production WHERE name_batayidar=%s AND crop=%s",
                        (farmer_name, crop_name))
            cp_total = sum(float(r[0]) for r in cur.fetchall() if r[0])

            cur.close()
            conn.close()

            net_production   = cp_total - s_total_return - k_total
            farmer_part      = net_production / 3
            company_part     = net_production - farmer_part
            total_expenses   = t_total + f_total + m_total + w_total + th_total
            expenses1        = t_total + w_total
            expenses2        = (f_total / 3) + (th_total / 3)
            taken_from_farmer = expenses1 + expenses2

            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=landscape(A4),
                                    rightMargin=30, leftMargin=30,
                                    topMargin=30, bottomMargin=30)
            story  = []
            styles = getSampleStyleSheet()

            title_style = ParagraphStyle('CropTitle', parent=styles['Heading1'], fontName=HINDI_FONT, fontSize=18, spaceAfter=20, alignment=1)
            section_style = ParagraphStyle('CropSection', parent=styles['Heading2'], fontName=HINDI_FONT, fontSize=13, spaceAfter=8, spaceBefore=12, textColor=colors.HexColor('#2E7D32'))
            normal_style = ParagraphStyle('CropNormal', parent=styles['Normal'], fontName=HINDI_FONT, fontSize=10, leading=14)
            cell_style = make_hindi_paragraph_style(styles, 'CropCell', font_size=10, leading=13)

            story.append(Paragraph(f"Crop Report: {farmer_name} - {crop_name}", title_style))
            story.append(Paragraph(f"Generated on: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}", normal_style))
            story.append(Spacer(1, 15))

            page_width  = landscape(A4)[0] - 60
            left_width  = page_width * 0.55
            right_width = page_width * 0.45

            left_content  = []
            right_content = []

            def make_table_style():
                return TableStyle([
                    ('FONTNAME',      (0, 0), (-1, -1), HINDI_FONT),
                    ('FONTSIZE',      (0, 0), (-1, -1), 10),
                    ('FONTNAME',      (0, 0), (-1,  0), HINDI_FONT),
                    ('FONTSIZE',      (0, 0), (-1,  0), 10),
                    ('BACKGROUND',    (0, 0), (-1,  0), colors.HexColor('#C8E6C9')),
                    ('TEXTCOLOR',     (0, 0), (-1,  0), colors.HexColor('#1B5E20')),
                    ('ROWBACKGROUNDS',(0, 1), (-1, -2), [colors.white, colors.HexColor('#F1F8E9')]),
                    ('ALIGN',         (0, 0), ( 3, -1), 'CENTER'),
                    ('ALIGN',         (4, 0), (-1, -2), 'RIGHT'),
                    ('GRID',          (0, 0), (-1, -2), 0.5, colors.HexColor('#BDBDBD')),
                    ('LINEABOVE',     (-2,-1), (-1, -1), 1.5, colors.black),
                    ('TOPPADDING',    (0, 0), (-1, -1), 5),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                    ('LEFTPADDING',   (0, 0), (-1, -1), 4),
                    ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
                ])

            if tractor_data:
                left_content.append(Paragraph("TRACTOR", section_style))
                hdr = [['Date', 'Start', 'Stop', 'Hrs', 'Rate', 'Amount', 'Purpose']]
                rows = []
                for t in tractor_data:
                    duration = calculate_duration_hours(t[1], t[2])
                    purpose = hindi_cell(str(t[5])[:15] if t[5] else '', cell_style)
                    start_str = format_time_short(t[1]) if t[1] else '00:00'
                    stop_str = format_time_short(t[2]) if t[2] else '00:00'
                    rows.append([
                        t[0].strftime('%d/%m/%Y') if t[0] else '',
                        start_str,
                        stop_str,
                        f"{duration:.2f}",
                        format_currency(t[3]) if t[3] else 'Rs. 0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                        purpose,
                    ])
                rows.append(['', '', '', '', 'Total:', format_currency(t_total), ''])
                tbl = Table(hdr + rows, colWidths=[left_width*0.12, left_width*0.12, left_width*0.12, left_width*0.10, left_width*0.14, left_width*0.15, left_width*0.25])
                tbl.setStyle(make_table_style())
                left_content.append(tbl)
                left_content.append(Spacer(1, 10))

            if threshar_data:
                left_content.append(Paragraph("THRESHER", section_style))
                hdr = [['Date', 'Start', 'Stop', 'Hrs', 'Rate', 'Amount', 'Purpose']]
                rows = []
                for t in threshar_data:
                    duration = calculate_duration_hours(t[1], t[2])
                    purpose = hindi_cell(str(t[5])[:15] if t[5] else '', cell_style)
                    start_str = format_time_short(t[1]) if t[1] else '00:00'
                    stop_str = format_time_short(t[2]) if t[2] else '00:00'
                    rows.append([
                        t[0].strftime('%d/%m/%Y') if t[0] else '',
                        start_str,
                        stop_str,
                        f"{duration:.2f}",
                        format_currency(t[3]) if t[3] else 'Rs. 0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                        purpose,
                    ])
                rows.append(['', '', '', '', 'Total:', format_currency(th_total), ''])
                tbl = Table(hdr + rows, colWidths=[left_width*0.12, left_width*0.12, left_width*0.12, left_width*0.10, left_width*0.14, left_width*0.15, left_width*0.25])
                tbl.setStyle(make_table_style())
                left_content.append(tbl)
                left_content.append(Spacer(1, 10))

            if fertilizer_data:
                left_content.append(Paragraph("FERTILIZER", section_style))
                hdr = [['Date', 'Product', 'Qty', 'Price', 'Amount']]
                rows = []
                for t in fertilizer_data:
                    product = hindi_cell(str(t[1])[:20] if t[1] else '', cell_style)
                    rows.append([
                        t[0].strftime('%d/%m/%Y') if t[0] else '',
                        product,
                        format_number(t[2]) if t[2] else '0.00',
                        format_currency(t[3]) if t[3] else 'Rs. 0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                    ])
                rows.append(['', '', '', 'Total:', format_currency(f_total)])
                tbl = Table(hdr + rows, colWidths=[left_width*0.15, left_width*0.30, left_width*0.15, left_width*0.20, left_width*0.20])
                tbl.setStyle(make_table_style())
                left_content.append(tbl)
                left_content.append(Spacer(1, 10))

            if medicine_data:
                left_content.append(Paragraph("MEDICINE", section_style))
                hdr = [['Date', 'Medicine', 'Qty', 'Amount']]
                rows = []
                for t in medicine_data:
                    med = hindi_cell(str(t[1])[:25] if t[1] else '', cell_style)
                    rows.append([
                        t[0].strftime('%d/%m/%Y') if t[0] else '',
                        med,
                        format_number(t[2]) if t[2] else '0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                    ])
                rows.append(['', '', 'Total:', format_currency(m_total)])
                tbl = Table(hdr + rows, colWidths=[left_width*0.15, left_width*0.45, left_width*0.15, left_width*0.25])
                tbl.setStyle(make_table_style())
                left_content.append(tbl)
                left_content.append(Spacer(1, 10))

            if weedicide_data:
                left_content.append(Paragraph("WEEDICIDE", section_style))
                hdr = [['Date', 'Medicine', 'Qty', 'Amount']]
                rows = []
                for t in weedicide_data:
                    med = hindi_cell(str(t[1])[:25] if t[1] else '', cell_style)
                    rows.append([
                        t[0].strftime('%d/%m/%Y') if t[0] else '',
                        med,
                        format_number(t[2]) if t[2] else '0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                    ])
                rows.append(['', '', 'Total:', format_currency(w_total)])
                tbl = Table(hdr + rows, colWidths=[left_width*0.15, left_width*0.45, left_width*0.15, left_width*0.25])
                tbl.setStyle(make_table_style())
                left_content.append(tbl)
                left_content.append(Spacer(1, 10))

            right_content.append(Paragraph("CROP CALCULATION", section_style))
            calc_data = [
                ['ITEM', 'QTY (KG)', 'ITEM', 'AMOUNT'],
                ['SEED',         format_number(s_total),        'TRACTOR',   format_currency(t_total)],
                ['PRODUCTION',   format_number(cp_total),       'FERTILIZER',format_currency(f_total)],
                ['SEED RETURN',  format_number(s_total_return), 'MEDICINE',  format_currency(m_total)],
                ['KOOTA',        format_number(k_total),        'WEEDICIDE', format_currency(w_total)],
                ['NET PROD.',    format_number(net_production), 'THRESHER',  format_currency(th_total)],
                ['', '',                                          'TOTAL EXP.',format_currency(total_expenses)],
            ]
            calc_tbl = Table(calc_data, colWidths=[right_width*0.35, right_width*0.20, right_width*0.25, right_width*0.20])
            calc_tbl.setStyle(TableStyle([
                ('FONTNAME',      (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE',      (0, 0), (-1, -1), 10),
                ('BACKGROUND',    (0, 0), (-1,  0), colors.HexColor('#C8E6C9')),
                ('TEXTCOLOR',     (0, 0), (-1,  0), colors.HexColor('#1B5E20')),
                ('ROWBACKGROUNDS',(0, 1), (-1, -2), [colors.white, colors.HexColor('#F1F8E9')]),
                ('ALIGN',         (0, 0), (-1, -1), 'CENTER'),
                ('ALIGN',         (1, 1), ( 1, -2), 'RIGHT'),
                ('ALIGN',         (3, 1), ( 3, -2), 'RIGHT'),
                ('GRID',          (0, 0), (-1, -1), 0.5, colors.HexColor('#BDBDBD')),
                ('LINEABOVE',     (-2,-1), (-1, -1), 1.5, colors.black),
                ('TOPPADDING',    (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ]))
            right_content.append(calc_tbl)
            right_content.append(Spacer(1, 15))

            right_content.append(Paragraph("FINAL CALCULATIONS", section_style))
            final_data = [
                ['ITEM', 'VALUE'],
                ['FARMER PART (1/3)',                    f"{format_number(farmer_part)} kg"],
                ['COMPANY PART (2/3)',                   f"{format_number(company_part)} kg"],
                ['EXPENSES1 (TRACTOR+WEEDICIDE)',        format_currency(expenses1)],
                ['EXPENSES2 (FERTILIZER/3+THRESHER/3)', format_currency(expenses2)],
                ['TOTAL TAKEN FROM FARMER',              format_currency(taken_from_farmer)],
            ]
            final_tbl = Table(final_data, colWidths=[right_width*0.70, right_width*0.30])
            final_tbl.setStyle(TableStyle([
                ('FONTNAME',      (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE',      (0, 0), (-1, -1), 10),
                ('BACKGROUND',    (0, 0), (-1,  0), colors.HexColor('#C8E6C9')),
                ('TEXTCOLOR',     (0, 0), (-1,  0), colors.HexColor('#1B5E20')),
                ('ROWBACKGROUNDS',(0, 1), (-1, -2), [colors.white, colors.HexColor('#F1F8E9')]),
                ('ALIGN',         (0, 0), ( 0, -1), 'LEFT'),
                ('ALIGN',         (1, 0), ( 1, -1), 'RIGHT'),
                ('GRID',          (0, 0), (-1, -1), 0.5, colors.HexColor('#BDBDBD')),
                ('LINEABOVE',     (0, -1), (-1, -1), 1.5, colors.black),
                ('TOPPADDING',    (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('LEFTPADDING',   (0, 0), (-1, -1), 6),
            ]))
            right_content.append(final_tbl)

            two_col = Table([[left_content, right_content]], colWidths=[left_width, right_width])
            two_col.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (1, 0), (1, 0), 15)]))
            story.append(two_col)

            story.append(Spacer(1, 30))
            sig_data = [["Farmer's Signature", "Company Representative's Signature"]]
            sig_tbl  = Table(sig_data, colWidths=[left_width, right_width])
            sig_tbl.setStyle(TableStyle([
                ('FONTNAME',  (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE',  (0, 0), (-1, -1), 11),
                ('ALIGN',     (0, 0), (-1, -1), 'CENTER'),
                ('LINEABOVE', (0, 0), ( 0,  0), 1, colors.black),
                ('LINEABOVE', (1, 0), ( 1,  0), 1, colors.black),
                ('TOPPADDING',(0, 0), (-1, -1), 8),
            ]))
            story.append(sig_tbl)

            doc.build(story)
            buffer.seek(0)

            safe_farmer = sanitize_filename(farmer_name)
            filename = f"{safe_farmer}.pdf"
            
            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
            
            flash(f'PDF Report saved successfully as: {filename}', 'success')
            
            return response

        except Exception as e:
            if conn:
                conn.close()
            raise e

    except Exception as e:
        logger.error(f"PDF error: {e}")
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for('crop_report'))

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

        farmers = []
        try:
            cur.execute("SELECT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
            farmers = [row[0] for row in cur.fetchall()]
            print(f"Found {len(farmers)} farmers in master_batayidar")
        except Exception as e:
            print(f"Error fetching from master_batayidar: {e}")

        if not farmers:
            try:
                cur.execute("SELECT DISTINCT name_batayidar FROM sugarcane_n WHERE name_batayidar IS NOT NULL AND name_batayidar != '' ORDER BY name_batayidar")
                farmers = [row[0] for row in cur.fetchall()]
                print(f"Found {len(farmers)} farmers in sugarcane_n")
            except Exception as e:
                print(f"Error fetching from sugarcane_n: {e}")

        selected_farmer = None
        if request.method == "POST":
            selected_farmer = request.form.get("farmer")
            print(f"Selected farmer: {selected_farmer}")

        s_amount = s_t_amt = s_h_amt = s_net_wet = 0.0
        f_total = m_total = 0.0
        sugarcane_transactions = []
        fertilizer_transactions = []
        medicine_transactions = []

        if selected_farmer and selected_farmer.strip():
            try:
                cur.execute("""SELECT COALESCE(SUM(amount),0), COALESCE(SUM(t_amount),0),
                                      COALESCE(SUM(h_amount),0), COALESCE(SUM(net_wet),0)
                               FROM sugarcane_n WHERE name_batayidar=%s""", (selected_farmer,))
                totals = cur.fetchone()
                if totals:
                    s_amount, s_t_amt, s_h_amt, s_net_wet = [float(v or 0) for v in totals]
            except Exception as e:
                print(f"Sugarcane totals error: {e}")

            try:
                cur.execute("SELECT COALESCE(SUM(amount),0) FROM fertilizer_uses WHERE name_batayidar=%s", (selected_farmer,))
                f_total = float(cur.fetchone()[0] or 0)
            except Exception as e:
                print(f"Fertilizer error: {e}")

            try:
                cur.execute("SELECT COALESCE(SUM(amount),0) FROM medicine_uses WHERE name_batayidar=%s", (selected_farmer,))
                m_total = float(cur.fetchone()[0] or 0)
            except Exception as e:
                print(f"Medicine error: {e}")

            try:
                cur.execute("""SELECT s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                                      transport_charge, t_amount, harvesting_charge, h_amount, reasion
                               FROM sugarcane_n WHERE name_batayidar=%s ORDER BY s_date DESC""", (selected_farmer,))
                sugarcane_transactions = cur.fetchall()
            except Exception as e:
                print(f"Sugarcane transactions error: {e}")

            try:
                cur.execute("""SELECT i_date, product_name, qty, price, amount
                               FROM fertilizer_uses WHERE name_batayidar=%s ORDER BY i_date DESC""", (selected_farmer,))
                fertilizer_transactions = cur.fetchall()
            except Exception as e:
                print(f"Fertilizer transactions error: {e}")

            try:
                cur.execute("""SELECT p_date, medicine_name, qty, unit_qty, unit, price, amount
                               FROM medicine_uses WHERE name_batayidar=%s ORDER BY p_date DESC""", (selected_farmer,))
                medicine_transactions = cur.fetchall()
            except Exception as e:
                print(f"Medicine transactions error: {e}")

        total_expenses = s_t_amt + f_total + m_total
        net_price      = s_amount - total_expenses
        quarter_share  = net_price / 4 if net_price != 0 else 0
        half_harvest   = s_h_amt   / 2 if s_h_amt   != 0 else 0
        farmer_share   = quarter_share - half_harvest

        cur.close()
        conn.close()

        return render_template(
            "sugarcane.html",
            farmers=farmers, 
            selected_farmer=selected_farmer,
            s_amount=s_amount, 
            s_t_amt=s_t_amt, 
            s_h_amt=s_h_amt,
            s_net_wet=s_net_wet, 
            f_total=f_total, 
            m_total=m_total,
            total_expenses=total_expenses, 
            net_price=net_price,
            quarter_share=quarter_share, 
            half_harvest=half_harvest,
            farmer_share=farmer_share,
            sugarcane_transactions=sugarcane_transactions,
            fertilizer_transactions=fertilizer_transactions,
            medicine_transactions=medicine_transactions,
            len=len
        )

    except Exception as e:
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
        if conn: conn.close()
        return render_template("sugarcane.html", farmers=[], selected_farmer=None)

# ================================================
# SUGARCANE PDF - A3 LANDSCAPE
# ================================================

@app.route("/download-sugarcane-pdf", methods=["GET"])
def download_sugarcane_pdf():
    try:
        farmer_name = request.args.get('farmer', '')
        farmer_name = urllib.parse.unquote(farmer_name)
        
        if not farmer_name or farmer_name == "":
            flash("Please select a farmer", "warning")
            return redirect(url_for('sugarcane_report'))

        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('sugarcane_report'))

        try:
            cur = conn.cursor()

            # Get sugarcane transactions
            cur.execute("""SELECT s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                                  transport_charge, t_amount, harvesting_charge, h_amount, reasion
                           FROM sugarcane_n WHERE name_batayidar=%s ORDER BY s_date""", (farmer_name,))
            sugarcane_transactions = cur.fetchall()

            # Get totals
            cur.execute("""SELECT COALESCE(SUM(amount),0), COALESCE(SUM(t_amount),0),
                                  COALESCE(SUM(h_amount),0), COALESCE(SUM(net_wet),0)
                           FROM sugarcane_n WHERE name_batayidar=%s""", (farmer_name,))
            totals = cur.fetchone()
            s_amount, s_t_amt, s_h_amt, s_net_wet = [float(v or 0) for v in totals]

            # Get fertilizer transactions
            cur.execute("""SELECT i_date, product_name, qty, price, amount
                           FROM fertilizer_uses WHERE name_batayidar=%s ORDER BY i_date""", (farmer_name,))
            fertilizer_transactions = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM fertilizer_uses WHERE name_batayidar=%s", (farmer_name,))
            f_total = float(cur.fetchone()[0] or 0)

            # Get medicine transactions
            cur.execute("""SELECT p_date, medicine_name, qty, unit_qty, unit, price, amount
                           FROM medicine_uses WHERE name_batayidar=%s ORDER BY p_date""", (farmer_name,))
            medicine_transactions = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount),0) FROM medicine_uses WHERE name_batayidar=%s", (farmer_name,))
            m_total = float(cur.fetchone()[0] or 0)

            cur.close()
            conn.close()

            total_expenses = s_t_amt + f_total + m_total
            net_price      = s_amount - total_expenses
            quarter_share  = net_price / 4 if net_price != 0 else 0
            half_harvest   = s_h_amt   / 2 if s_h_amt   != 0 else 0
            farmer_share   = quarter_share - half_harvest

            # Create PDF with A3 LANDSCAPE - 1cm margins
            margin_cm = 1 * cm
            
            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=landscape(A3),
                                    rightMargin=margin_cm, leftMargin=margin_cm,
                                    topMargin=margin_cm, bottomMargin=margin_cm)
            story  = []
            styles = getSampleStyleSheet()

            title_style = ParagraphStyle('SugTitle', parent=styles['Heading1'], fontName=HINDI_FONT, fontSize=19, spaceAfter=20, alignment=1)
            section_style = ParagraphStyle('SugSection', parent=styles['Heading2'], fontName=HINDI_FONT, fontSize=15, spaceAfter=8, spaceBefore=12, textColor=colors.HexColor('#2E7D32'))
            normal_style = ParagraphStyle('SugNormal', parent=styles['Normal'], fontName=HINDI_FONT, fontSize=13, leading=17)
            cell_style = make_hindi_paragraph_style(styles, 'SugCell', font_size=11, leading=15)

            story.append(Paragraph(f"Sugarcane Report: {farmer_name}", title_style))
            story.append(Paragraph(f"Generated on: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}", normal_style))
            story.append(Spacer(1, 12))

            page_width = landscape(A3)[0] - (2 * margin_cm)
            
            left_width = page_width * 0.70
            right_width = page_width * 0.30

            left_content = []
            right_content = []

            def make_table_style(font_size=10.5):
                return TableStyle([
                    ('FONTNAME',      (0, 0), (-1, -1), HINDI_FONT),
                    ('FONTSIZE',      (0, 0), (-1, -1), font_size),
                    ('FONTNAME',      (0, 0), (-1,  0), HINDI_FONT),
                    ('FONTSIZE',      (0, 0), (-1,  0), font_size),
                    ('BACKGROUND',    (0, 0), (-1,  0), colors.HexColor('#C8E6C9')),
                    ('TEXTCOLOR',     (0, 0), (-1,  0), colors.HexColor('#1B5E20')),
                    ('ROWBACKGROUNDS',(0, 1), (-1, -2), [colors.white, colors.HexColor('#F1F8E9')]),
                    ('ALIGN',         (0, 0), ( 3, -1), 'CENTER'),
                    ('ALIGN',         (4, 0), (-1, -2), 'RIGHT'),
                    ('GRID',          (0, 0), (-1, -2), 0.5, colors.HexColor('#BDBDBD')),
                    ('LINEABOVE',     (-2,-1), (-1, -1), 1.5, colors.black),
                    ('TOPPADDING',    (0, 0), (-1, -1), 5),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                    ('LEFTPADDING',   (0, 0), (-1, -1), 4),
                    ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
                ])

            if sugarcane_transactions:
                left_content.append(Paragraph("SUGARCANE TRANSACTIONS", section_style))
                sug_hdr = [['Date', 'Slip', 'Vehicle', 'Contractor', 'Net Weight', 'Rate', 'Amount', 'Transport Rate', 'Transport Amt', 'Harvest Rate', 'Harvest Amt']]
                sug_rows = []
                total_net_wet = total_amount = total_transport = total_harvesting = 0
                
                max_rows = 10
                row_count = 0
                
                for t in sugarcane_transactions:
                    vehicle = hindi_cell(str(t[2])[:12] if t[2] else '', cell_style)
                    contractor = hindi_cell(str(t[3])[:12] if t[3] else '', cell_style)
                    date_str = t[0].strftime('%d/%m/%Y') if t[0] else ''
                    sug_rows.append([
                        date_str,
                        str(t[1])[:5] if t[1] else '',
                        vehicle,
                        contractor,
                        format_number(t[4]) if t[4] else '0.00',
                        format_number(t[5]) if t[5] else '0.00',
                        format_number(t[6]) if t[6] else '0.00',
                        format_number(t[7]) if len(t)>7 and t[7] else '0.00',
                        format_number(t[8]) if len(t)>8 and t[8] else '0.00',
                        format_number(t[9]) if len(t)>9 and t[9] else '0.00',
                        format_number(t[10]) if len(t)>10 and t[10] else '0.00',
                    ])
                    try:
                        total_net_wet += float(t[4] or 0)
                        total_amount += float(t[6] or 0)
                        total_transport += float(t[8] or 0) if len(t) > 8 else 0
                        total_harvesting += float(t[10] or 0) if len(t) > 10 else 0
                    except Exception: pass
                    row_count += 1
                    
                    if row_count >= max_rows or row_count == len(sugarcane_transactions):
                        display_rows = sug_rows.copy()
                        display_rows.append(['TOTAL:', '', '', '', format_number(total_net_wet), '', 
                                           format_number(total_amount), '', format_number(total_transport), '', format_number(total_harvesting)])
                        
                        tbl = Table(sug_hdr + display_rows, colWidths=None, repeatRows=1)
                        tbl.setStyle(make_table_style(10.5))
                        left_content.append(tbl)
                        left_content.append(Spacer(1, 8))
                        break

            if fertilizer_transactions:
                left_content.append(Paragraph("FERTILIZER TRANSACTIONS", section_style))
                fert_hdr = [['Date', 'Product', 'Qty', 'Price', 'Amount']]
                fert_rows = []
                for t in fertilizer_transactions[:8]:
                    product = hindi_cell(str(t[1])[:15] if t[1] else '', cell_style)
                    date_str = t[0].strftime('%d/%m/%Y') if t[0] else ''
                    fert_rows.append([
                        date_str,
                        product,
                        format_number(t[2]) if t[2] else '0.00',
                        format_currency(t[3]) if t[3] else 'Rs. 0.00',
                        format_currency(t[4]) if t[4] else 'Rs. 0.00',
                    ])
                fert_rows.append(['', '', '', 'Total:', format_currency(f_total)])
                
                tbl = Table(fert_hdr + fert_rows, colWidths=None)
                tbl.setStyle(make_table_style(10.5))
                left_content.append(tbl)
                left_content.append(Spacer(1, 8))

            if medicine_transactions:
                left_content.append(Paragraph("MEDICINE USES", section_style))
                med_hdr = [['Date', 'Medicine', 'Qty', 'Unit Qty', 'Unit', 'Price', 'Amount']]
                med_rows = []
                for t in medicine_transactions[:8]:
                    date_str = t[0].strftime('%d/%m/%Y') if t[0] else ''
                    med_rows.append([
                        date_str,
                        hindi_cell(str(t[1])[:18] if t[1] else '', cell_style),
                        format_number(t[2]) if t[2] else '0.00',
                        format_number(t[3]) if t[3] else '0.00',
                        str(t[4]) if t[4] else 'ml',
                        format_currency(t[5]) if t[5] else 'Rs. 0.00',
                        format_currency(t[6]) if t[6] else 'Rs. 0.00',
                    ])
                med_rows.append(['', '', '', '', '', 'Total:', format_currency(m_total)])
                
                tbl = Table(med_hdr + med_rows, colWidths=None)
                tbl.setStyle(make_table_style(10.5))
                left_content.append(tbl)

            right_content.append(Paragraph("FINANCIAL SUMMARY", section_style))
            
            summary_data = [
                ['Description', 'Amount'],
                ['Total Harvest Revenue', format_currency(s_amount)],
                ['Total Net Weight', f'{s_net_wet:,.2f} kg'],
                ['', ''],
                ['EXPENSES', ''],
                ['Transport Charges', format_currency(s_t_amt)],
                ['Fertilizer', format_currency(f_total)],
                ['Medicine', format_currency(m_total)],
                ['Total Expenses', format_currency(total_expenses)],
                ['', ''],
                ['Net Price', format_currency(net_price)],
                ['Quarter Share (1/4)', format_currency(quarter_share)],
                ['Half Harvest', format_currency(half_harvest)],
                ['', ''],
                ['FARMER FINAL SHARE', format_currency(farmer_share)],
            ]
            
            summary_tbl = Table(summary_data, colWidths=None)
            summary_tbl.setStyle(TableStyle([
                ('FONTNAME',      (0, 0), (-1, -1), HINDI_FONT),
                ('FONTSIZE',      (0, 0), (-1, -1), 12.5),
                ('BACKGROUND',    (0, 0), (-1,  0), colors.HexColor('#C8E6C9')),
                ('TEXTCOLOR',     (0, 0), (-1,  0), colors.HexColor('#1B5E20')),
                ('ROWBACKGROUNDS',(0, 1), (-1, -2), [colors.white, colors.HexColor('#F1F8E9')]),
                ('ALIGN',         (0, 0), ( 0, -1), 'LEFT'),
                ('ALIGN',         (1, 0), ( 1, -1), 'RIGHT'),
                ('GRID',          (0, 0), (-1, -1), 0.5, colors.HexColor('#BDBDBD')),
                ('BACKGROUND',    (0, 4), (-1,  4), colors.HexColor('#E0E0E0')),
                ('BACKGROUND',    (0, -1), (-1, -1), colors.HexColor('#C8E6C9')),
                ('FONTNAME',      (0, -1), (-1, -1), HINDI_FONT),
                ('FONTSIZE',      (0, -1), (-1, -1), 14.5),
                ('LINEABOVE',     (0, -1), (-1, -1), 2, colors.black),
                ('TOPPADDING',    (0, 0), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                ('LEFTPADDING',   (0, 0), (-1, -1), 12),
                ('RIGHTPADDING',  (0, 0), (-1, -1), 12),
            ]))
            right_content.append(summary_tbl)

            two_col = Table([[left_content, right_content]], colWidths=[left_width, right_width])
            two_col.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (1, 0), (1, 0), 12),
                ('RIGHTPADDING', (0, 0), (0, 0), 5),
            ]))
            story.append(two_col)

            doc.build(story)
            buffer.seek(0)

            safe_farmer = sanitize_filename(farmer_name)
            filename = f"{safe_farmer}.pdf"
            
            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
            
            flash(f'PDF Report saved successfully as: {filename}', 'success')
            return response

        except Exception as e:
            if conn: conn.close()
            traceback.print_exc()
            flash(f"Database error: {str(e)}", "error")
            return redirect(url_for('sugarcane_report'))

    except Exception as e:
        traceback.print_exc()
        flash(f"Error generating PDF: {str(e)}", "error")
        return redirect(url_for('sugarcane_report'))

# ================================================
# GET MEDICINE PRICE FROM PURCHASE
# ================================================

@app.route("/get_medicine_price")
def get_medicine_price():
    medicine_name = request.args.get('medicine_name', '')
    
    if not medicine_name:
        return jsonify({'price': None, 'error': 'Medicine name required'})
    
    conn = get_db_connection()
    if not conn:
        return jsonify({'price': None, 'error': 'Database connection failed'})
    
    try:
        cur = conn.cursor()
        cur.execute("""SELECT price FROM medicine_purchase 
                       WHERE m_name = %s 
                       ORDER BY p_date DESC, sl_no DESC 
                       LIMIT 1""", (medicine_name,))
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return jsonify({'price': float(result[0])})
        else:
            return jsonify({'price': None, 'error': 'Price not found'})
            
    except Exception as e:
        print(f"Error fetching price: {e}")
        return jsonify({'price': None, 'error': str(e)})

# ================================================
# GET MEDICINE PURCHASE DETAILS
# ================================================

@app.route("/get_medicine_purchase_details")
def get_medicine_purchase_details():
    medicine_name = request.args.get('medicine_name', '')
    
    if not medicine_name:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Medicine name required'})
    
    conn = get_db_connection()
    if not conn:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Database connection failed'})
    
    try:
        cur = conn.cursor()
        cur.execute("""SELECT price, unit_qty, unit FROM medicine_purchase 
                       WHERE m_name = %s 
                       ORDER BY p_date DESC, sl_no DESC 
                       LIMIT 1""", (medicine_name,))
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return jsonify({
                'price': float(result[0]),
                'unit_qty': float(result[1]),
                'unit': result[2]
            })
        else:
            return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Details not found'})
            
    except Exception as e:
        print(f"Error fetching purchase details: {e}")
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': str(e)})

# ================================================
# GET WEEDICIDE PURCHASE DETAILS
# ================================================

@app.route("/get_weedicide_purchase_details")
def get_weedicide_purchase_details():
    medicine_name = request.args.get('medicine_name', '')
    
    if not medicine_name:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Weedicide name required'})
    
    conn = get_db_connection()
    if not conn:
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Database connection failed'})
    
    try:
        cur = conn.cursor()
        cur.execute("""SELECT price, unit_qty, unit FROM weedicide_purchase 
                       WHERE m_name = %s 
                       ORDER BY p_date DESC, sl_no DESC 
                       LIMIT 1""", (medicine_name,))
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return jsonify({
                'price': float(result[0]),
                'unit_qty': float(result[1]),
                'unit': result[2]
            })
        else:
            return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': 'Details not found'})
            
    except Exception as e:
        print(f"Error fetching purchase details: {e}")
        return jsonify({'price': None, 'unit_qty': None, 'unit': None, 'error': str(e)})

# ================================================
# FORM PAGES
# ================================================

@app.route("/crop_form")
def crop_form():
    return render_template("crop_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/fertilizer_purchase_form")
def fertilizer_purchase_form():
    return render_template("fertilizer_purchase_form.html")

@app.route("/fertilizer_uses_form")
def fertilizer_uses_form():
    return render_template("fertilizer_uses_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/seed_form")
def seed_form():
    return render_template("seed_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/tractor_form")
def tractor_form():
    return render_template("tractor_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/threshar_form")
def threshar_form():
    return render_template("threshar_form.html", names=get_batayidars(), crops=get_crops())

@app.route("/tractor_daily_form")
def tractor_daily_form():
    reason_options = [
        ('बखरनी', 'बखरनी (Bakharani)'),
        ('प्लाऊ', 'प्लाऊ (Plough)'),
        ('ट्राली', 'ट्राली (Trolley)'),
        ('रोटरवेटर', 'रोटरवेटर (Rotavator)'),
        ('घारे', 'घारे (Ghare)')
    ]
    return render_template("tractor_daily_form.html", names=get_batayidars(), reason_options=reason_options)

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
                              (qty * unit_qty) as total_qty, price, amount, bill_path
                       FROM medicine_purchase 
                       ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close()
        conn.close()
        return render_template("medicine_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/medicine_uses_form")
def medicine_uses_form():
    medicine_names = get_medicine_names_from_purchase()
    return render_template("medicine_uses_form.html", 
                          names=get_batayidars(), 
                          crops=get_crops(),
                          medicine_names=medicine_names)

@app.route("/weedicide_uses_form")
def weedicide_uses_form():
    weedicide_names = get_weedicide_names_from_purchase()
    return render_template("weedicide_uses_form.html", 
                          names=get_batayidars(), 
                          crops=get_crops(),
                          weedicide_names=weedicide_names)

@app.route("/sugarcane_form")
def sugarcane_form():
    return render_template("sugarcane_form.html", names=get_batayidars())

@app.route("/sugarcane_transport_form")
def sugarcane_transport_form():
    return render_template("sugarcane_transport_form.html")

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
                       FROM weedicide_purchase 
                       ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close()
        conn.close()
        return render_template("weedicide_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

# ================================================
# SOLD CROP FORM
# ================================================

@app.route("/sold_crop_form")
def sold_crop_form():
    crops = get_crops_from_database()
    return render_template("sold_crop_form.html", crops=crops)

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
        
        if not idate:
            flash('Date is required', 'error')
            return redirect(url_for('sold_crop_form'))
        if not crop:
            flash('Crop name is required', 'error')
            return redirect(url_for('sold_crop_form'))
        if not qty_quintal or float(qty_quintal) <= 0:
            flash('Valid quantity is required', 'error')
            return redirect(url_for('sold_crop_form'))
        if not amount or float(amount) <= 0:
            flash('Valid amount is required', 'error')
            return redirect(url_for('sold_crop_form'))
        
        cur.execute("""INSERT INTO sold_crop (idate, crop, qty_quintal, amount) 
                       VALUES (%s, %s, %s, %s)""",
                    (idate, crop, float(qty_quintal), float(amount)))
        conn.commit()
        flash('Sold crop record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Sold crop error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('sold_crop_form'))

# ================================================
# LABOUR PAYMENT FORM
# ================================================

@app.route("/labour_payment_form")
def labour_payment_form():
    farmers = get_farmers_from_database()
    return render_template("labour_payment_form.html", farmers=farmers)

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
        
        if not i_date:
            flash('Date is required', 'error')
            return redirect(url_for('labour_payment_form'))
        if not i_name:
            flash('Labour name is required', 'error')
            return redirect(url_for('labour_payment_form'))
        if not amount or float(amount) <= 0:
            flash('Valid amount is required', 'error')
            return redirect(url_for('labour_payment_form'))
        if not reasion:
            flash('Reason is required', 'error')
            return redirect(url_for('labour_payment_form'))
        
        cur.execute("""INSERT INTO labour_payment (i_date, i_name, amount, reasion) 
                       VALUES (%s, %s, %s, %s)""",
                    (i_date, i_name, float(amount), reasion))
        conn.commit()
        flash('Labour payment record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Labour payment error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('labour_payment_form'))

# ================================================
# LABOUR PAYMENT REPORT
# ================================================

@app.route("/labour_payment_report")
def labour_payment_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    
    try:
        cur = conn.cursor()
        
        # Get filter parameters
        from_date = request.args.get('from_date', '')
        to_date = request.args.get('to_date', '')
        labour_name = request.args.get('labour_name', '')
        reason = request.args.get('reason', '')
        
        # Get distinct labour names from labour_payment table for dropdown
        cur.execute("SELECT DISTINCT i_name FROM labour_payment ORDER BY i_name")
        labour_names = [row[0] for row in cur.fetchall()]
        
        # Get distinct reasons from labour_payment table for dropdown
        cur.execute("SELECT DISTINCT reasion FROM labour_payment ORDER BY reasion")
        reasons = [row[0] for row in cur.fetchall()]
        
        # Build query with filters
        query = """SELECT sl_no, i_date, i_name, amount, reasion 
                   FROM labour_payment 
                   WHERE 1=1"""
        params = []
        
        if from_date:
            query += " AND i_date >= %s"
            params.append(from_date)
        if to_date:
            query += " AND i_date <= %s"
            params.append(to_date)
        if labour_name:
            query += " AND i_name = %s"
            params.append(labour_name)
        if reason:
            query += " AND reasion = %s"
            params.append(reason)
        
        query += " ORDER BY i_date DESC, sl_no DESC"
        
        cur.execute(query, params)
        payments = cur.fetchall()
        
        # Get summary statistics
        cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), AVG(amount) FROM labour_payment")
        stats = cur.fetchone()
        total_payments = stats[0] if stats else 0
        total_amount = stats[1] if stats else 0
        avg_amount = stats[2] if stats else 0
        
        # Get unique labourers count
        cur.execute("SELECT COUNT(DISTINCT i_name) FROM labour_payment")
        unique_labour = cur.fetchone()[0] or 0
        
        cur.close()
        conn.close()
        
        return render_template(
            "labour_payment_report.html",
            payments=payments,
            total_payments=total_payments,
            total_amount=total_amount,
            avg_amount=avg_amount,
            unique_labour=unique_labour,
            labour_names=labour_names,
            reasons=reasons
        )
        
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

# ================================================
# EXPENSES FORM
# ================================================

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
        
        if not idate:
            flash('Date is required', 'error')
            return redirect(url_for('expenses_form'))
        if not amount or float(amount) <= 0:
            flash('Valid amount is required', 'error')
            return redirect(url_for('expenses_form'))
        if not reasion:
            flash('Reason is required', 'error')
            return redirect(url_for('expenses_form'))
        
        cur.execute("""INSERT INTO expenses (idate, amount, reasion) 
                       VALUES (%s, %s, %s)""",
                    (idate, float(amount), reasion))
        conn.commit()
        flash('Expense record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Expenses error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('expenses_form'))

# ================================================
# EXPENSES REPORT
# ================================================

@app.route("/expenses_report")
def expenses_report():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    
    try:
        cur = conn.cursor()
        
        # Get filter parameters
        from_date = request.args.get('from_date', '')
        to_date = request.args.get('to_date', '')
        reason = request.args.get('reason', '')
        
        # Get distinct reasons from expenses table for dropdown
        cur.execute("SELECT DISTINCT reasion FROM expenses ORDER BY reasion")
        reasons = [row[0] for row in cur.fetchall()]
        
        # Build query with filters
        query = """SELECT sl_no, idate, amount, reasion 
                   FROM expenses 
                   WHERE 1=1"""
        params = []
        
        if from_date:
            query += " AND idate >= %s"
            params.append(from_date)
        if to_date:
            query += " AND idate <= %s"
            params.append(to_date)
        if reason:
            query += " AND reasion = %s"
            params.append(reason)
        
        query += " ORDER BY idate DESC, sl_no DESC"
        
        cur.execute(query, params)
        expenses = cur.fetchall()
        
        # Get summary statistics
        cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0), AVG(amount) FROM expenses")
        stats = cur.fetchone()
        total_expenses = stats[0] if stats else 0
        total_amount = stats[1] if stats else 0
        avg_amount = stats[2] if stats else 0
        
        cur.close()
        conn.close()
        
        return render_template(
            "expenses_report.html",
            expenses=expenses,
            total_expenses=total_expenses,
            total_amount=total_amount,
            avg_amount=avg_amount,
            reasons=reasons
        )
        
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

# ================================================
# INSERT ROUTES
# ================================================

@app.route("/insert/crop_production", methods=["POST"])
def insert_crop_production():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('crop_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO crop_production (name_batayidar, crop, qty_kg) VALUES (%s, %s, %s)",
                    (request.form['name_batayidar'], request.form['crop'], request.form['qty_kg']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('crop_form'))

@app.route("/insert/fertilizer_purchase", methods=["POST"])
def insert_fertilizer_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_purchase_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO fertilizer_purchase (i_date, permit_no, product_name, qty, rate) VALUES (%s,%s,%s,%s,%s)",
                    (request.form['i_date'], request.form['permit_no'], request.form['product_name'],
                     request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('fertilizer_purchase_form'))

@app.route("/insert/fertilizer_uses", methods=["POST"])
def insert_fertilizer_uses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_uses_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO fertilizer_uses (i_date, name_batayidar, crop, product_name, qty, price) VALUES (%s,%s,%s,%s,%s,%s)",
                    (request.form['i_date'], request.form['name_batayidar'], request.form['crop'],
                     request.form['product_name'], request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('fertilizer_uses_form'))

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

@app.route("/insert/daily_tractor", methods=["POST"])
def insert_tractor_daily():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_daily_form'))
    cur = conn.cursor()
    try:
        try:
            cur.execute("ALTER TABLE daily_tractor ADD COLUMN IF NOT EXISTS phone VARCHAR(15)")
            conn.commit()
        except Exception:
            pass
        
        phone = request.form.get('phone', '').strip()
        reason = request.form.get('reason', '').strip()
        
        cur.execute("""INSERT INTO daily_tractor (s_date, iname, start_time, stop_time, rate, advance_amount, reason, phone) 
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (request.form['s_date'], request.form['iname'], request.form['start_time'],
                     request.form['stop_time'], request.form['rate'],
                     request.form['advance_amount'], reason, phone))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('tractor_daily_form'))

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
                file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
                file.save(file_path)
                bill_path = f"/static/uploads/bills/{unique_filename}"
                print(f"Bill uploaded: {bill_path}")
            elif file and file.filename != '':
                flash('Invalid file format. Supported: PDF, JPG, JPEG, PNG', 'error')
                return redirect(url_for('medicine_purchase_form'))
        
        medicine_names = []
        for key in request.form.keys():
            if key.startswith('m_name_'):
                medicine_names.append(key)
        
        if not medicine_names:
            flash('Please add at least one medicine', 'error')
            return redirect(url_for('medicine_purchase_form'))
        
        inserted = 0
        for name_key in medicine_names:
            num = name_key.split('_')[-1]
            
            m_name = request.form.get(f'm_name_{num}', '').strip()
            qty = request.form.get(f'qty_{num}', '').strip()
            unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
            unit = request.form.get(f'unit_{num}', 'ml')
            price = request.form.get(f'price_{num}', '').strip()
            
            if not m_name:
                flash(f'Medicine name is required for entry #{num}', 'error')
                return redirect(url_for('medicine_purchase_form'))
            if not qty or float(qty) <= 0:
                flash(f'Valid quantity is required for entry #{num}', 'error')
                return redirect(url_for('medicine_purchase_form'))
            if not unit_qty or float(unit_qty) <= 0:
                flash(f'Valid unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('medicine_purchase_form'))
            if not price or float(price) <= 0:
                flash(f'Valid price is required for entry #{num}', 'error')
                return redirect(url_for('medicine_purchase_form'))
            
            try:
                qty_val = float(qty)
                unit_qty_val = float(unit_qty)
                price_val = float(price)
            except ValueError:
                flash(f'Invalid numeric value for entry #{num}', 'error')
                return redirect(url_for('medicine_purchase_form'))
            
            cur.execute("""INSERT INTO medicine_purchase 
                           (p_date, m_name, qty, unit_qty, unit, price, bill_path) 
                           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                        (p_date, m_name, qty_val, unit_qty_val, unit, price_val, bill_path))
            inserted += 1
        
        conn.commit()
        
        if bill_path:
            flash(f'{inserted} medicine purchase record(s) saved successfully! Bill uploaded.', 'success')
        else:
            flash(f'{inserted} medicine purchase record(s) saved successfully!', 'success')
        
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Medicine purchase error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('medicine_purchase_form'))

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
        
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('medicine_uses_form'))
        if not name_batayidar:
            flash('Farmer name is required', 'error')
            return redirect(url_for('medicine_uses_form'))
        if not crop:
            flash('Crop is required', 'error')
            return redirect(url_for('medicine_uses_form'))
        
        medicine_names = []
        for key in request.form.keys():
            if key.startswith('medicine_name_'):
                medicine_names.append(key)
        
        if not medicine_names:
            flash('Please add at least one medicine', 'error')
            return redirect(url_for('medicine_uses_form'))
        
        inserted = 0
        for name_key in medicine_names:
            num = name_key.split('_')[-1]
            
            medicine_name = request.form.get(f'medicine_name_{num}', '').strip()
            qty = request.form.get(f'qty_{num}', '').strip()
            unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
            unit = request.form.get(f'unit_{num}', 'ml')
            purchase_price = request.form.get(f'purchase_price_{num}', '').strip()
            purchase_unit_qty = request.form.get(f'purchase_unit_qty_{num}', '').strip()
            
            if not medicine_name:
                flash(f'Medicine name is required for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            if not qty or float(qty) <= 0:
                flash(f'Valid quantity is required for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            if not unit_qty or float(unit_qty) <= 0:
                flash(f'Valid unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            if not purchase_price or float(purchase_price) <= 0:
                flash(f'Valid purchase price is required for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            if not purchase_unit_qty or float(purchase_unit_qty) <= 0:
                flash(f'Valid purchase unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            
            try:
                qty_val = float(qty)
                unit_qty_val = float(unit_qty)
                purchase_price_val = float(purchase_price)
                purchase_unit_qty_val = float(purchase_unit_qty)
            except ValueError:
                flash(f'Invalid numeric value for entry #{num}', 'error')
                return redirect(url_for('medicine_uses_form'))
            
            total_qty_used = qty_val * unit_qty_val
            price_per_unit = purchase_price_val / purchase_unit_qty_val
            amount = total_qty_used * price_per_unit
            
            cur.execute("""INSERT INTO medicine_uses 
                           (p_date, name_batayidar, crop, medicine_name, qty, unit_qty, unit, price, amount) 
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (p_date, name_batayidar, crop, medicine_name, qty_val, unit_qty_val, unit, purchase_price_val, amount))
            inserted += 1
        
        conn.commit()
        flash(f'{inserted} medicine record(s) saved successfully!', 'success')
        
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Medicine uses error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('medicine_uses_form'))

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
        
        medicine_names = []
        for key in request.form.keys():
            if key.startswith('m_name_'):
                medicine_names.append(key)
        
        if not medicine_names:
            flash('Please add at least one weedicide', 'error')
            return redirect(url_for('weedicide_purchase_form'))
        
        inserted = 0
        for name_key in medicine_names:
            num = name_key.split('_')[-1]
            
            m_name = request.form.get(f'm_name_{num}', '').strip()
            qty = request.form.get(f'qty_{num}', '').strip()
            unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
            unit = request.form.get(f'unit_{num}', 'ml')
            price = request.form.get(f'price_{num}', '').strip()
            
            if not m_name:
                flash(f'Weedicide name is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_purchase_form'))
            if not qty or float(qty) <= 0:
                flash(f'Valid quantity is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_purchase_form'))
            if not unit_qty or float(unit_qty) <= 0:
                flash(f'Valid unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_purchase_form'))
            if not price or float(price) <= 0:
                flash(f'Valid price is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_purchase_form'))
            
            try:
                qty_val = float(qty)
                unit_qty_val = float(unit_qty)
                price_val = float(price)
            except ValueError:
                flash(f'Invalid numeric value for entry #{num}', 'error')
                return redirect(url_for('weedicide_purchase_form'))
            
            cur.execute("""INSERT INTO weedicide_purchase 
                           (p_date, m_name, qty, unit_qty, unit, price) 
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        (p_date, m_name, qty_val, unit_qty_val, unit, price_val))
            inserted += 1
        
        conn.commit()
        flash(f'{inserted} weedicide purchase record(s) saved successfully!', 'success')
        
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Weedicide purchase error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('weedicide_purchase_form'))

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
        
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('weedicide_uses_form'))
        if not name_batayidar:
            flash('Farmer name is required', 'error')
            return redirect(url_for('weedicide_uses_form'))
        if not crop:
            flash('Crop is required', 'error')
            return redirect(url_for('weedicide_uses_form'))
        
        medicine_names = []
        for key in request.form.keys():
            if key.startswith('medicine_name_'):
                medicine_names.append(key)
        
        if not medicine_names:
            flash('Please add at least one weedicide', 'error')
            return redirect(url_for('weedicide_uses_form'))
        
        inserted = 0
        for name_key in medicine_names:
            num = name_key.split('_')[-1]
            
            medicine_name = request.form.get(f'medicine_name_{num}', '').strip()
            qty = request.form.get(f'qty_{num}', '').strip()
            unit_qty = request.form.get(f'unit_qty_{num}', '').strip()
            unit = request.form.get(f'unit_{num}', 'ml')
            purchase_price = request.form.get(f'purchase_price_{num}', '').strip()
            purchase_unit_qty = request.form.get(f'purchase_unit_qty_{num}', '').strip()
            
            if not medicine_name:
                flash(f'Weedicide name is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            if not qty or float(qty) <= 0:
                flash(f'Valid quantity is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            if not unit_qty or float(unit_qty) <= 0:
                flash(f'Valid unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            if not purchase_price or float(purchase_price) <= 0:
                flash(f'Valid purchase price is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            if not purchase_unit_qty or float(purchase_unit_qty) <= 0:
                flash(f'Valid purchase unit quantity is required for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            
            try:
                qty_val = float(qty)
                unit_qty_val = float(unit_qty)
                purchase_price_val = float(purchase_price)
                purchase_unit_qty_val = float(purchase_unit_qty)
            except ValueError:
                flash(f'Invalid numeric value for entry #{num}', 'error')
                return redirect(url_for('weedicide_uses_form'))
            
            total_qty_used = qty_val * unit_qty_val
            price_per_unit = purchase_price_val / purchase_unit_qty_val
            amount = total_qty_used * price_per_unit
            
            cur.execute("""INSERT INTO weedicide_uses 
                           (p_date, name_batayidar, crop, medicine_name, qty, unit_qty, unit, price, amount) 
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (p_date, name_batayidar, crop, medicine_name, qty_val, unit_qty_val, unit, purchase_price_val, amount))
            inserted += 1
        
        conn.commit()
        flash(f'{inserted} weedicide record(s) saved successfully!', 'success')
        
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
        logger.error(f"Weedicide uses error: {e}")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('weedicide_uses_form'))

@app.route("/insert/sugarcane_n", methods=["POST"])
def insert_sugarcane_n():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_form'))
    cur = conn.cursor()
    try:
        cur.execute("""INSERT INTO sugarcane_n
                       (s_date, slipno, vehicle, contractor, net_wet, rate,
                        transport_charge, harvesting_charge, name_batayidar, reasion)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (request.form['s_date'], request.form['slipno'],
                     request.form['vehicle'], request.form['contractor'],
                     request.form['net_wet'], request.form['rate'],
                     request.form['transport_charge'], request.form['harvesting_charge'],
                     request.form['name_batayidar'], request.form.get('reasion', '')))
        conn.commit()
        flash('Sugarcane record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_form'))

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
        flash('Transport record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_transport_form'))

# ================================================
# HEALTH CHECK
# ================================================

@app.route("/health")
def health_check():
    return jsonify({
        'status': 'healthy',
        'database_connected': check_db_connection(),
        'hindi_font': HINDI_FONT,
        'timestamp': datetime.now().isoformat()
    })

# ================================================
# APPLICATION ENTRY POINT
# ================================================

if __name__ == "__main__":
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        try:
            cur.execute("ALTER TABLE daily_tractor ADD COLUMN IF NOT EXISTS phone VARCHAR(15)")
            conn.commit()
            print("✓ Phone column verified")
        except Exception as e:
            print(f"Note: {e}")
        finally:
            cur.close()
            conn.close()
    
    if not os.path.exists(UPLOAD_FOLDER):
        os.makedirs(UPLOAD_FOLDER)
        print(f"✓ Created upload folder: {UPLOAD_FOLDER}")
    
    print("=" * 70)
    print("🌾 AGRICULTURE MANAGEMENT SYSTEM")
    print("=" * 70)
    print(f"\n🔤 Hindi Font : {HINDI_FONT}")
    print("\n📊 REPORTS:")
    print("   http://localhost:5000/crop_report       - Crop Report")
    print("   http://localhost:5000/sugarcane_report  - Sugarcane Report")
    print("   http://localhost:5000/labour_payment_report - Labour Payment Report")
    print("   http://localhost:5000/expenses_report   - Expenses Report")
    print("\n📋 DATA ENTRY FORMS:")
    print("   http://localhost:5000/tractor_form      - Tractor Entry")
    print("   http://localhost:5000/threshar_form     - Thresher Entry")
    print("   http://localhost:5000/fertilizer_uses_form - Fertilizer Entry")
    print("   http://localhost:5000/seed_form         - Seed Entry")
    print("   http://localhost:5000/crop_form         - Crop Production Entry")
    print("   http://localhost:5000/medicine_uses_form - Medicine Uses Entry")
    print("   http://localhost:5000/medicine_purchase_form - Medicine Purchase Entry")
    print("   http://localhost:5000/medicine_purchase_list - Medicine Purchase List")
    print("   http://localhost:5000/weedicide_uses_form - Weedicide Uses Entry")
    print("   http://localhost:5000/weedicide_purchase_form - Weedicide Purchase Entry")
    print("   http://localhost:5000/weedicide_purchase_list - Weedicide Purchase List")
    print("   http://localhost:5000/sugarcane_form    - Sugarcane Entry")
    print("   http://localhost:5000/tractor_daily_form - Daily Tractor Entry")
    print("   http://localhost:5000/fertilizer_purchase_form - Fertilizer Purchase")
    print("   http://localhost:5000/sugarcane_transport_form - Sugarcane Transport")
    print("   http://localhost:5000/sold_crop_form    - Sold Crop Entry")
    print("   http://localhost:5000/labour_payment_form - Labour Payment Entry")
    print("   http://localhost:5000/expenses_form     - Expenses Entry")
    print("\n" + "=" * 70)
    print("🚀 Server running at: http://localhost:5000")
    print("=" * 70)
    app.run(debug=True, port=5000, host="0.0.0.0")