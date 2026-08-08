from flask import Flask, render_template, request, make_response, flash, jsonify, redirect, url_for
import psycopg2
from io import BytesIO
from datetime import datetime
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors
import traceback
import logging
import re
import os
import urllib.parse
from flask_cors import CORS

app = Flask(__name__)

# ================================================
# CONFIGURATION
# ================================================

app.secret_key = os.environ.get("SECRET_KEY", "agriculture-secret-key-2024")
app.config['SECRET_KEY'] = 'your-secret-key-here-2024'

# Configure CORS
CORS(app, origins=["http://localhost:5000", "http://127.0.0.1:5000"], supports_credentials=True)

# Configure logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# Database configuration
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "database": os.environ.get("DB_NAME", "agriclture"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", "nkb@207119"),
    "port": os.environ.get("DB_PORT", "5432")
}

# Ensure templates folder exists
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
if not os.path.exists(TEMPLATES_DIR):
    os.makedirs(TEMPLATES_DIR)

# ================================================
# DATABASE CONNECTION
# ================================================

def get_db_connection():
    """Establish and return database connection"""
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.autocommit = True
        return conn
    except Exception as e:
        logger.error(f"Database connection error: {e}")
        return None

def check_db_connection():
    """Check database connection status"""
    try:
        conn = get_db_connection()
        if conn:
            conn.close()
            return True
        return False
    except Exception as e:
        return False

# ================================================
# FORMATTING FUNCTIONS
# ================================================

def format_currency(value):
    """Format numeric value as currency"""
    try:
        if value is None:
            return "Rs. 0.00"
        return f"Rs. {float(value):,.2f}"
    except (ValueError, TypeError):
        return "Rs. 0.00"

def format_number(value):
    """Format numeric value"""
    try:
        if value is None:
            return "0.00"
        return f"{float(value):,.2f}"
    except (ValueError, TypeError):
        return "0.00"

def format_time_short(value):
    """Format time value to HH:MM"""
    try:
        if value is None:
            return ""
        if isinstance(value, str):
            if ':' in value:
                parts = value.split(':')
                if len(parts) >= 2:
                    return f"{parts[0].zfill(2)}:{parts[1].zfill(2)}"
        return str(value) if value else ""
    except Exception:
        return str(value) if value else ""

def calculate_duration_hours(start_time, stop_time):
    """Calculate duration in decimal hours"""
    try:
        if not start_time or not stop_time:
            return 0.0
        start_parts = str(start_time).split(':')
        stop_parts = str(stop_time).split(':')
        start_minutes = int(start_parts[0]) * 60 + int(start_parts[1])
        stop_minutes = int(stop_parts[0]) * 60 + int(stop_parts[1])
        diff = stop_minutes - start_minutes
        if diff < 0:
            diff += 24 * 60
        return round(diff / 60, 2)
    except Exception:
        return 0.0

def sanitize_filename(text):
    """Sanitize filename"""
    text = re.sub(r'[^\x00-\x7F]+', '_', text)
    text = re.sub(r'[\\/*?:"<>|]', "_", text)
    text = text.replace(' ', '_')
    return text

# ================================================
# CONTEXT PROCESSOR
# ================================================

@app.context_processor
def inject_template_variables():
    """Inject variables into all templates"""
    return {
        'datetime': datetime,
        'db_connected': check_db_connection(),
        'now': datetime.now,
        'current_year': datetime.now().year,
        'format_currency': format_currency,
        'format_number': format_number,
    }

# ================================================
# HELPER FUNCTIONS
# ================================================

def get_batayidars():
    """Fetch batayidar names"""
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
        names = [row[0] for row in cur.fetchall()]
        return names
    except Exception as e:
        print(f"ERROR in get_batayidars: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def get_crops():
    """Fetch crop names"""
    conn = get_db_connection()
    if not conn:
        return []
    cur = conn.cursor()
    try:
        cur.execute("SELECT crop FROM crop ORDER BY crop")
        crops = [row[0] for row in cur.fetchall()]
        return crops
    except Exception as e:
        print(f"Error fetching crops: {e}")
        return []
    finally:
        cur.close()
        conn.close()

def get_farmers_from_database():
    """Get farmers from database"""
    conn = get_db_connection()
    if not conn:
        return []
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT name_batayidar FROM tractor WHERE name_batayidar IS NOT NULL UNION SELECT DISTINCT name_batayidar FROM threshar UNION SELECT DISTINCT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
        farmers = [row[0] for row in cur.fetchall()]
        return farmers if farmers else []
    except Exception as e:
        logger.error(f"Error getting farmers: {e}")
        return []
    finally:
        if conn:
            conn.close()

def get_crops_from_database():
    """Get crops from database"""
    conn = get_db_connection()
    if not conn:
        return []
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT crop FROM tractor WHERE crop IS NOT NULL UNION SELECT DISTINCT crop FROM threshar UNION SELECT DISTINCT crop FROM crop ORDER BY crop")
        crops = [row[0] for row in cur.fetchall()]
        return crops if crops else []
    except Exception as e:
        logger.error(f"Error getting crops: {e}")
        return []
    finally:
        if conn:
            conn.close()

def calculate_seed_return(crop_name, seed_qty):
    """Calculate seed return based on crop"""
    try:
        if not seed_qty:
            return 0
        crop_name_str = str(crop_name).lower()
        if 'wheat' in crop_name_str:
            return float(seed_qty) * 1.5
        elif 'chana' in crop_name_str:
            return float(seed_qty) * 1.5
        elif 'paddy' in crop_name_str:
            return float(seed_qty) * 2
        elif 'moong' in crop_name_str:
            return float(seed_qty) * 2
        else:
            return float(seed_qty)
    except:
        return float(seed_qty) if seed_qty else 0

def calculate_koota(crop_name, seed_qty):
    """Calculate koota based on crop"""
    try:
        if not seed_qty:
            return 0
        crop_name_str = str(crop_name).lower()
        if 'wheat' in crop_name_str:
            return float(seed_qty)
        elif 'chana' in crop_name_str:
            return float(seed_qty) / 2
        else:
            return 0
    except:
        return 0

# ================================================
# HOME PAGE
# ================================================

@app.route("/")
def home():
    return render_template("home.html")

# ================================================
# CROP REPORT FORM PAGE
# ================================================

@app.route("/crop_report", methods=["GET", "POST"])
def crop_report():
    """Crop report page"""
    try:
        farmers = get_farmers_from_database()
        crops = get_crops_from_database()
        
        selected_farmer = request.form.get("farmer", "")
        selected_crop = request.form.get("crop", "")
        
        # Initialize totals
        t_total = th_total = f_total = m_total = w_total = s_total = cp_total = 0.0
        s_total_return = 0.0
        k_total = 0.0
        
        tractor_transactions = []
        threshar_transactions = []
        fertilizer_transactions = []
        medicine_transactions = []
        weedicide_transactions = []
        
        both_selected = selected_farmer and selected_crop
        
        if both_selected:
            conn = get_db_connection()
            if conn:
                try:
                    cur = conn.cursor()
                    
                    # Get tractor data
                    try:
                        cur.execute("""
                            SELECT sdate, start_time, stop_time, rate, amount, reason
                            FROM tractor WHERE name_batayidar = %s AND crop = %s
                            ORDER BY sdate
                        """, (selected_farmer, selected_crop))
                        tractor_transactions = cur.fetchall()
                        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM tractor WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        t_total = float(cur.fetchone()[0] or 0)
                    except Exception as e:
                        print(f"Tractor error: {e}")
                    
                    # Get threshar data
                    try:
                        cur.execute("""
                            SELECT sdate, start_time, stop_time, rate, amount, reason
                            FROM threshar WHERE name_batayidar = %s AND crop = %s
                            ORDER BY sdate
                        """, (selected_farmer, selected_crop))
                        threshar_transactions = cur.fetchall()
                        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM threshar WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        th_total = float(cur.fetchone()[0] or 0)
                    except Exception as e:
                        print(f"Threshar error: {e}")
                    
                    # Get fertilizer data
                    try:
                        cur.execute("""
                            SELECT i_date, product_name, qty, price, amount
                            FROM fertilizer_uses WHERE name_batayidar = %s AND crop = %s
                            ORDER BY i_date
                        """, (selected_farmer, selected_crop))
                        fertilizer_transactions = cur.fetchall()
                        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM fertilizer_uses WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        f_total = float(cur.fetchone()[0] or 0)
                    except Exception as e:
                        print(f"Fertilizer error: {e}")
                    
                    # Get medicine data
                    try:
                        cur.execute("""
                            SELECT p_date, medicine_name, qty, price, amount
                            FROM medicine_uses WHERE name_batayidar = %s AND crop = %s
                            ORDER BY p_date
                        """, (selected_farmer, selected_crop))
                        medicine_transactions = cur.fetchall()
                        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM medicine_uses WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        m_total = float(cur.fetchone()[0] or 0)
                    except Exception as e:
                        print(f"Medicine error: {e}")
                    
                    # Get weedicide data
                    try:
                        cur.execute("""
                            SELECT i_date, medicine_name, qty, price, amount
                            FROM weedicide_uses WHERE name_batayidar = %s AND crop = %s
                            ORDER BY i_date
                        """, (selected_farmer, selected_crop))
                        weedicide_transactions = cur.fetchall()
                        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM weedicide_uses WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        w_total = float(cur.fetchone()[0] or 0)
                    except Exception as e:
                        print(f"Weedicide error: {e}")
                    
                    # Get seed data
                    try:
                        cur.execute("SELECT crop, qty FROM seed WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        for row in cur.fetchall():
                            if row[1]:
                                s_total += float(row[1])
                                s_total_return += calculate_seed_return(row[0], row[1])
                                k_total += calculate_koota(row[0], row[1])
                    except Exception as e:
                        print(f"Seed error: {e}")
                    
                    # Get crop production data
                    try:
                        cur.execute("SELECT qty_kg FROM crop_production WHERE name_batayidar = %s AND crop = %s",
                                   (selected_farmer, selected_crop))
                        for row in cur.fetchall():
                            if row[0]:
                                cp_total += float(row[0])
                    except Exception as e:
                        print(f"Crop production error: {e}")
                    
                    cur.close()
                except Exception as e:
                    logger.error(f"Data fetch error: {e}")
                finally:
                    conn.close()
        
        net_production = cp_total - s_total_return - k_total
        
        return render_template(
            "crop_report.html",
            farmers=farmers,
            crops=crops,
            selected_farmer=selected_farmer,
            selected_crop=selected_crop,
            t_total=t_total,
            th_total=th_total,
            f_total=f_total,
            m_total=m_total,
            w_total=w_total,
            s_total=s_total,
            s_total_return=s_total_return,
            k_total=k_total,
            cp_total=cp_total,
            net_production=net_production,
            tractor_transactions=tractor_transactions,
            threshar_transactions=threshar_transactions,
            fertilizer_transactions=fertilizer_transactions,
            medicine_transactions=medicine_transactions,
            weedicide_transactions=weedicide_transactions,
            both_selected=both_selected,
            len=len
        )
    except Exception as e:
        logger.error(f"Report error: {e}")
        flash(f"Error: {str(e)}", "error")
        return render_template("crop_report.html", farmers=[], crops=[], both_selected=False)

# ================================================
# CROP REPORT PDF DOWNLOAD
# ================================================

@app.route("/download-crop-pdf", methods=["GET"])
def download_crop_pdf():
    """Download crop report PDF"""
    try:
        farmer_name = request.args.get('farmer', '')
        crop_name = request.args.get('crop', '')
        
        print(f"=== DOWNLOADING CROP PDF FOR: {farmer_name} - {crop_name} ===")
        
        if not farmer_name or not crop_name:
            flash("Please select both farmer and crop", "warning")
            return redirect(url_for('crop_report'))
        
        # Fetch data from database
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('crop_report'))
        
        try:
            cur = conn.cursor()
            
            # Get tractor data
            cur.execute("""
                SELECT sdate, start_time, stop_time, rate, amount, reason
                FROM tractor WHERE name_batayidar = %s AND crop = %s
                ORDER BY sdate
            """, (farmer_name, crop_name))
            tractor_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM tractor WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            t_total = float(cur.fetchone()[0] or 0)
            
            # Get threshar data
            cur.execute("""
                SELECT sdate, start_time, stop_time, rate, amount, reason
                FROM threshar WHERE name_batayidar = %s AND crop = %s
                ORDER BY sdate
            """, (farmer_name, crop_name))
            threshar_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM threshar WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            th_total = float(cur.fetchone()[0] or 0)
            
            # Get fertilizer data
            cur.execute("""
                SELECT i_date, product_name, qty, price, amount
                FROM fertilizer_uses WHERE name_batayidar = %s AND crop = %s
                ORDER BY i_date
            """, (farmer_name, crop_name))
            fertilizer_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM fertilizer_uses WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            f_total = float(cur.fetchone()[0] or 0)
            
            # Get medicine data
            cur.execute("""
                SELECT p_date, medicine_name, qty, price, amount
                FROM medicine_uses WHERE name_batayidar = %s AND crop = %s
                ORDER BY p_date
            """, (farmer_name, crop_name))
            medicine_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM medicine_uses WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            m_total = float(cur.fetchone()[0] or 0)
            
            # Get weedicide data
            cur.execute("""
                SELECT i_date, medicine_name, qty, price, amount
                FROM weedicide_uses WHERE name_batayidar = %s AND crop = %s
                ORDER BY i_date
            """, (farmer_name, crop_name))
            weedicide_data = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM weedicide_uses WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            w_total = float(cur.fetchone()[0] or 0)
            
            # Get seed data
            cur.execute("SELECT crop, qty FROM seed WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            seed_rows = cur.fetchall()
            s_total = 0
            s_total_return = 0
            k_total = 0
            for row in seed_rows:
                if row[1]:
                    s_total += float(row[1])
                    s_total_return += calculate_seed_return(row[0], row[1])
                    k_total += calculate_koota(row[0], row[1])
            
            # Get crop production data
            cur.execute("SELECT qty_kg FROM crop_production WHERE name_batayidar = %s AND crop = %s",
                       (farmer_name, crop_name))
            cp_total = 0
            for row in cur.fetchall():
                if row[0]:
                    cp_total += float(row[0])
            
            cur.close()
            conn.close()
            
            net_production = cp_total - s_total_return - k_total
            farmer_part = net_production / 3
            company_part = net_production - farmer_part
            total_expenses = t_total + f_total + m_total + w_total + th_total
            expenses1 = t_total + w_total
            expenses2 = (f_total / 3) + (th_total / 3)
            taken_from_farmer = expenses1 + expenses2
            
            # Create PDF
            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), 
                                   rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
            story = []
            styles = getSampleStyleSheet()
            
            # Custom styles
            title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=14, 
                                        spaceAfter=20, alignment=1)
            section_style = ParagraphStyle('Section', parent=styles['Heading2'], fontSize=11, 
                                          spaceAfter=8, spaceBefore=12, textColor=colors.HexColor('#2E7D32'))
            normal_style = ParagraphStyle('Normal', parent=styles['Normal'], fontSize=8, leading=10)
            
            # Title
            story.append(Paragraph(f"Crop Report: {farmer_name} - {crop_name}", title_style))
            story.append(Paragraph(f"Generated on: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}", normal_style))
            story.append(Spacer(1, 15))
            
            page_width = landscape(A4)[0] - 60
            left_width = page_width * 0.55
            right_width = page_width * 0.45
            
            left_content = []
            right_content = []
            
            # TRACTOR SECTION
            if tractor_data:
                left_content.append(Paragraph("TRACTOR", section_style))
                tractor_table_data = [['Date', 'Time', 'Hrs', 'Rate', 'Amount', 'Purpose']]
                for trans in tractor_data:
                    date_str = trans[0].strftime('%d/%m/%Y') if trans[0] else ''
                    time_str = f"{format_time_short(trans[1])}-{format_time_short(trans[2])}"
                    hrs_str = f"{calculate_duration_hours(trans[1], trans[2]):.2f}"
                    rate_str = format_currency(trans[3]) if trans[3] else 'Rs. 0.00'
                    amount_str = format_currency(trans[4]) if trans[4] else 'Rs. 0.00'
                    purpose_str = str(trans[5])[:20] if trans[5] else ''
                    tractor_table_data.append([date_str, time_str, hrs_str, rate_str, amount_str, purpose_str])
                tractor_table_data.append(['', '', '', 'Total:', format_currency(t_total), ''])
                
                tractor_table = Table(tractor_table_data, colWidths=[left_width*0.12, left_width*0.18, left_width*0.08, left_width*0.12, left_width*0.15, left_width*0.35])
                tractor_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 7),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                    ('ALIGN', (0, 0), (2, -1), 'CENTER'),
                    ('ALIGN', (3, 0), (-1, -2), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -2), 0.5, colors.black),
                    ('LINEABOVE', (-2, -1), (-1, -1), 1, colors.black),
                ]))
                left_content.append(tractor_table)
                left_content.append(Spacer(1, 10))
            
            # THRESHER SECTION
            if threshar_data:
                left_content.append(Paragraph("THRESHER", section_style))
                thresher_table_data = [['Date', 'Time', 'Hrs', 'Rate', 'Amount', 'Purpose']]
                for trans in threshar_data:
                    date_str = trans[0].strftime('%d/%m/%Y') if trans[0] else ''
                    time_str = f"{format_time_short(trans[1])}-{format_time_short(trans[2])}"
                    hrs_str = f"{calculate_duration_hours(trans[1], trans[2]):.2f}"
                    rate_str = format_currency(trans[3]) if trans[3] else 'Rs. 0.00'
                    amount_str = format_currency(trans[4]) if trans[4] else 'Rs. 0.00'
                    purpose_str = str(trans[5])[:20] if trans[5] else ''
                    thresher_table_data.append([date_str, time_str, hrs_str, rate_str, amount_str, purpose_str])
                thresher_table_data.append(['', '', '', 'Total:', format_currency(th_total), ''])
                
                thresher_table = Table(thresher_table_data, colWidths=[left_width*0.12, left_width*0.18, left_width*0.08, left_width*0.12, left_width*0.15, left_width*0.35])
                thresher_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 7),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                    ('ALIGN', (0, 0), (2, -1), 'CENTER'),
                    ('ALIGN', (3, 0), (-1, -2), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -2), 0.5, colors.black),
                    ('LINEABOVE', (-2, -1), (-1, -1), 1, colors.black),
                ]))
                left_content.append(thresher_table)
                left_content.append(Spacer(1, 10))
            
            # FERTILIZER SECTION
            if fertilizer_data:
                left_content.append(Paragraph("FERTILIZER", section_style))
                fertilizer_table_data = [['Date', 'Product', 'Qty', 'Price', 'Amount']]
                for trans in fertilizer_data:
                    date_str = trans[0].strftime('%d/%m/%Y') if trans[0] else ''
                    product_str = str(trans[1])[:15] if trans[1] else ''
                    qty_str = format_number(trans[2]) if trans[2] else '0.00'
                    price_str = format_currency(trans[3]) if trans[3] else 'Rs. 0.00'
                    amount_str = format_currency(trans[4]) if trans[4] else 'Rs. 0.00'
                    fertilizer_table_data.append([date_str, product_str, qty_str, price_str, amount_str])
                fertilizer_table_data.append(['', '', '', 'Total:', format_currency(f_total)])
                
                fert_table = Table(fertilizer_table_data, colWidths=[left_width*0.15, left_width*0.30, left_width*0.15, left_width*0.20, left_width*0.20])
                fert_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 7),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                    ('ALIGN', (0, 0), (2, -1), 'CENTER'),
                    ('ALIGN', (3, 0), (-1, -2), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -2), 0.5, colors.black),
                    ('LINEABOVE', (-2, -1), (-1, -1), 1, colors.black),
                ]))
                left_content.append(fert_table)
                left_content.append(Spacer(1, 10))
            
            # MEDICINE SECTION
            if medicine_data:
                left_content.append(Paragraph("MEDICINE", section_style))
                medicine_table_data = [['Date', 'Medicine', 'Qty', 'Amount']]
                for trans in medicine_data:
                    date_str = trans[0].strftime('%d/%m/%Y') if trans[0] else ''
                    med_str = str(trans[1])[:20] if trans[1] else ''
                    qty_str = format_number(trans[2]) if trans[2] else '0.00'
                    amount_str = format_currency(trans[4]) if trans[4] else 'Rs. 0.00'
                    medicine_table_data.append([date_str, med_str, qty_str, amount_str])
                medicine_table_data.append(['', '', 'Total:', format_currency(m_total)])
                
                med_table = Table(medicine_table_data, colWidths=[left_width*0.15, left_width*0.45, left_width*0.15, left_width*0.25])
                med_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 7),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                    ('ALIGN', (0, 0), (2, -1), 'CENTER'),
                    ('ALIGN', (3, 0), (-1, -2), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -2), 0.5, colors.black),
                    ('LINEABOVE', (-2, -1), (-1, -1), 1, colors.black),
                ]))
                left_content.append(med_table)
                left_content.append(Spacer(1, 10))
            
            # CROP CALCULATION SECTION
            right_content.append(Paragraph("CROP CALCULATION", section_style))
            
            crop_calc_data = [
                ['ITEM', 'QTY (KG)', 'ITEM', 'AMOUNT'],
                ['SEED', format_number(s_total), 'TRACTOR', format_currency(t_total)],
                ['PRODUCTION', format_number(cp_total), 'FERTILIZER', format_currency(f_total)],
                ['SEED RETURN', format_number(s_total_return), 'MEDICINE', format_currency(m_total)],
                ['KOOTA', format_number(k_total), 'WEEDICIDE', format_currency(w_total)],
                ['NET PRODUCTION', format_number(net_production), 'THRESHER', format_currency(th_total)],
                ['', '', 'TOTAL EXP.', format_currency(total_expenses)]
            ]
            
            crop_calc_table = Table(crop_calc_data, colWidths=[right_width*0.35, right_width*0.20, right_width*0.25, right_width*0.20])
            crop_calc_table.setStyle(TableStyle([
                ('FONTSIZE', (0, 0), (-1, -1), 8),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('ALIGN', (1, 1), (1, -2), 'RIGHT'),
                ('ALIGN', (3, 1), (3, -2), 'RIGHT'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
                ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                ('LINEABOVE', (-2, -1), (-1, -1), 1, colors.black),
            ]))
            right_content.append(crop_calc_table)
            right_content.append(Spacer(1, 15))
            
            # FINAL CALCULATIONS
            right_content.append(Paragraph("FINAL CALCULATIONS", section_style))
            
            final_calc_data = [
                ['ITEM', 'VALUE'],
                ['FARMER PART (1/3)', f"{format_number(farmer_part)} kg"],
                ['COMPANY PART (2/3)', f"{format_number(company_part)} kg"],
                ['EXPENCES1 (TRACTOR+WEEDICIDE)', format_currency(expenses1)],
                ['EXPENCES2 (FERTILIZER/3+THRESHER/3)', format_currency(expenses2)],
                ['TOTAL TAKEN FROM FARMER', format_currency(taken_from_farmer)]
            ]
            
            final_calc_table = Table(final_calc_data, colWidths=[right_width*0.70, right_width*0.30])
            final_calc_table.setStyle(TableStyle([
                ('FONTSIZE', (0, 0), (-1, -1), 8),
                ('ALIGN', (0, 0), (0, -1), 'LEFT'),
                ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
                ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                ('LINEABOVE', (0, -1), (-1, -1), 1, colors.black),
            ]))
            right_content.append(final_calc_table)
            
            # Combine columns
            two_col_table = Table([[left_content, right_content]], colWidths=[left_width, right_width])
            two_col_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (1, 0), (1, 0), 15),
            ]))
            story.append(two_col_table)
            
            # Signatures
            story.append(Spacer(1, 30))
            signature_data = [["Farmer's Signature", "Company Representative's Signature"]]
            signature_table = Table(signature_data, colWidths=[left_width, right_width])
            signature_table.setStyle(TableStyle([
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('LINEABOVE', (0, 0), (0, 0), 1, colors.black),
                ('LINEABOVE', (1, 0), (1, 0), 1, colors.black),
            ]))
            story.append(signature_table)
            
            # Build PDF
            doc.build(story)
            buffer.seek(0)
            
            filename = f"crop_report_{sanitize_filename(farmer_name)}_{sanitize_filename(crop_name)}.pdf"
            
            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
            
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
    """Sugarcane report page"""
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return render_template("sugarcane.html", farmers=[], selected_farmer=None)
    
    try:
        cur = conn.cursor()
        
        # Get farmers list
        try:
            cur.execute("SELECT DISTINCT name_batayidar FROM sugarcane_n WHERE name_batayidar IS NOT NULL ORDER BY name_batayidar")
            farmers = [row[0] for row in cur.fetchall()]
            if not farmers:
                cur.execute("SELECT name_batayidar FROM master_batayidar ORDER BY name_batayidar")
                farmers = [row[0] for row in cur.fetchall()]
        except Exception as e:
            print(f"Farmers fetch error: {e}")
            farmers = []
        
        selected_farmer = None
        
        if request.method == "POST":
            selected_farmer = request.form.get("farmer")
        
        if selected_farmer and selected_farmer.strip():
            s_amount = s_t_amt = s_h_amt = s_net_wet = s_net_amount = 0.0
            f_total = m_total = 0.0
            sugarcane_transactions = []
            fertilizer_transactions = []
            medicine_transactions = []
            
            # Get sugarcane totals
            try:
                cur.execute("""
                    SELECT 
                        COALESCE(SUM(amount), 0),
                        COALESCE(SUM(t_amount), 0),
                        COALESCE(SUM(h_amount), 0),
                        COALESCE(SUM(net_wet), 0),
                        COALESCE(SUM(net_amount), 0)
                    FROM sugarcane_n WHERE name_batayidar = %s
                """, (selected_farmer,))
                totals = cur.fetchone()
                if totals:
                    s_amount = float(totals[0]) or 0
                    s_t_amt = float(totals[1]) or 0
                    s_h_amt = float(totals[2]) or 0
                    s_net_wet = float(totals[3]) or 0
                    s_net_amount = float(totals[4]) or 0
            except Exception as e:
                print(f"Sugarcane totals error: {e}")
            
            # Get fertilizer total
            try:
                cur.execute("SELECT COALESCE(SUM(amount), 0) FROM fertilizer_uses WHERE name_batayidar = %s", (selected_farmer,))
                f_total = float(cur.fetchone()[0] or 0)
            except Exception as e:
                print(f"Fertilizer total error: {e}")
            
            # Get medicine total
            try:
                cur.execute("SELECT COALESCE(SUM(amount), 0) FROM medicine_uses WHERE name_batayidar = %s", (selected_farmer,))
                m_total = float(cur.fetchone()[0] or 0)
            except Exception as e:
                print(f"Medicine total error: {e}")
            
            # Get sugarcane transactions
            try:
                cur.execute("""
                    SELECT s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                           transport_charge, t_amount, harvesting_charge, h_amount, net_amount, reasion
                    FROM sugarcane_n WHERE name_batayidar = %s ORDER BY s_date DESC
                """, (selected_farmer,))
                sugarcane_transactions = cur.fetchall()
            except Exception as e:
                print(f"Sugarcane transactions error: {e}")
            
            # Get fertilizer transactions
            try:
                cur.execute("""
                    SELECT i_date, product_name, qty, price, amount 
                    FROM fertilizer_uses WHERE name_batayidar = %s ORDER BY i_date DESC
                """, (selected_farmer,))
                fertilizer_transactions = cur.fetchall()
            except Exception as e:
                print(f"Fertilizer transactions error: {e}")
            
            # Get medicine transactions
            try:
                cur.execute("""
                    SELECT p_date, medicine_name, qty, price, amount 
                    FROM medicine_uses WHERE name_batayidar = %s ORDER BY p_date DESC
                """, (selected_farmer,))
                medicine_transactions = cur.fetchall()
            except Exception as e:
                print(f"Medicine transactions error: {e}")
            
            total_expenses = s_t_amt + f_total + m_total
            net_price = s_amount - total_expenses
            quarter_share = net_price / 4 if net_price != 0 else 0
            half_harvest = s_h_amt / 2 if s_h_amt != 0 else 0
            farmer_share = quarter_share - half_harvest
            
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
                s_net_amount=s_net_amount,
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
        
        cur.close()
        conn.close()
        return render_template("sugarcane.html", farmers=farmers, selected_farmer=None)
        
    except Exception as e:
        print(f"Sugarcane report error: {e}")
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
        if conn:
            conn.close()
        return render_template("sugarcane.html", farmers=[], selected_farmer=None)

# ================================================
# SUGARCANE PDF DOWNLOAD
# ================================================

@app.route("/download-sugarcane-pdf/<path:farmer_name>")
def download_sugarcane_pdf(farmer_name):
    """Download sugarcane report PDF - Complete Version"""
    try:
        farmer_name = urllib.parse.unquote(farmer_name)
        
        print(f"=== DOWNLOADING SUGARCANE PDF FOR: {farmer_name} ===")
        
        if not farmer_name:
            flash("Please select a farmer", "warning")
            return redirect(url_for('sugarcane_report'))
        
        # Fetch data from database
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "error")
            return redirect(url_for('sugarcane_report'))
        
        try:
            cur = conn.cursor()
            
            # Get sugarcane totals
            cur.execute("""
                SELECT 
                    COALESCE(SUM(amount), 0),
                    COALESCE(SUM(t_amount), 0),
                    COALESCE(SUM(h_amount), 0),
                    COALESCE(SUM(net_wet), 0),
                    COALESCE(SUM(net_amount), 0)
                FROM sugarcane_n WHERE name_batayidar = %s
            """, (farmer_name,))
            totals = cur.fetchone()
            s_amount = float(totals[0]) or 0
            s_t_amt = float(totals[1]) or 0
            s_h_amt = float(totals[2]) or 0
            s_net_wet = float(totals[3]) or 0
            s_net_amount = float(totals[4]) or 0
            
            # Get fertilizer total
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM fertilizer_uses WHERE name_batayidar = %s", (farmer_name,))
            f_total = float(cur.fetchone()[0] or 0)
            
            # Get medicine total
            cur.execute("SELECT COALESCE(SUM(amount), 0) FROM medicine_uses WHERE name_batayidar = %s", (farmer_name,))
            m_total = float(cur.fetchone()[0] or 0)
            
            # Get fertilizer transactions for display
            cur.execute("""
                SELECT i_date, product_name, qty, price, amount 
                FROM fertilizer_uses WHERE name_batayidar = %s ORDER BY i_date DESC LIMIT 30
            """, (farmer_name,))
            fertilizer_transactions = cur.fetchall()
            
            # Get medicine transactions for display
            cur.execute("""
                SELECT p_date, medicine_name, qty, price, amount 
                FROM medicine_uses WHERE name_batayidar = %s ORDER BY p_date DESC LIMIT 30
            """, (farmer_name,))
            medicine_transactions = cur.fetchall()
            
            cur.close()
            conn.close()
            
            total_expenses = s_t_amt + f_total + m_total
            net_price = s_amount - total_expenses
            quarter_share = net_price / 4 if net_price != 0 else 0
            half_harvest = s_h_amt / 2 if s_h_amt != 0 else 0
            farmer_share = quarter_share - half_harvest
            
            # Create PDF
            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
            story = []
            styles = getSampleStyleSheet()
            
            # Custom styles
            title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=16, 
                                        spaceAfter=20, alignment=1)
            heading_style = ParagraphStyle('Heading', parent=styles['Heading2'], fontSize=12, 
                                          spaceAfter=10, spaceBefore=15, textColor=colors.HexColor('#2E7D32'))
            normal_style = ParagraphStyle('Normal', parent=styles['Normal'], fontSize=9, leading=12)
            
            # Title
            story.append(Paragraph("SUGARCANE FARMER REPORT", title_style))
            story.append(Paragraph(f"Report Date: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}", normal_style))
            story.append(Paragraph(f"Farmer Name: {farmer_name}", normal_style))
            story.append(Spacer(1, 20))
            
            # ================================================
            # FINANCIAL SUMMARY
            # ================================================
            story.append(Paragraph("FINANCIAL SUMMARY", heading_style))
            
            summary_data = [
                ['Description', 'Amount (Rs.)'],
                ['Total Harvest Revenue', f"{s_amount:,.2f}"],
                ['Total Net Weight', f"{s_net_wet:,.2f} kg"],
                ['', ''],
                ['EXPENSES', ''],
                ['Transport Charges', f"{s_t_amt:,.2f}"],
                ['Fertilizer Expenses', f"{f_total:,.2f}"],
                ['Medicine Expenses', f"{m_total:,.2f}"],
                ['Total Expenses', f"{total_expenses:,.2f}"],
                ['', ''],
                ['Net Price (Revenue - Expenses)', f"{net_price:,.2f}"],
                ['Quarter Share (1/4 of Net)', f"{quarter_share:,.2f}"],
                ['Half Harvest Amount', f"{half_harvest:,.2f}"],
                ['', ''],
                ['FARMER FINAL SHARE', f"{farmer_share:,.2f}"]
            ]
            
            summary_table = Table(summary_data, colWidths=[3.5*inch, 1.5*inch])
            summary_table.setStyle(TableStyle([
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4CAF50')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (1, 1), (1, -2), 'RIGHT'),
                ('GRID', (0, 0), (-1, -2), 0.5, colors.grey),
                ('BACKGROUND', (0, 4), (-1, 4), colors.HexColor('#E0E0E0')),
                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#C8E6C9')),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            story.append(summary_table)
            story.append(Spacer(1, 20))
            
            # Status message
            if farmer_share >= 0:
                status_text = f"✓ FARMER RECEIVES: Rs. {farmer_share:,.2f}"
                status_color = colors.HexColor('#1B5E20')
            else:
                status_text = f"✗ FARMER OWES: Rs. {abs(farmer_share):,.2f}"
                status_color = colors.HexColor('#D32F2F')
            
            status_style = ParagraphStyle('Status', parent=styles['Normal'], fontSize=12, 
                                         textColor=status_color, alignment=1, spaceBefore=10, spaceAfter=20)
            story.append(Paragraph(status_text, status_style))
            
            # ================================================
            # FERTILIZER TRANSACTIONS
            # ================================================
            if fertilizer_transactions:
                story.append(Paragraph("FERTILIZER TRANSACTIONS", heading_style))
                fert_data = [['Date', 'Product Name', 'Quantity', 'Price (Rs.)', 'Amount (Rs.)']]
                for trans in fertilizer_transactions:
                    fert_data.append([
                        str(trans[0])[:10] if trans[0] else '',
                        str(trans[1])[:25] if trans[1] else '',
                        f"{float(trans[2]):,.2f}" if trans[2] else '0.00',
                        f"{float(trans[3]):,.2f}" if trans[3] else '0.00',
                        f"{float(trans[4]):,.2f}" if trans[4] else '0.00'
                    ])
                
                fert_table = Table(fert_data, colWidths=[0.8*inch, 2.2*inch, 0.8*inch, 0.8*inch, 1*inch])
                fert_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 8),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#FF9800')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                    ('ALIGN', (2, 1), (4, -1), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ]))
                story.append(fert_table)
                story.append(Spacer(1, 15))
            
            # ================================================
            # MEDICINE TRANSACTIONS
            # ================================================
            if medicine_transactions:
                story.append(Paragraph("MEDICINE TRANSACTIONS", heading_style))
                med_data = [['Date', 'Medicine Name', 'Quantity', 'Price (Rs.)', 'Amount (Rs.)']]
                for trans in medicine_transactions:
                    med_data.append([
                        str(trans[0])[:10] if trans[0] else '',
                        str(trans[1])[:25] if trans[1] else '',
                        f"{float(trans[2]):,.2f}" if trans[2] else '0.00',
                        f"{float(trans[3]):,.2f}" if trans[3] else '0.00',
                        f"{float(trans[4]):,.2f}" if trans[4] else '0.00'
                    ])
                
                med_table = Table(med_data, colWidths=[0.8*inch, 2.2*inch, 0.8*inch, 0.8*inch, 1*inch])
                med_table.setStyle(TableStyle([
                    ('FONTSIZE', (0, 0), (-1, -1), 8),
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#9C27B0')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                    ('ALIGN', (2, 1), (4, -1), 'RIGHT'),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ]))
                story.append(med_table)
                story.append(Spacer(1, 20))
            
            # ================================================
            # CALCULATION DETAILS
            # ================================================
            story.append(Paragraph("CALCULATION DETAILS", heading_style))
            
            calc_data = [
                ['Step', 'Calculation', 'Amount (Rs.)'],
                ['1', 'Total Harvest Revenue', f"{s_amount:,.2f}"],
                ['2', 'Minus Transport Charges', f"-{s_t_amt:,.2f}"],
                ['3', 'Minus Fertilizer Expenses', f"-{f_total:,.2f}"],
                ['4', 'Minus Medicine Expenses', f"-{m_total:,.2f}"],
                ['5', 'Net Price (Revenue - Expenses)', f"{net_price:,.2f}"],
                ['6', 'Quarter Share (1/4 of Net)', f"{quarter_share:,.2f}"],
                ['7', 'Minus Half Harvest Amount', f"-{half_harvest:,.2f}"],
                ['', 'FARMER FINAL SHARE', f"{farmer_share:,.2f}"]
            ]
            
            calc_table = Table(calc_data, colWidths=[0.5*inch, 3.5*inch, 1.5*inch])
            calc_table.setStyle(TableStyle([
                ('FONTSIZE', (0, 0), (-1, -1), 8),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#9C27B0')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (2, 1), (2, -2), 'RIGHT'),
                ('GRID', (0, 0), (-1, -2), 0.5, colors.grey),
                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E8F5E9')),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ]))
            story.append(calc_table)
            
            # Footer
            story.append(Spacer(1, 30))
            footer_style = ParagraphStyle('Footer', parent=styles['Normal'], fontSize=8, 
                                         textColor=colors.gray, alignment=1)
            story.append(Paragraph("--- End of Report ---", footer_style))
            story.append(Paragraph(f"Generated on: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}", footer_style))
            story.append(Paragraph("Sugarcane Management System", footer_style))
            
            # Build PDF
            doc.build(story)
            buffer.seek(0)
            
            filename = f"sugarcane_report_{sanitize_filename(farmer_name)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            
            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
            
            print(f"Sugarcane PDF generated successfully: {filename}")
            return response
            
        except Exception as e:
            if conn:
                conn.close()
            raise e
        
    except Exception as e:
        print(f"Sugarcane PDF error: {e}")
        traceback.print_exc()
        flash(f"Error generating PDF: {str(e)}", "error")
        return redirect(url_for('sugarcane_report'))

# ================================================
# FORM PAGES
# ================================================

@app.route("/crop_form")
def crop_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("crop_form.html", names=names, crops=crops)

@app.route("/fertilizer_purchase_form")
def fertilizer_purchase_form():
    return render_template("fertilizer_purchase_form.html")

@app.route("/fertilizer_uses_form")
def fertilizer_uses_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("fertilizer_uses_form.html", names=names, crops=crops)

@app.route("/seed_form")
def seed_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("seed_form.html", names=names, crops=crops)

@app.route("/tractor_form")
def tractor_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("tractor_form.html", names=names, crops=crops)

@app.route("/threshar_form")
def threshar_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("threshar_form.html", names=names, crops=crops)

@app.route("/tractor_daily_form")
def tractor_daily_form():
    names = get_batayidars()
    return render_template("tractor_daily_form.html", names=names)

@app.route("/medicine_purchase_form")
def medicine_purchase_form():
    return render_template("medicine_purchase_form.html")

@app.route("/medicine_uses_form")
def medicine_uses_form():
    names = get_batayidars()
    crops = get_crops()
    return render_template("medicine_uses_form.html", names=names, crops=crops)

@app.route("/sugarcane_form")
def sugarcane_form():
    names = get_batayidars()
    return render_template("sugarcane_form.html", names=names)

@app.route("/sugarcane_transport_form")
def sugarcane_transport_form():
    return render_template("sugarcane_transport_form.html")

# ================================================
# INSERT ROUTES (Keep all your existing insert routes)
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
        cur.close()
        conn.close()
    return redirect(url_for('crop_form'))

@app.route("/insert/fertilizer_purchase", methods=["POST"])
def insert_fertilizer_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_purchase_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO fertilizer_purchase (i_date, permit_no, product_name, qty, rate) VALUES (%s, %s, %s, %s, %s)",
                    (request.form['i_date'], request.form['permit_no'], request.form['product_name'], request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('fertilizer_purchase_form'))

@app.route("/insert/fertilizer_uses", methods=["POST"])
def insert_fertilizer_uses():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_uses_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO fertilizer_uses (i_date, name_batayidar, crop, product_name, qty, price) VALUES (%s, %s, %s, %s, %s, %s)",
                    (request.form['i_date'], request.form['name_batayidar'], request.form['crop'], request.form['product_name'], request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('fertilizer_uses_form'))

@app.route("/insert/seed", methods=["POST"])
def insert_seed():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('seed_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO seed (name_batayidar, crop, qty, date) VALUES (%s, %s, %s, %s)",
                    (request.form['name_batayidar'], request.form['crop'], request.form['qty'], request.form['date']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('seed_form'))

@app.route("/insert/tractor", methods=["POST"])
def insert_tractor():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO tractor (sdate, name_batayidar, crop, start_time, stop_time, rate, reason) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (request.form['sdate'], request.form['name_batayidar'], request.form['crop'], request.form['start_time'], request.form['stop_time'], request.form['rate'], request.form['reason']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('tractor_form'))

@app.route("/insert/threshar", methods=["POST"])
def insert_threshar():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('threshar_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO threshar (sdate, name_batayidar, crop, start_time, stop_time, rate, reason) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (request.form['sdate'], request.form['name_batayidar'], request.form['crop'], request.form['start_time'], request.form['stop_time'], request.form['rate'], request.form['reason']))
        conn.commit()
        flash('Thresher record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('threshar_form'))

@app.route("/insert/daily_tractor", methods=["POST"])
def insert_tractor_daily():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_daily_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO daily_tractor (s_date, iname, start_time, stop_time, rate, advance_amount, reason) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (request.form['s_date'], request.form['iname'], request.form['start_time'], request.form['stop_time'], request.form['rate'], request.form['advance_amount'], request.form['reason']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('tractor_daily_form'))

@app.route("/insert/medicine_purchase", methods=["POST"])
def insert_medicine_purchase():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('medicine_purchase_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO medicine_purchase (p_date, m_name, qty, price) VALUES (%s, %s, %s, %s)",
                    (request.form['p_date'], request.form['m_name'], request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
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
        cur.execute("INSERT INTO medicine_uses (p_date, name_batayidar, crop, medicine_name, qty, price) VALUES (%s, %s, %s, %s, %s, %s)",
                    (request.form['p_date'], request.form['name_batayidar'], request.form['crop'], request.form['medicine_name'], request.form['qty'], request.form['price']))
        conn.commit()
        flash('Record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('medicine_uses_form'))

@app.route("/insert/sugarcane_n", methods=["POST"])
def insert_sugarcane_n():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_form'))
    cur = conn.cursor()
    try:
        cur.execute("""INSERT INTO sugarcane_n (s_date, slipno, vehicle, contractor, net_wet, rate,
                transport_charge, harvesting_charge, name_batayidar, reasion)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (request.form['s_date'], request.form['slipno'], request.form['vehicle'], request.form['contractor'],
                     request.form['net_wet'], request.form['rate'], request.form['transport_charge'],
                     request.form['harvesting_charge'], request.form['name_batayidar'], request.form.get('reasion', '')))
        conn.commit()
        flash('Sugarcane record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('sugarcane_form'))

@app.route("/insert/sugarcane_transport", methods=["POST"])
def insert_sugarcane_transport():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_transport_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO sugarcane_transport (i_date, slip_no, i_name, wet, transport_charge) VALUES (%s, %s, %s, %s, %s)",
                    (request.form['i_date'], request.form['slip_no'], request.form['i_name'], request.form['wet'], request.form['transport_charge']))
        conn.commit()
        flash('Transport record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(url_for('sugarcane_transport_form'))

# ================================================
# HEALTH CHECK
# ================================================

@app.route("/health")
def health_check():
    db_status = check_db_connection()
    return jsonify({
        'status': 'healthy',
        'database_connected': db_status,
        'timestamp': datetime.now().isoformat()
    })

# ================================================
# APPLICATION ENTRY POINT
# ================================================

if __name__ == "__main__":
    print("=" * 70)
    print("🌾 AGRICULTURE MANAGEMENT SYSTEM")
    print("=" * 70)
    print("\n📊 REPORTS:")
    print("   http://localhost:5000/crop_report       - Crop Report")
    print("   http://localhost:5000/sugarcane_report  - Sugarcane Report")
    print("\n📋 DATA ENTRY FORMS:")
    print("   http://localhost:5000/tractor_form      - Tractor Entry")
    print("   http://localhost:5000/threshar_form     - Thresher Entry")
    print("   http://localhost:5000/fertilizer_uses_form - Fertilizer Entry")
    print("   http://localhost:5000/seed_form         - Seed Entry")
    print("   http://localhost:5000/crop_form         - Crop Production Entry")
    print("   http://localhost:5000/medicine_uses_form - Medicine Entry")
    print("   http://localhost:5000/sugarcane_form    - Sugarcane Entry")
    print("\n" + "=" * 70)
    print(f"🚀 Server running at: http://localhost:5000")
    print("=" * 70)
    app.run(debug=True, port=5000, host="0.0.0.0")