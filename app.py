import os
import io
import uuid
import hmac
import secrets
import random
import string
import time
import calendar
import unicodedata
import json
import urllib.parse
import urllib.request
import urllib.error
import struct
import zlib
import shutil
import glob
from html import escape as html_escape
from decimal import Decimal, InvalidOperation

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

from flask import Flask, render_template, request, flash, jsonify, redirect, url_for, send_file, send_from_directory, session, Response
import psycopg2
from psycopg2.extras import RealDictCursor
from io import BytesIO
from datetime import datetime, date as date_cls, timedelta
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
from werkzeug.security import generate_password_hash, check_password_hash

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
# (FIX) one secret key only - read from env with strong ephemeral fallback
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=12)

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

CORS(app, origins=["http://localhost:5000", "http://127.0.0.1:5000"], supports_credentials=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DB_SSLMODE = os.environ.get("DB_SSLMODE", "").strip()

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

_DEVA_TO_ASCII_DIGITS = str.maketrans('०१२३४५६७८९', '0123456789')

def _fmt_dt_en_ampm(dt, date_fmt='%d %b %Y'):
    if not dt:
        return ''
    ampm = 'AM' if dt.hour < 12 else 'PM'
    h12 = dt.strftime('%I')
    return f"{dt.strftime(date_fmt)} {h12}:{dt.strftime('%M')} {ampm}"

def fmt_time_12h(v):
    if v is None:
        return ''
    try:
        if hasattr(v, 'hour') and hasattr(v, 'minute'):
            ampm = 'AM' if v.hour < 12 else 'PM'
            h12 = v.hour % 12 or 12
            return f"{h12}:{v.minute:02d} {ampm}"
        s = str(v).strip().translate(_DEVA_TO_ASCII_DIGITS)
        for fmt in ('%H:%M:%S', '%H:%M'):
            try:
                t = datetime.strptime(s, fmt).time()
                ampm = 'AM' if t.hour < 12 else 'PM'
                h12 = t.hour % 12 or 12
                return f"{h12}:{t.minute:02d} {ampm}"
            except ValueError:
                continue
        norm = _normalize_entry_time(s)
        if norm:
            t = datetime.strptime(norm, '%H:%M').time()
            ampm = 'AM' if t.hour < 12 else 'PM'
            h12 = t.hour % 12 or 12
            return f"{h12}:{t.minute:02d} {ampm}"
        return s
    except Exception:
        return str(v)

def _normalize_entry_date(raw_val):
    s = (raw_val or '').strip().translate(_DEVA_TO_ASCII_DIGITS)
    if not s:
        return ''
    for fmt in ('%Y-%m-%d', '%d/%m/%y', '%d-%m-%y', '%d.%m.%y', '%d/%m/%Y', '%d-%m-%Y', '%d.%m-%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(s, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return s

def _normalize_entry_time(raw_val):
    s = (raw_val or '').strip().translate(_DEVA_TO_ASCII_DIGITS)
    if not s:
        return ''
    cleaned = re.sub(r'\s+', ' ', s)
    period = None
    # Recognize Hindi AM/PM words if entered from a Hindi mobile keyboard (prefix or suffix)
    hi_am_pat = r'(पूर्वाह्न|पुर्वाह्न|सुबह|प्रातः|प्रात|सवेरे)'
    hi_pm_pat = r'(अपराह्न|अपराहन|दोपहर|शाम|सायं|सांय|रात|रात्रि)'
    hi_am = re.search(rf'(?:^{hi_am_pat}\s+|\s*{hi_am_pat}\s*$)', cleaned)
    hi_pm = re.search(rf'(?:^{hi_pm_pat}\s+|\s*{hi_pm_pat}\s*$)', cleaned)
    if hi_am:
        period = 'A'
        cleaned = (cleaned[:hi_am.start()] + ' ' + cleaned[hi_am.end():]).strip()
    elif hi_pm:
        period = 'P'
        cleaned = (cleaned[:hi_pm.start()] + ' ' + cleaned[hi_pm.end():]).strip()
    else:
        cleaned = cleaned.upper()
        m_ampm = re.search(r'(?:^|\b|\d\s*)(A\.?M\.?|P\.?M\.?)\s*$', cleaned)
        if m_ampm:
            sfx = re.search(r'(A\.?M\.?|P\.?M\.?)\s*$', cleaned)
            period = 'A' if sfx.group(1).startswith('A') else 'P'
            cleaned = cleaned[:sfx.start()].strip()
        else:
            m_ap = re.search(r'([AP])\.?M?\.?\s*$', cleaned)
            if m_ap:
                period = m_ap.group(1)
                cleaned = cleaned[:m_ap.start()].strip()

    body = cleaned.replace('.', ':')
    m_hms = re.match(r'^(\d{1,2}):(\d{2})(?::(\d{2}))?$', body)
    if m_hms:
        h = int(m_hms.group(1))
        m = int(m_hms.group(2))
    elif re.match(r'^\d{1,4}$', body):
        if len(body) <= 2:
            h = int(body)
            m = 0
        elif len(body) == 3:
            h = int(body[0])
            m = int(body[1:])
        else:
            h = int(body[:2])
            m = int(body[2:])
    else:
        raise ValueError(f"Invalid time '{raw_val}'. Please enter time like 08:30 AM or 15:30.")

    if m < 0 or m > 59:
        raise ValueError(f"Invalid minute in '{raw_val}'. Minutes must be between 00 and 59.")

    if period:
        if h < 1 or h > 12:
            raise ValueError(f"Invalid 12-hour time '{raw_val}'. Hour must be between 1 and 12 with AM/PM.")
        if period == 'A':
            h = 0 if h == 12 else h
        else:
            h = 12 if h == 12 else h + 12
    else:
        if h < 0 or h > 23:
            raise ValueError(f"Invalid time '{raw_val}'. Hour must be between 00 and 23.")

    return f"{h:02d}:{m:02d}"

_HI_COMMON_WORDS = {
    'imli': 'इमली', 'wala': 'वाला', 'wale': 'वाले', 'wali': 'वाली', 'kisan': 'किसान',
    'ram': 'राम', 'shyam': 'श्याम', 'ramesh': 'रमेश', 'suresh': 'सुरेश', 'rajesh': 'राजेश',
    'mahesh': 'महेश', 'dinesh': 'दिनेश', 'ganesh': 'गणेश', 'mukesh': 'मुकेश', 'rakesh': 'राकेश',
    'naresh': 'नरेश', 'umesh': 'उमेश', 'kamlesh': 'कमलेश', 'akhilesh': 'अखिलेश', 'nimesh': 'निमेश',
    'kumar': 'कुमार', 'singh': 'सिंह', 'lal': 'लाल', 'patel': 'पटेल', 'sharma': 'शर्मा',
    'verma': 'वर्मा', 'varma': 'वर्मा', 'yadav': 'यादव', 'dhakad': 'धाकड़', 'gujjar': 'गुर्जर',
    'gurjar': 'गुर्जर', 'jat': 'जाट', 'pandey': 'पांडे', 'tiwari': 'तिवारी', 'mishra': 'मिश्रा',
    'dubey': 'दुबे', 'shukla': 'शुक्ला', 'joshi': 'जोशी', 'meena': 'मीणा', 'chauhan': 'चौहान',
    'rathore': 'राठौर', 'rawat': 'रावत', 'baba': 'बाबा', 'dada': 'दादा', 'ji': 'जी',
    'bhai': 'भाई', 'prasad': 'प्रसाद', 'prakash': 'प्रकाश', 'shankar': 'शंकर', 'mohan': 'मोहन',
    'sohan': 'सोहन', 'rohan': 'रोहन', 'gopal': 'गोपाल', 'krishna': 'कृष्ण', 'kishan': 'किशन',
    'arjun': 'अर्जुन', 'bheem': 'भीम', 'bhim': 'भीम', 'vijay': 'विजय', 'ajay': 'अजय',
    'sanjay': 'संजय', 'manoj': 'मनोज', 'vinod': 'विनोद', 'pramod': 'प्रमोद', 'ashok': 'अशोक',
    'sunil': 'सुनील', 'anil': 'अनिल', 'rahul': 'राहुल', 'rohit': 'रोहित', 'amit': 'अमित',
    'sumit': 'सुमित', 'ankit': 'अंकित', 'deepak': 'दीपक', 'dipak': 'दीपक', 'pawan': 'पवन',
    'pavan': 'पवन', 'arun': 'अरुण', 'tarun': 'तरुण', 'varun': 'वरुण', 'karan': 'करण',
    'ravi': 'रवि', 'kavi': 'कवि', 'hari': 'हरि', 'dev': 'देव', 'devi': 'देवी', 'bai': 'बाई',
    'bhagwan': 'भगवान', 'narayan': 'नारायण', 'govind': 'गोविंद', 'kailash': 'कैलाश',
    'santosh': 'संतोष', 'bharat': 'भारत', 'lakhan': 'लखन', 'laxman': 'लक्ष्मण',
    'lakshman': 'लक्ष्मण', 'hanuman': 'हनुमान', 'bablu': 'बबलू', 'pappu': 'पप्पू',
    'raju': 'राजू', 'sonu': 'सोनू', 'monu': 'मोनू', 'chotu': 'छोटू', 'chhotu': 'छोटू',
    'guddu': 'गुड्डू', 'bittu': 'बिट्टू', 'munna': 'मुन्ना', 'pintu': 'पिंटू',
    'rinku': 'रिंकू', 'tinku': 'टिंकू', 'kalu': 'कालू', 'bhura': 'भूरा', 'balram': 'बलराम',
    'sitaram': 'सीताराम', 'radheshyam': 'राधेश्याम', 'omprakash': 'ओमप्रकाश', 'prem': 'प्रेम',
    'dileep': 'दिलीप', 'dilip': 'दिलीप', 'sandeep': 'संदीप', 'sandip': 'संदीप',
    'pradeep': 'प्रदीप', 'pradip': 'प्रदीप', 'kuldeep': 'कुलदीप', 'kuldip': 'कुलदीप',
    'chhotelal': 'छोटेलाल', 'rampal': 'रामपाल', 'ramlal': 'रामलाल', 'shyamlal': 'श्यामलाल',
    'mohanlal': 'मोहनलाल', 'babulal': 'बाबूलाल', 'chandan': 'चंदन', 'narendra': 'नरेंद्र',
    'surendra': 'सुरेंद्र', 'mahendra': 'महेंद्र', 'rajendra': 'राजेंद्र', 'devendra': 'देवेंद्र',
    'jitendra': 'जितेंद्र', 'dharmendra': 'धर्मेंद्र', 'ravindra': 'रविंद्र', 'khemraj': 'खेमराज',
    'khet': 'खेत', 'gaon': 'गाँव', 'mandir': 'मंदिर', 'nadi': 'नदी', 'road': 'रोड',
    'bazaar': 'बाज़ार', 'bajar': 'बाजार', 'nagar': 'नगर', 'pur': 'पुर', 'garh': 'गढ़',
}

_HI_CONS_MAP = [
    ('ksh', 'क्ष'), ('gya', 'ज्ञ'), ('shr', 'श्र'), ('chh', 'छ'),
    ('kh', 'ख'), ('gh', 'घ'), ('ch', 'च'), ('jh', 'झ'), ('th', 'थ'),
    ('dh', 'ध'), ('ph', 'फ'), ('bh', 'भ'), ('sh', 'श'), ('ng', 'ंग'),
    ('ny', 'ञ'), ('gy', 'ज्ञ'), ('tr', 'त्र'),
    ('k', 'क'), ('g', 'ग'), ('c', 'क'), ('j', 'ज'), ('t', 'त'),
    ('d', 'द'), ('n', 'न'), ('p', 'प'), ('f', 'फ'), ('b', 'ब'),
    ('m', 'म'), ('y', 'य'), ('r', 'र'), ('l', 'ल'), ('v', 'व'),
    ('w', 'व'), ('s', 'स'), ('h', 'ह'), ('z', 'ज़'), ('q', 'क'), ('x', 'क्स'),
]

_HI_VOWELS_INDEP = [
    ('aa', 'आ'), ('ee', 'ई'), ('oo', 'ऊ'), ('ai', 'ऐ'), ('au', 'औ'),
    ('ou', 'औ'), ('ei', 'ऐ'), ('ri', 'ऋ'),
    ('a', 'अ'), ('i', 'इ'), ('u', 'उ'), ('e', 'ए'), ('o', 'ओ'),
]

_HI_VOWELS_MATRA = [
    ('aa', 'ा'), ('ee', 'ी'), ('oo', 'ू'), ('ai', 'ै'), ('au', 'ौ'),
    ('ou', 'ौ'), ('ei', 'ै'),
    ('a', ''), ('i', 'ि'), ('u', 'ु'), ('e', 'े'), ('o', 'ो'),
]

def _transliterate_word_to_hindi(word):
    w = (word or '').strip()
    if not w:
        return ''
    if not re.search(r'[A-Za-z]', w):
        return w
    low = w.lower()
    if low in _HI_COMMON_WORDS:
        return _HI_COMMON_WORDS[low]

    out = []
    i = 0
    n = len(low)
    while i < n:
        ch = low[i]
        if not ('a' <= ch <= 'z'):
            out.append(ch)
            i += 1
            continue
        matched_c = None
        for pat, dev in _HI_CONS_MAP:
            if low.startswith(pat, i):
                matched_c = (pat, dev)
                break
        if matched_c:
            pat, dev = matched_c
            i += len(pat)
            # Check vowel matra after consonant
            matched_v = None
            for vpat, matra in _HI_VOWELS_MATRA:
                if low.startswith(vpat, i):
                    matched_v = (vpat, matra)
                    break
            if matched_v:
                vpat, matra = matched_v
                # Final single 'a' in Hindi names often sounds like 'ा' (e.g., wala, sharma, rana)
                if vpat == 'a' and i + 1 == n and len(low) >= 3:
                    out.append(dev + 'ा')
                else:
                    out.append(dev + matra)
                i += len(vpat)
            else:
                # Word-final consonant stays unhalanted (inherent schwa dropped in speech)
                if i >= n or not ('a' <= low[i] <= 'z'):
                    out.append(dev)
                elif pat == 'n' and low[i] in ('g', 'k', 'c', 'j', 't', 'd', 'p', 'b', 's'):
                    out.append('ं')
                elif pat == 'm' and low[i] in ('p', 'b', 'f', 'v', 'w'):
                    out.append('ं')
                else:
                    out.append(dev + '्')
            continue
        matched_iv = None
        for vpat, dev in _HI_VOWELS_INDEP:
            if low.startswith(vpat, i):
                matched_iv = (vpat, dev)
                break
        if matched_iv:
            vpat, dev = matched_iv
            out.append(dev)
            i += len(vpat)
        else:
            i += 1
    return ''.join(out)

def _transliterate_to_hindi(text):
    s = str(text or '')
    if not s or not re.search(r'[A-Za-z]', s):
        return s.strip()
    parts = re.split(r'([A-Za-z]+)', s)
    converted = [
        _transliterate_word_to_hindi(p) if re.fullmatch(r'[A-Za-z]+', p) else p
        for p in parts
    ]
    return re.sub(r'\s+', ' ', ''.join(converted)).strip()

def _google_transliterate_hi_candidates(text, num=5):
    q = (text or '').strip()
    if not q:
        return []
    fallback = _transliterate_to_hindi(q)
    if not re.search(r'[A-Za-z]', q):
        return [q]
    try:
        api_url = (
            'https://inputtools.google.com/request?text='
            + urllib.parse.quote(q)
            + f'&itc=hi-t-i0-und&num={int(num)}&cp=0&cs=1&ie=utf-8&oe=utf-8'
        )
        req = urllib.request.Request(api_url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        if isinstance(data, list) and len(data) >= 2 and data[0] == 'SUCCESS':
            groups = data[1] or []
            if groups and len(groups) == 1 and isinstance(groups[0], list) and len(groups[0]) >= 2:
                cands = [str(c).strip() for c in (groups[0][1] or []) if str(c).strip() and not re.search(r'[A-Za-z]', str(c))]
                if cands:
                    if fallback and fallback not in cands:
                        cands.append(fallback)
                    return cands[:num]
            elif groups:
                # Multi-word phrase: stitch first candidate of each chunk
                stitched = []
                for g in groups:
                    if isinstance(g, list) and len(g) >= 2 and g[1]:
                        stitched.append(str(g[1][0]).strip())
                    elif isinstance(g, list) and g:
                        stitched.append(_transliterate_to_hindi(str(g[0])))
                phrase = re.sub(r'\s+', ' ', ' '.join(stitched)).strip()
                if phrase and not re.search(r'[A-Za-z]', phrase):
                    cands = [phrase]
                    if fallback and fallback != phrase:
                        cands.append(fallback)
                    return cands
    except Exception:
        pass
    return [fallback] if fallback else []

def _normalize_hindi_farmer_name(raw_name):
    s = unicodedata.normalize('NFC', re.sub(r'\s+', ' ', str(raw_name or '')).strip())
    if not s:
        return ''
    if not re.search(r'[A-Za-z]', s):
        return s
    cands = _google_transliterate_hi_candidates(s, num=1)
    best = cands[0] if cands else _transliterate_to_hindi(s)
    # Guarantee no English ASCII letters remain
    best = re.sub(r'[A-Za-z]+', lambda m: _transliterate_word_to_hindi(m.group(0)), best)
    best = re.sub(r'\s+', ' ', best).strip()
    return best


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
def _ensure_noto_devanagari_font(filename, url):
    target = os.path.join(LOCAL_FONTS_DIR, filename)
    if os.path.exists(target) and os.path.getsize(target) > 10000:
        return target
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = resp.read()
        if data and len(data) > 10000:
            tmp_path = target + '.tmp'
            with open(tmp_path, 'wb') as f:
                f.write(data)
            os.replace(tmp_path, target)
            return target
    except Exception as e:
        logger.warning(f"Could not download {filename}: {e}")
    return None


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
    for search_root in (LOCAL_FONTS_DIR, '/usr/share/fonts'):
        if not search_root or not os.path.isdir(search_root):
            continue
        for root, _, files in os.walk(search_root):
            for fname in sorted(files):
                low = fname.lower()
                if not low.endswith('.ttf'):
                    continue
                if any(k in low for k in ('notosansdevanagari', 'lohit-devanagari', 'samyak-devanagari', 'kalimati', 'freesans')):
                    fpath = os.path.join(root, fname)
                    font_id = os.path.splitext(fname)[0].replace('-', '')
                    try:
                        pdfmetrics.registerFont(TTFont(font_id, fpath))
                        print(f"✓ Hindi font registered: {font_id} ({fpath})")
                        return font_id
                    except Exception:
                        continue
    downloaded = _ensure_noto_devanagari_font(
        'NotoSansDevanagari-Regular.ttf',
        'https://raw.githubusercontent.com/googlefonts/noto-fonts/main/hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Regular.ttf',
    )
    if downloaded:
        try:
            pdfmetrics.registerFont(TTFont('NotoSansDevanagari', downloaded))
            print(f"✓ Hindi font downloaded and registered: NotoSansDevanagari")
            return 'NotoSansDevanagari'
        except Exception:
            pass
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
    return HINDI_FONT if HINDI_FONT != 'Helvetica' else 'Helvetica-Bold'

def get_hindi_bold_font_name():
    if HINDI_FONT == 'Helvetica':
        return 'Helvetica-Bold'
    for name, path in [
        ('NotoSansDevanagari-Bold', os.path.join(LOCAL_FONTS_DIR, 'NotoSansDevanagari-Bold.ttf')),
        ('NotoSansDevanagari-Bold', '/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf'),
        ('NirmalaUI-Bold', 'C:/Windows/Fonts/NirmalaB.ttf'),
        ('FreeSansBold', '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf'),
    ]:
        if path and os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                continue
    if 'NotoSansDevanagari' in HINDI_FONT:
        downloaded = _ensure_noto_devanagari_font(
            'NotoSansDevanagari-Bold.ttf',
            'https://raw.githubusercontent.com/googlefonts/noto-fonts/main/hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Bold.ttf',
        )
        if downloaded:
            try:
                pdfmetrics.registerFont(TTFont('NotoSansDevanagari-Bold', downloaded))
                return 'NotoSansDevanagari-Bold'
            except Exception:
                pass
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
HINDI_BOLD_FONT = get_hindi_bold_font_name()
if HINDI_FONT != 'Helvetica':
    try:
        from reportlab.pdfbase.pdfmetrics import registerFontFamily
        registerFontFamily(HINDI_FONT, normal=HINDI_FONT, bold=HINDI_BOLD_FONT, italic=HINDI_FONT, boldItalic=HINDI_BOLD_FONT)
    except Exception:
        pass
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
#   Sugarcane                                : Starts 5 days after last harvest date
#                                              (fallback: 1 Nov -> 31 Dec next year)
# Persisted in public.app_fy_settings (id=1); auto-applied on reports by default.
# ================================================
AGRI_FY_START = (6, 1)
AGRI_FY_END = (5, 31)            # falls in the following calendar year
SUGARCANE_FY_START = (11, 1)
SUGARCANE_FY_END = (12, 31)      # falls in the following calendar year
SUGARCANE_AFTER_HARVEST_DAYS = 5
SUGARCANE_SEASON_GAP_DAYS = 45

FY_MONTHS = [
    (1, 'Jan'), (2, 'Feb'), (3, 'Mar'), (4, 'Apr'),
    (5, 'May'), (6, 'Jun'), (7, 'Jul'), (8, 'Aug'),
    (9, 'Sep'), (10, 'Oct'), (11, 'Nov'), (12, 'Dec'),
]

DEFAULT_FY_SETTINGS = {
    'agri_start_month': AGRI_FY_START[0],
    'agri_start_day': AGRI_FY_START[1],
    'agri_end_month': AGRI_FY_END[0],
    'agri_end_day': AGRI_FY_END[1],
    'agri_end_next_year': True,
    'sc_fy_mode': 'harvest_offset',
    'sc_after_harvest_days': SUGARCANE_AFTER_HARVEST_DAYS,
    'sc_season_gap_days': SUGARCANE_SEASON_GAP_DAYS,
    'sc_last_harvest_date': '',
    'sc_last_sale_date': '',
    'sc_start_month': SUGARCANE_FY_START[0],
    'sc_start_day': SUGARCANE_FY_START[1],
    'sc_end_month': SUGARCANE_FY_END[0],
    'sc_end_day': SUGARCANE_FY_END[1],
    'sc_end_next_year': True,
    'active_fy_mode': 'auto',
    'pinned_agri_year': None,
    'pinned_sc_year': None,
    'pinned_sc_cycle': '',
    'auto_apply_fy': True,
}

_FY_SETTINGS_CACHE = {'ts': 0.0, 'data': None}
_FY_CYCLE_RE = re.compile(r'^(\d{4}-\d{2}-\d{2})__(\d{4}-\d{2}-\d{2})$')

def _clamp_month(val, fallback):
    try:
        m = int(val)
        return m if 1 <= m <= 12 else fallback
    except Exception:
        return fallback

def _clamp_day(year, month, day):
    try:
        d = int(day)
    except Exception:
        d = 1
    max_d = calendar.monthrange(year, month)[1]
    return max(1, min(d, max_d))

def _safe_date(year, month, day):
    m = _clamp_month(month, 1)
    return date_cls(year, m, _clamp_day(year, m, day))

def _parse_iso_date(val):
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date_cls):
        return val
    s = str(val or '').strip()
    if not s:
        return None
    try:
        return date_cls.fromisoformat(s[:10])
    except Exception:
        return None

def _parse_fy_cycle_value(val):
    m = _FY_CYCLE_RE.match(str(val or '').strip())
    if not m:
        return None
    s_d = _parse_iso_date(m.group(1))
    e_d = _parse_iso_date(m.group(2))
    if not s_d or not e_d or e_d < s_d:
        return None
    return s_d, e_d

def _format_fy_rule_labels(cfg):
    mnames = dict(FY_MONTHS)
    agri_s = f"{cfg['agri_start_day']} {mnames.get(cfg['agri_start_month'], 'Jun')}"
    agri_e = f"{cfg['agri_end_day']} {mnames.get(cfg['agri_end_month'], 'May')}"
    cfg['agri_label'] = f"{agri_s} - {agri_e}"

    if cfg.get('sc_fy_mode', 'harvest_offset') == 'harvest_offset':
        off = int(cfg.get('sc_after_harvest_days', SUGARCANE_AFTER_HARVEST_DAYS) or 0)
        day_word = "day" if off == 1 else "days"
        cfg['sc_label'] = f"Last Harvest + {off} {day_word} → Last Sale Date"
    else:
        sc_s = f"{cfg['sc_start_day']} {mnames.get(cfg['sc_start_month'], 'Nov')}"
        sc_e = f"{cfg['sc_end_day']} {mnames.get(cfg['sc_end_month'], 'Dec')}"
        cfg['sc_label'] = f"{sc_s} - {sc_e}" + (" (next yr)" if cfg.get('sc_end_next_year') else "")
    return cfg

def ensure_fy_settings_table(conn):
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS public.app_fy_settings (
                    id INTEGER PRIMARY KEY,
                    agri_start_month INTEGER NOT NULL DEFAULT 6,
                    agri_start_day INTEGER NOT NULL DEFAULT 1,
                    agri_end_month INTEGER NOT NULL DEFAULT 5,
                    agri_end_day INTEGER NOT NULL DEFAULT 31,
                    agri_end_next_year BOOLEAN NOT NULL DEFAULT TRUE,
                    sc_fy_mode VARCHAR(20) NOT NULL DEFAULT 'harvest_offset',
                    sc_after_harvest_days INTEGER NOT NULL DEFAULT 5,
                    sc_season_gap_days INTEGER NOT NULL DEFAULT 45,
                    sc_last_harvest_date DATE,
                    sc_last_sale_date DATE,
                    sc_start_month INTEGER NOT NULL DEFAULT 11,
                    sc_start_day INTEGER NOT NULL DEFAULT 1,
                    sc_end_month INTEGER NOT NULL DEFAULT 12,
                    sc_end_day INTEGER NOT NULL DEFAULT 31,
                    sc_end_next_year BOOLEAN NOT NULL DEFAULT TRUE,
                    active_fy_mode VARCHAR(20) NOT NULL DEFAULT 'auto',
                    pinned_agri_year INTEGER,
                    pinned_sc_year INTEGER,
                    pinned_sc_cycle VARCHAR(30),
                    auto_apply_fy BOOLEAN NOT NULL DEFAULT TRUE,
                    updated_by VARCHAR(200),
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS sc_fy_mode VARCHAR(20) NOT NULL DEFAULT 'harvest_offset'")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS sc_after_harvest_days INTEGER NOT NULL DEFAULT 5")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS sc_season_gap_days INTEGER NOT NULL DEFAULT 45")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS sc_last_harvest_date DATE")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS sc_last_sale_date DATE")
    cur.execute("ALTER TABLE public.app_fy_settings ADD COLUMN IF NOT EXISTS pinned_sc_cycle VARCHAR(30)")
    cur.execute("""INSERT INTO public.app_fy_settings (id)
                   VALUES (1)
                   ON CONFLICT (id) DO NOTHING""")
    conn.commit()
    cur.close()

def invalidate_fy_settings_cache():
    _FY_SETTINGS_CACHE['ts'] = 0.0
    _FY_SETTINGS_CACHE['data'] = None

def get_fy_settings():
    now_ts = time.monotonic()
    cached = _FY_SETTINGS_CACHE.get('data')
    if cached is not None and (now_ts - _FY_SETTINGS_CACHE.get('ts', 0.0)) < 5.0:
        return dict(cached)

    cfg = dict(DEFAULT_FY_SETTINGS)
    conn = None
    try:
        conn = get_db_connection()
        if conn:
            ensure_fy_settings_table(conn)
            cur = conn.cursor()
            cur.execute("""SELECT agri_start_month, agri_start_day, agri_end_month, agri_end_day, agri_end_next_year,
                                  sc_start_month, sc_start_day, sc_end_month, sc_end_day, sc_end_next_year,
                                  active_fy_mode, pinned_agri_year, pinned_sc_year, auto_apply_fy,
                                  sc_fy_mode, sc_after_harvest_days, sc_season_gap_days,
                                  sc_last_harvest_date, sc_last_sale_date, pinned_sc_cycle
                           FROM public.app_fy_settings
                           WHERE id = 1 LIMIT 1""")
            row = cur.fetchone()
            cur.close()
            if row:
                cfg['agri_start_month'] = _clamp_month(row[0], 6)
                cfg['agri_start_day'] = max(1, min(int(row[1] or 1), 31))
                cfg['agri_end_month'] = _clamp_month(row[2], 5)
                cfg['agri_end_day'] = max(1, min(int(row[3] or 31), 31))
                cfg['agri_end_next_year'] = bool(row[4])
                cfg['sc_start_month'] = _clamp_month(row[5], 11)
                cfg['sc_start_day'] = max(1, min(int(row[6] or 1), 31))
                cfg['sc_end_month'] = _clamp_month(row[7], 12)
                cfg['sc_end_day'] = max(1, min(int(row[8] or 31), 31))
                cfg['sc_end_next_year'] = bool(row[9])
                mode_val = (row[10] or 'auto').strip().lower()
                cfg['active_fy_mode'] = mode_val if mode_val in ('auto', 'pinned') else 'auto'
                cfg['pinned_agri_year'] = int(row[11]) if row[11] is not None else None
                cfg['pinned_sc_year'] = int(row[12]) if row[12] is not None else None
                cfg['auto_apply_fy'] = bool(True if row[13] is None else row[13])
                sc_mode = (row[14] or 'harvest_offset').strip().lower()
                cfg['sc_fy_mode'] = sc_mode if sc_mode in ('harvest_offset', 'fixed') else 'harvest_offset'
                cfg['sc_after_harvest_days'] = max(0, min(int(SUGARCANE_AFTER_HARVEST_DAYS if row[15] is None else row[15]), 90))
                cfg['sc_season_gap_days'] = max(10, min(int(SUGARCANE_SEASON_GAP_DAYS if row[16] is None else row[16]), 180))
                manual_h = _parse_iso_date(row[17])
                manual_s = _parse_iso_date(row[18])
                cfg['sc_last_harvest_date'] = manual_h.isoformat() if manual_h else ''
                cfg['sc_last_sale_date'] = manual_s.isoformat() if manual_s else ''
                cfg['pinned_sc_cycle'] = (row[19] or '').strip()
    except Exception as e:
        logger.debug(f"Using default FY settings: {e}")
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

    _format_fy_rule_labels(cfg)
    _FY_SETTINGS_CACHE['ts'] = now_ts
    _FY_SETTINGS_CACHE['data'] = dict(cfg)
    return cfg

def _get_distinct_sugarcane_harvest_dates():
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            return []
        cur = conn.cursor()
        cur.execute("""SELECT DISTINCT s_date
                       FROM sugarcane_n
                       WHERE s_date IS NOT NULL
                       ORDER BY s_date ASC""")
        dates = []
        for r in cur.fetchall():
            d = _parse_iso_date(r[0])
            if d:
                dates.append(d)
        cur.close()
        return sorted(set(dates))
    except Exception as e:
        logger.debug(f"Could not read sugarcane_n harvest dates: {e}")
        return []
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

def _get_distinct_sugarcane_sale_dates():
    """Return distinct sugarcane sale dates from sugarcane_n and sugarcane entries in sold_crop."""
    conn = None
    dates = set()
    try:
        conn = get_db_connection()
        if not conn:
            return []
        cur = conn.cursor()
        try:
            cur.execute("""SELECT DISTINCT s_date
                           FROM sugarcane_n
                           WHERE s_date IS NOT NULL
                           ORDER BY s_date ASC""")
            for r in cur.fetchall():
                d = _parse_iso_date(r[0])
                if d:
                    dates.add(d)
        except Exception:
            cur.connection.rollback()
        try:
            cur.execute("""SELECT DISTINCT idate
                           FROM sold_crop
                           WHERE idate IS NOT NULL
                             AND (LOWER(COALESCE(crop, '')) LIKE '%sugarcane%'
                                  OR LOWER(COALESCE(crop, '')) LIKE '%ganna%'
                                  OR COALESCE(crop, '') LIKE '%गन्ना%')
                           ORDER BY idate ASC""")
            for r in cur.fetchall():
                d = _parse_iso_date(r[0])
                if d:
                    dates.add(d)
        except Exception:
            cur.connection.rollback()
        cur.close()
        return sorted(dates)
    except Exception as e:
        logger.debug(f"Could not read sugarcane sale dates: {e}")
        return []
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

def _season_last_sale_date(first_h, last_h, next_first_h, sale_dates):
    """Find the last sugarcane sale date associated with harvest season [first_h, last_h]."""
    upper_bound = next_first_h if next_first_h else (last_h + timedelta(days=45))
    matched = [
        sd for sd in sale_dates
        if sd >= first_h and sd < upper_bound and sd <= last_h + timedelta(days=45)
    ]
    return max([last_h] + matched)

def _build_cycle_dict(cy_start, cy_end, last_harvest=None, last_sale=None):
    val = f"{cy_start.isoformat()}__{cy_end.isoformat()}"
    return {
        'value': val,
        'year': cy_start.year,
        'from': cy_start.isoformat(),
        'to': cy_end.isoformat(),
        'start_date': cy_start,
        'end_date': cy_end,
        'last_harvest_date': last_harvest.isoformat() if last_harvest else '',
        'last_harvest_str': last_harvest.strftime('%d %b %Y') if last_harvest else '',
        'last_sale_date': last_sale.isoformat() if last_sale else '',
        'last_sale_str': last_sale.strftime('%d %b %Y') if last_sale else '',
        'label': f"{cy_start.strftime('%d %b %Y')} to {cy_end.strftime('%d %b %Y')}",
        'short_label': f"{cy_start.strftime('%d %b %Y')} – {cy_end.strftime('%d %b %Y')}",
    }

def get_sugarcane_harvest_cycles(today=None, settings=None, harvest_dates=None, sale_dates=None):
    """Build chronological Sugarcane FY cycles starting N days after last harvest and ending on last sugarcane sale."""
    t = today or date_cls.today()
    cfg = settings or get_fy_settings()
    offset_days = max(0, min(int(cfg.get('sc_after_harvest_days', SUGARCANE_AFTER_HARVEST_DAYS) or 0), 90))
    gap_days = max(10, min(int(cfg.get('sc_season_gap_days', SUGARCANE_SEASON_GAP_DAYS) or SUGARCANE_SEASON_GAP_DAYS), 180))

    manual_h = _parse_iso_date(cfg.get('sc_last_harvest_date'))
    manual_s = _parse_iso_date(cfg.get('sc_last_sale_date'))

    if manual_h:
        base_start = manual_h + timedelta(days=offset_days)
        cycles = []
        if manual_s and manual_s >= base_start:
            for shift in range(-6, 1):
                st = _safe_date(base_start.year + shift, base_start.month, base_start.day)
                en = _safe_date(manual_s.year + shift, manual_s.month, manual_s.day)
                if en >= st:
                    lh = _safe_date(manual_h.year + shift, manual_h.month, manual_h.day)
                    cycles.append(_build_cycle_dict(st, en, last_harvest=lh, last_sale=en))
            return cycles
        for shift in range(-6, 1):
            st = _safe_date(base_start.year + shift, base_start.month, base_start.day)
            lh = _safe_date(manual_h.year + shift, manual_h.month, manual_h.day)
            if shift == 0:
                if manual_s and manual_s < base_start:
                    prev_st = _safe_date(base_start.year - 1, base_start.month, base_start.day)
                    if manual_s >= prev_st and (not cycles or cycles[-1]['start_date'] != prev_st):
                        pass
                    elif cycles:
                        prev_lh = _safe_date(manual_h.year - 1, manual_h.month, manual_h.day)
                        cycles[-1] = _build_cycle_dict(cycles[-1]['start_date'], manual_s, last_harvest=prev_lh, last_sale=manual_s)
                en = max(t, st) if st <= t else _safe_date(st.year + 1, st.month, st.day) - timedelta(days=1)
                cycles.append(_build_cycle_dict(st, en, last_harvest=lh, last_sale=None))
            else:
                next_st = _safe_date(st.year + 1, st.month, st.day)
                en = _safe_date(lh.year + 1, lh.month, lh.day)
                if en < st:
                    en = next_st - timedelta(days=1)
                cycles.append(_build_cycle_dict(st, en, last_harvest=lh, last_sale=en))
        return cycles

    if harvest_dates is None:
        harvest_dates = _get_distinct_sugarcane_harvest_dates()
    else:
        harvest_dates = sorted({_parse_iso_date(d) for d in harvest_dates if _parse_iso_date(d)})

    if sale_dates is None:
        if harvest_dates:
            db_sales = _get_distinct_sugarcane_sale_dates()
            sale_dates = sorted(set(db_sales) | set(harvest_dates))
        else:
            sale_dates = []
    else:
        sale_dates = sorted({_parse_iso_date(d) for d in sale_dates if _parse_iso_date(d)})

    if not harvest_dates:
        if manual_s:
            st = _safe_date(manual_s.year - 1, manual_s.month, manual_s.day) + timedelta(days=offset_days)
            if st <= manual_s:
                return [_build_cycle_dict(st, manual_s, last_harvest=None, last_sale=manual_s)]
        return []

    seasons = []
    for d in harvest_dates:
        if not seasons or (d - seasons[-1][1]).days > gap_days:
            seasons.append([d, d])
        else:
            seasons[-1][1] = d

    k = len(seasons)
    season_last_sales = []
    for i, (first_h, last_h) in enumerate(seasons):
        next_first_h = seasons[i + 1][0] if i + 1 < k else None
        ls = _season_last_sale_date(first_h, last_h, next_first_h, sale_dates)
        season_last_sales.append(ls)

    cycles = []
    first_season_start, first_season_end = seasons[0]
    first_cy_start = first_season_end + timedelta(days=offset_days)
    pre_end = season_last_sales[0]
    pre_start_guess = _safe_date(first_cy_start.year - 1, first_cy_start.month, first_cy_start.day)
    pre_start = min(first_season_start, pre_start_guess)
    if pre_start <= pre_end:
        cycles.append(_build_cycle_dict(pre_start, pre_end, last_harvest=None, last_sale=pre_end))

    for i, (_, last_h) in enumerate(seasons):
        cy_start = last_h + timedelta(days=offset_days)
        if i + 1 < k:
            cy_end = season_last_sales[i + 1]
            last_sale_d = cy_end
        else:
            post_sales = [sd for sd in sale_dates if sd >= cy_start]
            if manual_s and manual_s >= cy_start:
                cy_end = manual_s
                last_sale_d = manual_s
            elif post_sales:
                cy_end = max(post_sales)
                last_sale_d = cy_end
            elif cy_start <= t:
                cy_end = max(t, cy_start)
                last_sale_d = None
            else:
                cy_end = _safe_date(cy_start.year + 1, cy_start.month, cy_start.day) - timedelta(days=1)
                last_sale_d = None
        if cy_end >= cy_start:
            cycles.append(_build_cycle_dict(cy_start, cy_end, last_harvest=last_h, last_sale=last_sale_d))

    return cycles

def _pick_active_sugarcane_cycle(cycles, today=None, settings=None):
    if not cycles:
        return None
    t = today or date_cls.today()
    cfg = settings or get_fy_settings()
    if cfg.get('active_fy_mode') == 'pinned':
        pin_cycle = (cfg.get('pinned_sc_cycle') or '').strip()
        if pin_cycle:
            for c in cycles:
                if c['value'] == pin_cycle:
                    return c
        pin_year = cfg.get('pinned_sc_year')
        if pin_year:
            for c in reversed(cycles):
                if c['year'] == int(pin_year):
                    return c

    eligible = [c for c in cycles if c['start_date'] <= t]
    return eligible[-1] if eligible else cycles[0]

def _fy_bounds(kind, settings=None):
    cfg = settings or get_fy_settings()
    if kind == 'sugarcane':
        return (
            (cfg['sc_start_month'], cfg['sc_start_day']),
            (cfg['sc_end_month'], cfg['sc_end_day']),
            cfg['sc_end_next_year'],
        )
    return (
        (cfg['agri_start_month'], cfg['agri_start_day']),
        (cfg['agri_end_month'], cfg['agri_end_day']),
        cfg['agri_end_next_year'],
    )

def fy_range(kind, start_year, settings=None):
    """(start_date, end_date) of the financial year that begins in start_year."""
    (sm, sd), (em, ed), end_next_year = _fy_bounds(kind, settings=settings)
    end_year = start_year + 1 if end_next_year else start_year
    return _safe_date(start_year, sm, sd), _safe_date(end_year, em, ed)

def _calendar_fy_start_year(kind, today=None, settings=None):
    t = today or date_cls.today()
    (sm, sd), _, _ = _fy_bounds(kind, settings=settings)
    return t.year if (t.month, t.day) >= (sm, sd) else t.year - 1

def current_fy_start_year(kind, today=None, settings=None):
    cfg = settings or get_fy_settings()
    if cfg.get('active_fy_mode') == 'pinned':
        pinned = cfg.get('pinned_sc_year') if kind == 'sugarcane' else cfg.get('pinned_agri_year')
        if pinned:
            return int(pinned)
    return _calendar_fy_start_year(kind, today=today, settings=cfg)

def fy_summary(kind, today=None, settings=None, harvest_dates=None, sale_dates=None):
    cfg = settings or get_fy_settings()
    t = today or date_cls.today()
    if kind == 'sugarcane' and cfg.get('sc_fy_mode', 'harvest_offset') == 'harvest_offset':
        cycles = get_sugarcane_harvest_cycles(today=t, settings=cfg, harvest_dates=harvest_dates, sale_dates=sale_dates)
        active = _pick_active_sugarcane_cycle(cycles, today=t, settings=cfg)
        if active:
            if harvest_dates is None and not cfg.get('sc_last_harvest_date'):
                hd = _get_distinct_sugarcane_harvest_dates()
            else:
                hd = sorted({_parse_iso_date(d) for d in (harvest_dates or []) if _parse_iso_date(d)})
            latest_db_h = hd[-1] if hd else _parse_iso_date(cfg.get('sc_last_harvest_date'))
            off = int(cfg.get('sc_after_harvest_days', SUGARCANE_AFTER_HARVEST_DAYS) or 0)
            return {
                'value': active['value'],
                'year': active['year'],
                'label': active['short_label'],
                'range_label': active['label'],
                'from': active['from'],
                'to': active['to'],
                'mode': cfg.get('active_fy_mode', 'auto'),
                'auto_apply': bool(cfg.get('auto_apply_fy', True)),
                'sc_fy_mode': 'harvest_offset',
                'offset_days': off,
                'last_harvest_date': active.get('last_harvest_date') or '',
                'last_harvest_str': active.get('last_harvest_str') or '',
                'last_sale_date': active.get('last_sale_date') or '',
                'last_sale_str': active.get('last_sale_str') or '',
                'latest_harvest_date': latest_db_h.isoformat() if latest_db_h else '',
                'latest_harvest_str': latest_db_h.strftime('%d %b %Y') if latest_db_h else '',
                'latest_harvest_fy_start': (latest_db_h + timedelta(days=off)).strftime('%d %b %Y') if latest_db_h else '',
            }

    y = current_fy_start_year(kind, today=t, settings=cfg)
    start, end = fy_range(kind, y, settings=cfg)
    _, _, end_next_year = _fy_bounds(kind, settings=cfg)
    if kind == 'sugarcane':
        short_label = f"{start.strftime('%b %Y')} – {end.strftime('%b %Y')}"
    elif end_next_year:
        short_label = f"FY {y}-{str(y + 1)[-2:]}"
    else:
        short_label = f"FY {y}"
    return {
        'value': str(y),
        'year': y,
        'label': short_label,
        'range_label': f"{start.strftime('%d %b %Y')} to {end.strftime('%d %b %Y')}",
        'from': start.isoformat(),
        'to': end.isoformat(),
        'mode': cfg.get('active_fy_mode', 'auto'),
        'auto_apply': bool(cfg.get('auto_apply_fy', True)),
        'sc_fy_mode': cfg.get('sc_fy_mode', 'harvest_offset') if kind == 'sugarcane' else 'fixed',
        'offset_days': int(cfg.get('sc_after_harvest_days', SUGARCANE_AFTER_HARVEST_DAYS) or 0),
        'last_harvest_date': '',
        'last_harvest_str': '',
        'last_sale_date': '',
        'last_sale_str': '',
        'latest_harvest_date': '',
        'latest_harvest_str': '',
        'latest_harvest_fy_start': '',
    }

def fy_options(kind, back=7, today=None, settings=None, harvest_dates=None, sale_dates=None):
    """Dropdown options, newest first: value = start year or YYYY-MM-DD__YYYY-MM-DD cycle."""
    cfg = settings or get_fy_settings()
    t = today or date_cls.today()
    if kind == 'sugarcane' and cfg.get('sc_fy_mode', 'harvest_offset') == 'harvest_offset':
        cycles = get_sugarcane_harvest_cycles(today=t, settings=cfg, harvest_dates=harvest_dates, sale_dates=sale_dates)
        if cycles:
            out = []
            for c in reversed(cycles):
                lbl = c['label']
                if c.get('last_sale_str'):
                    lbl = f"{c['label']} (Sale end: {c['last_sale_str']})"
                elif c.get('last_harvest_str'):
                    lbl = f"{c['label']} (Harvest start after: {c['last_harvest_str']})"
                out.append({
                    'value': c['value'],
                    'label': lbl,
                    'from': c['from'],
                    'to': c['to'],
                })
            return out

    cal_year = _calendar_fy_start_year(kind, today=t, settings=cfg)
    cur_year = current_fy_start_year(kind, today=t, settings=cfg)
    years = list(range(cal_year, cal_year - back - 1, -1))
    if cur_year not in years:
        years.insert(0, cur_year)
        years = sorted(set(years), reverse=True)
    _, _, end_next_year = _fy_bounds(kind, settings=cfg)
    out = []
    for y in years:
        start, end = fy_range(kind, y, settings=cfg)
        if kind == 'sugarcane':
            label = f"{start.strftime('%b %Y')} to {end.strftime('%b %Y')}"
        elif end_next_year:
            label = f"{y}-{str(y + 1)[-2:]}  ({start.strftime('%b %Y')} to {end.strftime('%b %Y')})"
        else:
            label = f"{y}  ({start.strftime('%b %Y')} to {end.strftime('%b %Y')})"
        out.append({'value': str(y), 'label': label,
                    'from': start.isoformat(), 'to': end.isoformat()})
    return out

def resolve_fy_state(kind, from_date, to_date, fy_value, allow_auto=True, today=None, settings=None, harvest_dates=None, sale_dates=None):
    """Resolve (from_date, to_date, selected_fy), auto-setting active FY when requested."""
    from_date = (from_date or '').strip()
    to_date = (to_date or '').strip()
    fy_value = str(fy_value or '').strip()

    if fy_value.lower() == 'all':
        return '', '', 'all'

    parsed_cycle = _parse_fy_cycle_value(fy_value)
    if parsed_cycle and not from_date and not to_date:
        return parsed_cycle[0].isoformat(), parsed_cycle[1].isoformat(), fy_value

    if fy_value.isdigit() and not from_date and not to_date:
        start, end = fy_range(kind, int(fy_value), settings=settings)
        return start.isoformat(), end.isoformat(), fy_value

    if from_date or to_date:
        if parsed_cycle:
            return from_date, to_date, fy_value
        return from_date, to_date, (fy_value if fy_value.isdigit() else '')

    if allow_auto:
        cfg = settings or get_fy_settings()
        if cfg.get('auto_apply_fy', True):
            summary = fy_summary(kind, today=today, settings=cfg, harvest_dates=harvest_dates, sale_dates=sale_dates)
            return summary['from'], summary['to'], str(summary['value'])

    return '', '', ''

def resolve_fy_dates(kind, from_date, to_date, fy_value, allow_auto=False):
    """If a financial year is chosen and no manual dates were typed, use the FY range."""
    f, t, _ = resolve_fy_state(kind, from_date, to_date, fy_value, allow_auto=allow_auto)
    return f, t

app.jinja_env.filters['format_currency'] = format_currency
app.jinja_env.filters['format_number'] = format_number
app.jinja_env.filters['fmt_time_12h'] = fmt_time_12h

def get_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token

def verify_csrf_token():
    expected = session.get('_csrf_token') or ''
    provided = request.form.get('csrf_token') or ''
    return bool(expected and provided and hmac.compare_digest(expected, provided))

SUPPORTED_LANGUAGES = ('en', 'hi')

TRANSLATIONS = {
    # Brand & Navigation
    'brand_name': {'en': 'AgriLedger', 'hi': 'एग्रीलेजर'},
    'workspace': {'en': 'Workspace', 'hi': 'कार्यक्षेत्र'},
    'agri_mgmt': {'en': 'Agriculture Management', 'hi': 'कृषि प्रबंधन'},
    'agri_ops': {'en': 'Agriculture Management Operations', 'hi': 'कृषि प्रबंधन संचालन'},
    'overview': {'en': 'Overview', 'hi': 'सारांश'},
    'reports': {'en': 'Reports', 'hi': 'रिपोर्ट्स'},
    'entry_forms': {'en': 'Entry Forms', 'hi': 'प्रविष्टि फॉर्म'},
    'entries': {'en': 'Entries', 'hi': 'प्रविष्टियाँ'},
    'registers': {'en': 'Registers', 'hi': 'रजिस्टर'},
    'registers_dues': {'en': 'Registers & Dues', 'hi': 'रजिस्टर और बकाया'},
    'administration': {'en': 'Administration', 'hi': 'प्रशासन'},
    'manage_users': {'en': 'Manage Users', 'hi': 'उपयोगकर्ता प्रबंधन'},
    'password': {'en': 'Password', 'hi': 'पासवर्ड'},
    'sign_out': {'en': 'Sign Out', 'hi': 'लॉग आउट'},
    'install_app': {'en': 'Install App', 'hi': 'ऐप इंस्टॉल करें'},
    'home': {'en': 'Home', 'hi': 'होम'},
    'dashboard': {'en': 'Dashboard', 'hi': 'डैशबोर्ड'},
    'back_to_home': {'en': 'Back to Home', 'hi': 'होम पर वापस जाएँ'},
    'back_to_list': {'en': 'Back to List', 'hi': 'सूची पर वापस जाएँ'},
    'all_rights_reserved': {'en': 'All rights reserved', 'hi': 'सर्वाधिकार सुरक्षित'},

    # Home Hero & KPIs
    'hero_title': {'en': 'Farm Operations & Financial Ledger', 'hi': 'कृषि संचालन एवं वित्तीय खाता'},
    'hero_sub': {'en': 'Every harvest, purchase, tractor log, and settlement organized in one workspace.', 'hi': 'सभी फसल, खरीद, ट्रैक्टर लॉग और भुगतान एक ही स्थान पर।'},
    'all_modules': {'en': 'All Modules', 'hi': 'सभी मॉड्यूल'},
    'search_modules_ph': {'en': 'Find report, entry form, or register...', 'hi': 'रिपोर्ट, फॉर्म या रजिस्टर खोजें...'},
    'no_matching_modules': {'en': 'No matching reports, forms, or registers found for your search.', 'hi': 'आपकी खोज से मेल खाने वाला कोई मॉड्यूल नहीं मिला।'},
    'no_permissions_yet': {'en': 'No module permissions assigned to your account yet. Contact an Admin to grant access.', 'hi': 'आपके खाते को अभी कोई अनुमति नहीं दी गई है। कृपया एडमिन से संपर्क करें।'},
    'system_date': {'en': 'System Date', 'hi': 'सिस्टम दिनांक'},
    'local_time': {'en': 'Local Time', 'hi': 'स्थानीय समय'},
    'active_farmers': {'en': 'Active Farmers', 'hi': 'सक्रिय किसान'},
    'permitted_modules': {'en': 'Permitted Modules', 'hi': 'अनुमत मॉड्यूल'},
    'sec_reports_title': {'en': '01. Analytics & Reports', 'hi': '01. विश्लेषण और रिपोर्ट्स'},
    'sec_entries_title': {'en': '02. Field & Purchase Entry Forms', 'hi': '02. खेत एवं खरीद प्रविष्टि फॉर्म'},
    'sec_registers_title': {'en': '03. Master Registers & Farmer Dues', 'hi': '03. मुख्य रजिस्टर और किसान बकाया'},
    'modules_count': {'en': 'modules', 'hi': 'मॉड्यूल'},
    'forms_count': {'en': 'forms', 'hi': 'फॉर्म'},
    'registers_count': {'en': 'registers', 'hi': 'रजिस्टर'},
    'view_report': {'en': 'View report', 'hi': 'रिपोर्ट देखें'},
    'open_form': {'en': 'Open form', 'hi': 'फॉर्म खोलें'},
    'view_register': {'en': 'View register', 'hi': 'रजिस्टर देखें'},
    'open_page': {'en': 'Open page', 'hi': 'पेज खोलें'},
    'tag_new': {'en': 'New', 'hi': 'नया'},

    # Module Titles & Descriptions
    'mod_crop_report_t': {'en': 'Crop Report', 'hi': 'फसल रिपोर्ट'},
    'mod_crop_report_d': {'en': 'Detailed crop-wise analytics, yields, and complete transaction history.', 'hi': 'फसल-वार विश्लेषण, उपज और संपूर्ण लेन-देन इतिहास।'},
    'mod_sugarcane_report_t': {'en': 'Sugarcane Report', 'hi': 'गन्ना रिपोर्ट'},
    'mod_sugarcane_report_d': {'en': 'Advanced sugarcane financials and intelligent partner share calculations.', 'hi': 'गन्ना आय-व्यय और बटाईदार हिस्से का विस्तृत हिसाब।'},
    'mod_labour_report_t': {'en': 'Labour Payment Report', 'hi': 'मजदूरी भुगतान रिपोर्ट'},
    'mod_labour_report_d': {'en': 'Complete labour payment history with filters and summaries.', 'hi': 'फ़िल्टर और सारांश के साथ संपूर्ण मजदूरी भुगतान इतिहास।'},
    'mod_expenses_report_t': {'en': 'Expenses Report', 'hi': 'खर्च रिपोर्ट'},
    'mod_expenses_report_d': {'en': 'Complete expense history with filters and summaries.', 'hi': 'फ़िल्टर और सारांश के साथ संपूर्ण खर्च इतिहास।'},
    'mod_daily_tractor_report_t': {'en': 'Daily Tractor Report', 'hi': 'दैनिक ट्रैक्टर रिपोर्ट'},
    'mod_daily_tractor_report_d': {'en': 'View tractor records, payments, and generate reports with filters.', 'hi': 'ट्रैक्टर रिकॉर्ड, भुगतान देखें और फ़िल्टर से रिपोर्ट बनाएँ।'},
    'mod_sugarcane_transport_report_t': {'en': 'Sugarcane Transport Report', 'hi': 'गन्ना परिवहन रिपोर्ट'},
    'mod_sugarcane_transport_report_d': {'en': 'Complete sugarcane transport records with wet weight and charges.', 'hi': 'वजन और भाड़े सहित गन्ना परिवहन का पूरा रिकॉर्ड।'},
    'mod_tractor_running_t': {'en': 'Tractor Running Time', 'hi': 'ट्रैक्टर चलने का समय'},
    'mod_tractor_running_d': {'en': 'Total tractor running hours from Daily Tractor and Tractor records, farmer-wise.', 'hi': 'किसान-वार दैनिक और सामान्य ट्रैक्टर के कुल घंटे।'},
    'mod_profit_loss_t': {'en': 'Profit & Loss', 'hi': 'लाभ एवं हानि'},
    'mod_profit_loss_d': {'en': 'Total income against total expenses, with net profit or loss for any financial year or date range.', 'hi': 'किसी भी वित्तीय वर्ष या अवधि के लिए कुल आय, खर्च और शुद्ध लाभ-हानि।'},

    'mod_tractor_entry_t': {'en': 'Tractor Entry', 'hi': 'ट्रैक्टर संचालन'},
    'mod_tractor_entry_d': {'en': 'Log standard tractor operations, timing, and dynamic rates.', 'hi': 'ट्रैक्टर संचालन, समय और दर की प्रविष्टि दर्ज करें।'},
    'mod_daily_tractor_t': {'en': 'Daily Tractor', 'hi': 'दैनिक ट्रैक्टर'},
    'mod_daily_tractor_d': {'en': 'Lightning-fast entry for daily tractor usage and financial advances.', 'hi': 'दैनिक ट्रैक्टर उपयोग और अग्रिम भुगतान की त्वरित प्रविष्टि।'},
    'mod_threshar_entry_t': {'en': 'Thresher Entry', 'hi': 'थ्रेशर प्रविष्टि'},
    'mod_threshar_entry_d': {'en': 'Record heavy thresher machinery usage and process timing.', 'hi': 'थ्रेशर मशीन के उपयोग और समय का रिकॉर्ड दर्ज करें।'},
    'mod_seed_dist_t': {'en': 'Seed Distribution', 'hi': 'बीज वितरण'},
    'mod_seed_dist_d': {'en': 'Manage and track seed allocations directly to sharecroppers.', 'hi': 'बटाईदारों को दिए गए बीज का वितरण और हिसाब रखें।'},
    'mod_crop_prod_t': {'en': 'Crop Production', 'hi': 'फसल उत्पादन'},
    'mod_crop_prod_d': {'en': 'Log finalized harvest yields securely by agricultural partner.', 'hi': 'किसान-वार अंतिम फसल उपज सुरक्षित रूप से दर्ज करें।'},
    'mod_fert_purchase_t': {'en': 'Fertilizer Purchase', 'hi': 'खाद खरीद'},
    'mod_fert_purchase_d': {'en': 'Track inward inventory of complex fertilizers with bill upload.', 'hi': 'बिल अपलोड के साथ खाद खरीद का स्टॉक रिकॉर्ड करें।'},
    'mod_fert_usage_t': {'en': 'Fertilizer Usage', 'hi': 'खाद उपयोग'},
    'mod_fert_usage_d': {'en': 'Record precision application of fertilizers to specific fields.', 'hi': 'खेतों में खाद के उपयोग का सटीक विवरण दर्ज करें।'},
    'mod_med_purchase_t': {'en': 'Medicine Purchase', 'hi': 'दवाई खरीद'},
    'mod_med_purchase_d': {'en': 'Log inward inventory for specialized agricultural medicines with bill upload.', 'hi': 'बिल अपलोड के साथ कृषि दवाई की खरीद दर्ज करें।'},
    'mod_med_usage_t': {'en': 'Medicine Usage', 'hi': 'दवाई उपयोग'},
    'mod_med_usage_d': {'en': 'Track application of plant medicines to protect specific crops.', 'hi': 'फसलों पर दवाई छिड़काव का पूरा विवरण रखें।'},
    'mod_weed_purchase_t': {'en': 'Weedicide Purchase', 'hi': 'खरपतवारनाशी खरीद'},
    'mod_weed_purchase_d': {'en': 'Record inward inventory for weed control agents with bill upload.', 'hi': 'बिल अपलोड के साथ खरपतवारनाशी खरीद दर्ज करें।'},
    'mod_weed_usage_t': {'en': 'Weedicide Usage', 'hi': 'खरपतवारनाशी उपयोग'},
    'mod_weed_usage_d': {'en': 'Track application times and amounts of weedicides on fields.', 'hi': 'खेतों में खरपतवारनाशी के उपयोग की मात्रा और समय दर्ज करें।'},
    'mod_sold_crop_t': {'en': 'Sold Crop', 'hi': 'फसल बिक्री'},
    'mod_sold_crop_d': {'en': 'Record crop sales with quantity in quintals and rate per quintal.', 'hi': 'क्विंटल मात्रा और दर के साथ फसल बिक्री दर्ज करें।'},
    'mod_labour_pay_t': {'en': 'Labour Payment', 'hi': 'मजदूरी भुगतान'},
    'mod_labour_pay_d': {'en': 'Record labour payments with amount and reason for work done.', 'hi': 'काम के कारण और राशि के साथ मजदूरी भुगतान दर्ज करें।'},
    'mod_expenses_entry_t': {'en': 'Expenses', 'hi': 'खर्च प्रविष्टि'},
    'mod_expenses_entry_d': {'en': 'Record your expenses with amount and reason.', 'hi': 'राशि और कारण सहित अपने खर्च दर्ज करें।'},
    'mod_sugarcane_entry_t': {'en': 'Sugarcane Entry', 'hi': 'गन्ना प्रविष्टि'},
    'mod_sugarcane_entry_d': {'en': 'Log standard sugarcane harvests, weights, and mill dispatches with receipt upload.', 'hi': 'रसीद अपलोड के साथ गन्ना वजन और मिल सप्लाई दर्ज करें।'},
    'mod_sugarcane_transport_t': {'en': 'Sugarcane Transport', 'hi': 'गन्ना परिवहन'},
    'mod_sugarcane_transport_d': {'en': 'Record logistics, fleet tracking, and transport charges.', 'hi': 'वाहन और परिवहन शुल्क का पूरा विवरण दर्ज करें।'},
    'mod_diesel_purchase_t': {'en': 'Diesel Purchase', 'hi': 'डीजल खरीद'},
    'mod_diesel_purchase_d': {'en': 'Record diesel purchases with amount, rate, and auto-calculated liters.', 'hi': 'राशि, दर और स्वतः गणना किए गए लीटर के साथ डीजल खरीद दर्ज करें।'},

    'mod_fert_reg_t': {'en': 'Fertilizer Register', 'hi': 'खाद रजिस्टर'},
    'mod_fert_reg_d': {'en': 'View and filter the master list of all fertilizer purchases with bills.', 'hi': 'बिल सहित सभी खाद खरीद की मुख्य सूची देखें।'},
    'mod_med_reg_t': {'en': 'Medicine Register', 'hi': 'दवाई रजिस्टर'},
    'mod_med_reg_d': {'en': 'View and filter the master list of all medicine transactions with bills.', 'hi': 'बिल सहित सभी दवाई खरीद की मुख्य सूची देखें।'},
    'mod_weed_reg_t': {'en': 'Weedicide Register', 'hi': 'खरपतवारनाशी रजिस्टर'},
    'mod_weed_reg_d': {'en': 'View and filter the master list of all weedicide transactions with bills.', 'hi': 'बिल सहित सभी खरपतवारनाशी खरीद की सूची देखें।'},
    'mod_sugarcane_reg_t': {'en': 'Sugarcane Register', 'hi': 'गन्ना रजिस्टर'},
    'mod_sugarcane_reg_d': {'en': 'View and filter the master list of all sugarcane entries with receipts.', 'hi': 'रसीद सहित सभी गन्ना प्रविष्टियों की मुख्य सूची देखें।'},
    'mod_diesel_reg_t': {'en': 'Diesel Register', 'hi': 'डीजल रजिस्टर'},
    'mod_diesel_reg_d': {'en': 'View all diesel purchases with totals, liters, and uploaded bills.', 'hi': 'कुल राशि, लीटर और बिल सहित सभी डीजल खरीद देखें।'},
    'mod_farmer_dues_t': {'en': 'Farmer Dues', 'hi': 'किसान बकाया'},
    'mod_farmer_dues_d': {'en': 'Dues saved from Crop Reports. Search by farmer and mark them paid or pending.', 'hi': 'फसल रिपोर्ट से सहेजे गए बकाया देखें और भुगतान चिह्नित करें।'},

    # Auth / Login
    'sign_in': {'en': 'Sign In', 'hi': 'लॉग इन'},
    'first_admin': {'en': 'First Admin', 'hi': 'प्रथम एडमिन'},
    'reset_pw': {'en': 'Reset PW', 'hi': 'पासवर्ड रीसेट'},
    'username': {'en': 'Username', 'hi': 'उपयोगकर्ता नाम'},
    'keep_signed_in': {'en': 'Keep signed in (12h)', 'hi': '12 घंटे तक लॉग इन रहें'},
    'forgot_pw': {'en': 'Forgot password?', 'hi': 'पासवर्ड भूल गए?'},
    'sign_in_btn': {'en': 'Sign In to Dashboard', 'hi': 'डैशबोर्ड में लॉग इन करें'},
    'mobile_number': {'en': 'Mobile Number (10 digits)', 'hi': 'मोबाइल नंबर (10 अंक)'},
    'confirm_password': {'en': 'Confirm Password', 'hi': 'पासवर्ड की पुष्टि करें'},
    'reset_pw_btn': {'en': 'Reset Password', 'hi': 'पासवर्ड बदलें'},
    'db_connected': {'en': 'DB: Connected', 'hi': 'डेटाबेस: जुड़ा हुआ'},
    'db_offline': {'en': 'DB: Offline', 'hi': 'डेटाबेस: ऑफ़लाइन'},
    'auth_sub_signin': {'en': 'Authorized user sign-in for field records & reports.', 'hi': 'खेत के रिकॉर्ड और रिपोर्ट देखने के लिए लॉग इन करें।'},
    'auth_sub_forgot': {'en': 'Verify your registered username & 10-digit phone to reset your password.', 'hi': 'पासवर्ड बदलने के लिए अपना नाम और 10 अंकों का मोबाइल नंबर सत्यापित करें।'},
    'auth_sub_signup_admin': {'en': 'Create the first Admin account in the ledger directory.', 'hi': 'सिस्टम के लिए पहला एडमिन खाता बनाएँ।'},
    'admin_only_note': {'en': 'New user accounts are created by an Admin only.', 'hi': 'नए उपयोगकर्ता खाते केवल एडमिन द्वारा बनाए जाते हैं।'},
    'back_to_signin': {'en': 'Back to Sign In', 'hi': 'लॉग इन पर वापस जाएँ'},
    'new_pw_label': {'en': 'New Password', 'hi': 'नया पासवर्ड'},
    'pillar_reports': {'en': 'Crop, sugarcane & P&L ledgers', 'hi': 'फसल, गन्ना और लाभ-हानि खाते'},
    'pillar_inputs': {'en': 'Fertilizer, diesel & purchase bills', 'hi': 'खाद, डीजल और खरीद बिल'},
    'pillar_machinery': {'en': 'Tractor logs, thresher & labour pay', 'hi': 'ट्रैक्टर, थ्रेशर और मजदूरी हिसाब'},

    # Admin Panel
    'user_dir_title': {'en': 'User Directory (public.user_name)', 'hi': 'उपयोगकर्ता सूची (public.user_name)'},
    'create_new_user': {'en': 'Create New User', 'hi': 'नया उपयोगकर्ता बनाएँ'},
    'reset_my_pw': {'en': 'Reset My Password', 'hi': 'मेरा पासवर्ड बदलें'},
    'close': {'en': 'Close', 'hi': 'बंद करें'},
    'cancel': {'en': 'Cancel', 'hi': 'रद्द करें'},
    'save': {'en': 'Save', 'hi': 'सहेजें'},
    'permissions': {'en': 'Permissions', 'hi': 'अनुमतियाँ'},
    'delete': {'en': 'Delete', 'hi': 'हटाएँ'},

    # Diesel Pages
    'diesel_add_title': {'en': 'Add Diesel Purchase', 'hi': 'डीजल खरीद जोड़ें'},
    'diesel_edit_title': {'en': 'Edit Diesel Purchase', 'hi': 'डीजल खरीद सुधारें'},
    'diesel_add_sub': {'en': 'Enter new diesel purchase details', 'hi': 'नई डीजल खरीद का विवरण दर्ज करें'},
    'diesel_edit_sub': {'en': 'Update purchase details', 'hi': 'डीजल खरीद का विवरण अपडेट करें'},
    'diesel_list_title': {'en': 'Diesel Purchases', 'hi': 'डीजल खरीद सूची'},
    'diesel_list_sub': {'en': 'All diesel purchase records', 'hi': 'सभी डीजल खरीद का रिकॉर्ड'},
    'add_purchase': {'en': 'Add Purchase', 'hi': 'खरीद जोड़ें'},
    'update_purchase': {'en': 'Update Purchase', 'hi': 'खरीद अपडेट करें'},
    'total_records': {'en': 'Total Records', 'hi': 'कुल प्रविष्टियाँ'},
    'total_amount': {'en': 'Total Amount', 'hi': 'कुल राशि'},
    'total_liters': {'en': 'Total Liters', 'hi': 'कुल लीटर'},
    'date_label': {'en': 'Date', 'hi': 'तारीख'},
    'product_label': {'en': 'Product', 'hi': 'उत्पाद'},
    'amount_rs_label': {'en': 'Amount (₹)', 'hi': 'राशि (₹)'},
    'rate_per_l_label': {'en': 'Rate (₹/L)', 'hi': 'दर (₹/लीटर)'},
    'liters_label': {'en': 'Liters', 'hi': 'लीटर'},
    'auto_liters_label': {'en': 'Total Liters (Auto-calculated)', 'hi': 'कुल लीटर (स्वतः गणना)'},
    'entered_by_label': {'en': 'Entered By', 'hi': 'प्रविष्टिकर्ता'},
    'entered_at_label': {'en': 'Entered At', 'hi': 'प्रविष्टि समय'},
    'bill_image_label': {'en': 'Bill Image', 'hi': 'बिल फोटो'},
    'view_bill': {'en': 'View', 'hi': 'देखें'},
    'actions_label': {'en': 'Actions', 'hi': 'कार्रवाई'},
    'confirm': {'en': 'Confirm', 'hi': 'पुष्टि करें'},
    'no_diesel_yet': {'en': 'No diesel purchases yet.', 'hi': 'अभी कोई डीजल खरीद दर्ज नहीं है।'},

    # Tractor Operation Page
    'tractor_page_title': {'en': 'Tractor Operation', 'hi': 'ट्रैक्टर संचालन'},
    'tractor_page_sub': {'en': 'Tractor Operation Entry — Record timing, rates & reasons', 'hi': 'ट्रैक्टर संचालन प्रविष्टि — समय, दर और कारण दर्ज करें'},
    'tractor_edit_entry': {'en': 'Edit Entry', 'hi': 'प्रविष्टि सुधारें'},
    'tractor_new_entry': {'en': 'New Entry', 'hi': 'नई प्रविष्टि'},
    'tractor_required_note': {'en': 'All fields marked * are required', 'hi': '* चिह्नित सभी फ़ील्ड आवश्यक हैं'},
    'tractor_farmer': {'en': 'Sharecropper Name', 'hi': 'बटाईदार का नाम'},
    'tractor_crop': {'en': 'Crop', 'hi': 'फसल'},
    'tractor_start': {'en': 'Start Time', 'hi': 'प्रारंभ समय'},
    'tractor_stop': {'en': 'Stop Time', 'hi': 'समाप्ति समय'},
    'tractor_rate': {'en': 'Rate (₹/Hr)', 'hi': 'दर (₹/घंटा)'},
    'tractor_reason': {'en': 'Reason', 'hi': 'कारण'},
    'tractor_duration': {'en': 'Duration', 'hi': 'समय'},
    'tractor_amount': {'en': 'Amount', 'hi': 'राशि'},
    'tractor_save': {'en': 'Save', 'hi': 'सहेजें'},
    'tractor_update': {'en': 'Update', 'hi': 'अपडेट करें'},
    'tractor_reset': {'en': 'Reset', 'hi': 'रीसेट करें'},
    'tractor_prev_entries': {'en': 'Previous Entries', 'hi': 'पिछली प्रविष्टियाँ'},
    'tractor_edit_btn': {'en': 'Edit', 'hi': 'सुधारें'},
    'tractor_no_entries': {'en': 'No entries found', 'hi': 'कोई प्रविष्टि नहीं मिली'},

    # Demo View-Only Mode
    'demo_cat_label': {'en': 'Demo (View Only All)', 'hi': 'डेमो (केवल देखें - सभी फ़ील्ड)'},
    'demo_banner_title': {'en': 'View-Only Demo Mode', 'hi': 'केवल देखने के लिए डेमो मोड'},
    'demo_banner_sub': {'en': 'You can view all reports, entry forms, and registers. Adding, editing, or deleting records is disabled.', 'hi': 'आप सभी रिपोर्ट्स, फ़ॉर्म और रजिस्टर देख सकते हैं। नया डेटा जोड़ना, बदलना या हटाना बंद है।'},
    'demo_readonly_msg': {'en': 'Demo account is View-Only. Creating, editing, or deleting records is disabled.', 'hi': 'डेमो खाता केवल देखने के लिए है। रिकॉर्ड जोड़ना, बदलना या हटाना अनुमति नहीं है।'},

    # Financial Year
    'agri_fy_kpi': {'en': 'Agriculture FY', 'hi': 'कृषि वित्तीय वर्ष'},
    'fy_settings_nav': {'en': 'Financial Year', 'hi': 'वित्तीय वर्ष'},
    'fy_settings_title': {'en': 'Define & Auto-Set Agriculture Financial Year', 'hi': 'कृषि वित्तीय वर्ष सेटिंग्स'},
}

def get_current_lang():
    lang = (session.get('lang') or request.cookies.get('agri_lang') or 'en').strip().lower()
    return lang if lang in SUPPORTED_LANGUAGES else 'en'

def translate_text(key, default=None):
    lang = get_current_lang()
    entry = TRANSLATIONS.get(key)
    if entry:
        return entry.get(lang) or entry.get('en') or (default if default is not None else key)
    return default if default is not None else key

def is_demo_user():
    if not session.get('user_id'):
        return False
    return _normalize_category(session.get('user_category') or session.get('role') or 'User') == 'Demo'

def get_current_user():
    if not session.get('user_id'):
        return None
    user_category = _normalize_category(session.get('user_category') or session.get('role') or 'User')
    if user_category == 'Demo':
        permissions = ','.join(ALL_PERMISSION_KEYS)
    else:
        permissions = session.get('permissions') or ('all' if user_category == 'Admin' else 'entries,reports')
    perms = {p.strip().lower() for p in permissions.split(',') if p.strip()}
    return {
        'id': session.get('user_id'),
        'sl_no': session.get('user_id'),
        'username': session.get('username', ''),
        'full_name': session.get('username', 'User'),
        'user_category': user_category,
        'role': user_category,
        'phone': session.get('phone', ''),
        'permissions': permissions,
        'is_admin': user_category.lower() == 'admin' or ('all' in perms and user_category.lower() != 'demo'),
        'is_demo': user_category == 'Demo',
    }

@app.context_processor
def inject_template_variables():
    fy_cfg = get_fy_settings()
    return {
        'datetime': datetime,
        'db_connected': check_db_connection(),
        'now': datetime.now,
        'current_year': datetime.now().year,
        'format_currency': format_currency,
        'format_number': format_number,
        'fy_settings': fy_cfg,
        'fy_months': FY_MONTHS,
        'current_agri_fy': fy_summary('agri', settings=fy_cfg),
        'current_sugarcane_fy': fy_summary('sugarcane', settings=fy_cfg),
        'fy_options_agri': fy_options('agri'),
        'fy_options_sugarcane': fy_options('sugarcane'),
        'current_user': get_current_user(),
        'csrf_token': get_csrf_token(),
        'can_access': _user_has_permission,
        'permission_groups': PERMISSION_GROUPS,
        'all_permission_keys': ALL_PERMISSION_KEYS,
        'all_categories': ALL_CATEGORIES,
        'is_demo': is_demo_user(),
        'lang': get_current_lang(),
        't': translate_text,
    }

# ================================================
# DATABASE
# ================================================
def get_db_connection():
    try:
        if DATABASE_URL:
            dsn = DATABASE_URL
            if dsn.startswith("postgres://"):
                dsn = "postgresql://" + dsn[len("postgres://"):]
            if "sslmode=" not in dsn and (DB_SSLMODE or ("localhost" not in dsn and "127.0.0.1" not in dsn)):
                sep = "&" if "?" in dsn else "?"
                dsn = f"{dsn}{sep}sslmode={DB_SSLMODE or 'require'}"
            conn = psycopg2.connect(dsn, connect_timeout=10)
        else:
            cfg = dict(DB_CONFIG)
            host_str = str(cfg.get("host", "") or "").lower()
            if DB_SSLMODE:
                cfg["sslmode"] = DB_SSLMODE
            elif host_str not in ("localhost", "127.0.0.1", ""):
                if "supabase" in host_str or "render.com" in host_str:
                    cfg["sslmode"] = "require"
                else:
                    cfg["sslmode"] = "prefer"
            conn = psycopg2.connect(connect_timeout=10, **cfg)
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
    return any(p in c for p in ['chana', 'चना', 'चने', 'channa', 'chan'])

def is_paddy_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['paddy', 'धान', 'dhaan', 'dhan', 'rice', 'चावल'])

def is_moong_crop(crop_name):
    if not crop_name: return False
    c = str(crop_name).lower().strip()
    return any(p in c for p in ['moong', 'मूंग', 'मूँग', 'मुंग', 'mung', 'moog'])

def calculate_seed_return(crop_name, seed_qty):
    try:
        if not seed_qty: return 0
        qty = float(seed_qty)
        if is_wheat_crop(crop_name): return qty * 1.5
        if is_chana_crop(crop_name): return qty * 1.5
        if is_paddy_crop(crop_name) or is_moong_crop(crop_name): return qty * 2
        # Other seed crops (Urad, Tuar, Soybean, Maize, Masoor, etc.) also return double (2x)
        return qty * 2
    except Exception:
        return float(seed_qty) * 2 if seed_qty else 0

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
# PLAYWRIGHT LAUNCH & HTML-TO-PDF HELPERS
# ================================================
def _find_playwright_chromium_exe():
    for cmd in ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'):
        found = shutil.which(cmd)
        if found and os.path.isfile(found):
            return found

    for static_path in (
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
        '/usr/bin/google-chrome',
        '/usr/bin/google-chrome-stable',
    ):
        if os.path.isfile(static_path):
            return static_path

    cache_roots = []
    env_pw = os.environ.get('PLAYWRIGHT_BROWSERS_PATH', '').strip()
    if env_pw:
        cache_roots.append(env_pw)
    cache_roots.extend([
        '/opt/render/.cache/ms-playwright',
        os.path.expanduser('~/.cache/ms-playwright'),
    ])
    for root in cache_roots:
        if not root or not os.path.isdir(root):
            continue
        for pat in (
            os.path.join(root, 'chromium*', 'chrome-linux*', 'chrome'),
            os.path.join(root, 'chromium_headless_shell*', 'chrome-headless-shell-linux*', 'chrome-headless-shell'),
            os.path.join(root, 'chromium_headless_shell*', 'chrome-linux*', 'headless_shell'),
        ):
            for match in sorted(glob.glob(pat), reverse=True):
                if os.path.isfile(match):
                    return match
    return None


def _launch_playwright_browser(p):
    launch_args = ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
    try:
        return p.chromium.launch(args=launch_args)
    except Exception as first_err:
        exe = _find_playwright_chromium_exe()
        if exe:
            try:
                return p.chromium.launch(executable_path=exe, args=launch_args)
            except Exception as second_err:
                logger.warning(f"Playwright launch with {exe} failed: {second_err}")
                return None
        logger.warning(f"Playwright browser unavailable, using ReportLab fallback: {first_err}")
        return None


def _render_html_to_pdf_via_playwright(
    html,
    format='A4',
    landscape=False,
    width=None,
    height=None,
    margin=None,
    viewport=None,
):
    if not PLAYWRIGHT_AVAILABLE:
        return None
    try:
        with sync_playwright() as p:
            browser = _launch_playwright_browser(p)
            if not browser:
                return None
            try:
                page = browser.new_page()
                if viewport:
                    page.set_viewport_size(viewport)
                page.set_content(html, wait_until='domcontentloaded')
                try:
                    page.evaluate("() => document.fonts && document.fonts.ready")
                except Exception:
                    pass
                pdf_kwargs = {'print_background': True}
                if margin:
                    pdf_kwargs['margin'] = margin
                if width and height:
                    pdf_kwargs['width'] = width
                    pdf_kwargs['height'] = height
                else:
                    pdf_kwargs['format'] = format
                    pdf_kwargs['landscape'] = landscape
                return page.pdf(**pdf_kwargs)
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Playwright HTML-to-PDF failed, falling back to ReportLab: {e}")
        return None

# ================================================
# AUTHENTICATION & ACCESS CONTROL (public.user_name)
# ================================================
DEFAULT_PERMISSIONS_BY_CATEGORY = {
    'Admin': 'all',
    'User': 'entries,reports',
    'Demo': 'all_view',
}
SIGNUP_CATEGORIES = ('User',)
ALL_CATEGORIES = ('Admin', 'User', 'Demo')

def _normalize_category(raw_cat):
    val = str(raw_cat or 'User').strip().lower()
    if val in ('admin', 'administrator'):
        return 'Admin'
    if val in ('demo', 'viewer', 'readonly', 'read-only'):
        return 'Demo'
    return 'User'

def hash_user_password(password):
    # pbkdf2:sha256:600000 + 8-char salt = ~93 chars, fits within user_name.password_u VARCHAR(255)
    return generate_password_hash(password, method='pbkdf2:sha256:600000', salt_length=8)

def verify_user_password(stored_value, provided_password):
    if not stored_value or not provided_password:
        return False, False
    stored_str = str(stored_value)
    if stored_str.startswith(('pbkdf2:', 'scrypt:', '$')):
        return check_password_hash(stored_str, provided_password), False
    # Legacy plaintext row in public.user_name -> verify constant-time & upgrade to hash on login
    return hmac.compare_digest(stored_str, provided_password), True

def normalize_phone_10(raw_phone):
    digits = re.sub(r'\D', '', str(raw_phone or ''))
    if len(digits) == 12 and digits.startswith('91'):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith('0'):
        digits = digits[1:]
    if len(digits) != 10:
        return None
    return digits

def ensure_user_tables(conn):
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS public.user_name (
                    sl_no SERIAL PRIMARY KEY,
                    user_name VARCHAR(200) NOT NULL,
                    password_u VARCHAR(255) NOT NULL,
                    user_category VARCHAR(100),
                    phone NUMERIC(10,0),
                    permissions VARCHAR)""")
    cur.execute("ALTER TABLE public.user_name ADD COLUMN IF NOT EXISTS user_category VARCHAR(100)")
    cur.execute("ALTER TABLE public.user_name ADD COLUMN IF NOT EXISTS phone NUMERIC(10,0)")
    cur.execute("ALTER TABLE public.user_name ADD COLUMN IF NOT EXISTS permissions VARCHAR")
    try:
        cur.execute("SAVEPOINT sp_pw_col")
        cur.execute("""SELECT character_maximum_length
                       FROM information_schema.columns
                       WHERE table_schema = 'public' AND table_name = 'user_name' AND column_name = 'password_u'""")
        col_row = cur.fetchone()
        if col_row and col_row[0] is not None and int(col_row[0]) < 255:
            cur.execute("ALTER TABLE public.user_name ALTER COLUMN password_u TYPE VARCHAR(255)")
        cur.execute("RELEASE SAVEPOINT sp_pw_col")
    except Exception as col_err:
        cur.execute("ROLLBACK TO SAVEPOINT sp_pw_col")
        logger.warning(f"password_u column widen skipped: {col_err}")
    cur.execute("""CREATE TABLE IF NOT EXISTS public.password_reset_attempts (
                    id SERIAL PRIMARY KEY,
                    user_name VARCHAR(200) NOT NULL,
                    client_ip VARCHAR(64) NOT NULL,
                    attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    conn.commit()
    cur.close()

def is_first_user_signup():
    if ADMIN_PASSWORD:
        return False
    conn = get_db_connection()
    if not conn:
        return False
    try:
        ensure_user_tables(conn)
        cur = conn.cursor()
        cur.execute("""SELECT COUNT(*) FROM public.user_name
                       WHERE LOWER(TRIM(COALESCE(user_category, ''))) = 'admin'
                          OR LOWER(TRIM(COALESCE(permissions, ''))) = 'all'""")
        admin_count = cur.fetchone()[0] or 0
        cur.close()
        return admin_count == 0
    except Exception as e:
        logger.error(f"is_first_user_signup error: {e}")
        return False
    finally:
        conn.close()

def _safe_next_url(target):
    if not target:
        return url_for('home')
    target = str(target).strip()
    if not target.startswith('/') or target.startswith('//') or '\\' in target:
        return url_for('home')
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme or parsed.netloc:
        return url_for('home')
    return target

PERMISSION_GROUPS = [
    {
        'id': 'reports',
        'title': 'Analytics & Reports',
        'items': [
            ('crop_report', 'Crop Report'),
            ('sugarcane_report', 'Sugarcane Report'),
            ('labour_payment_report', 'Labour Payment Report'),
            ('expenses_report', 'Expenses Report'),
            ('daily_tractor_report', 'Daily Tractor Report'),
            ('sugarcane_transport_report', 'Sugarcane Transport Report'),
            ('tractor_running_time', 'Tractor Running Time'),
            ('profit_loss', 'Profit & Loss'),
        ],
    },
    {
        'id': 'entries',
        'title': 'Data Entry Forms',
        'items': [
            ('tractor_entry', 'Tractor Entry'),
            ('daily_tractor', 'Daily Tractor'),
            ('threshar_entry', 'Thresher Entry'),
            ('seed_distribution', 'Seed Distribution'),
            ('crop_production', 'Crop Production'),
            ('fertilizer_purchase', 'Fertilizer Purchase'),
            ('fertilizer_usage', 'Fertilizer Usage'),
            ('medicine_purchase', 'Medicine Purchase'),
            ('medicine_usage', 'Medicine Usage'),
            ('weedicide_purchase', 'Weedicide Purchase'),
            ('weedicide_usage', 'Weedicide Usage'),
            ('sold_crop', 'Sold Crop'),
            ('labour_payment', 'Labour Payment'),
            ('expenses_entry', 'Expenses Entry'),
            ('sugarcane_entry', 'Sugarcane Entry'),
            ('sugarcane_transport', 'Sugarcane Transport'),
            ('diesel_purchase', 'Diesel Purchase'),
        ],
    },
    {
        'id': 'registers',
        'title': 'Registers & Payments',
        'items': [
            ('fertilizer_register', 'Fertilizer Register'),
            ('medicine_register', 'Medicine Register'),
            ('weedicide_register', 'Weedicide Register'),
            ('sugarcane_register', 'Sugarcane Register'),
            ('diesel_register', 'Diesel Register'),
            ('farmer_dues', 'Farmer Dues'),
            ('payments', 'Record Payments / Dues Status'),
        ],
    },
]

REPORT_PERM_KEYS = [k for k, _ in PERMISSION_GROUPS[0]['items']]
ENTRY_PERM_KEYS = [k for k, _ in PERMISSION_GROUPS[1]['items']]
REGISTER_PERM_KEYS = [k for k, _ in PERMISSION_GROUPS[2]['items']]
ALL_PERMISSION_KEYS = REPORT_PERM_KEYS + ENTRY_PERM_KEYS + REGISTER_PERM_KEYS
PERMISSION_LABELS = {k: label for g in PERMISSION_GROUPS for k, label in g['items']}

def _expand_permissions(raw_perms, user_category='User'):
    cat = (user_category or '').strip().lower()
    tokens = {p.strip().lower() for p in str(raw_perms or '').split(',') if p.strip()}
    if cat == 'demo':
        return set(ALL_PERMISSION_KEYS) | {'entries', 'reports', 'payments'}
    if cat == 'admin' or 'all' in tokens:
        return set(ALL_PERMISSION_KEYS) | {'all', 'entries', 'reports', 'payments'}
    expanded = set()
    if 'reports' in tokens:
        expanded.update(REPORT_PERM_KEYS)
        expanded.add('reports')
    if 'entries' in tokens:
        expanded.update(ENTRY_PERM_KEYS)
        expanded.update(k for k in REGISTER_PERM_KEYS if k != 'farmer_dues')
        expanded.add('entries')
    if 'payments' in tokens:
        expanded.add('payments')
        expanded.add('farmer_dues')
    for tok in tokens:
        if tok in PERMISSION_LABELS:
            expanded.add(tok)
    return expanded

def _user_has_permission(required_perm):
    expanded = _expand_permissions(session.get('permissions') or '', session.get('user_category') or 'User')
    if 'all' in expanded:
        return True
    if isinstance(required_perm, (list, tuple, set)):
        return any(str(p).lower() in expanded for p in required_perm)
    return str(required_perm).lower() in expanded

PUBLIC_ENDPOINTS = {'landing', 'api_weather', 'api_weather_geocode', 'api_weather_reverse', 'login', 'signup', 'forgot_password', 'reset_password', 'set_language', 'health_check', 'pwa_manifest', 'pwa_sw', 'pwa_icon'}
ADMIN_ENDPOINTS = {'admin_create_user', 'admin_update_user', 'admin_reset_user_password', 'admin_delete_user', 'admin_fy_settings'}
DEMO_ALLOWED_POST_ENDPOINTS = {'logout', 'sugarcane_report', 'crop_report', 'tractor_entries_pdf'}

@app.route("/set-language/<lang_code>")
def set_language(lang_code):
    chosen = (lang_code or 'en').strip().lower()
    if chosen not in SUPPORTED_LANGUAGES:
        chosen = 'en'
    session['lang'] = chosen
    target = request.args.get('next')
    if not target and request.referrer:
        ref = urllib.parse.urlparse(request.referrer)
        target = ref.path + (f"?{ref.query}" if ref.query else "")
    resp = redirect(_safe_next_url(target))
    resp.set_cookie('agri_lang', chosen, max_age=365 * 24 * 3600, samesite='Lax')
    return resp

ENDPOINT_PERMISSION_MAP = {
    # Reports
    'crop_report': 'crop_report',
    'download_crop_pdf': ('crop_report', 'farmer_dues'),
    'sugarcane_report': 'sugarcane_report',
    'download_sugarcane_pdf': 'sugarcane_report',
    'labour_payment_report': 'labour_payment_report',
    'expenses_report': 'expenses_report',
    'daily_tractor_report': 'daily_tractor_report',
    'download_daily_tractor_pdf': 'daily_tractor_report',
    'send_whatsapp_tractor': ('daily_tractor_report', 'daily_tractor'),
    'tractor_whatsapp_receipt_image': ('daily_tractor_report', 'daily_tractor'),
    'tractor_running_time': 'tractor_running_time',
    'sugarcane_transport_report': 'sugarcane_transport_report',
    'download_transport_report_pdf': 'sugarcane_transport_report',
    'send_whatsapp_sugarcane_transport': ('sugarcane_transport_report', 'sugarcane_transport'),
    'record_transport_payment': 'payments',
    'profit_loss': 'profit_loss',
    'download_profit_loss_pdf': 'profit_loss',
    # Entries
    'tractor_form': 'tractor_entry',
    'insert_tractor': 'tractor_entry',
    'update_tractor': 'tractor_entry',
    'tractor_daily_form': 'daily_tractor',
    'insert_tractor_daily': 'daily_tractor',
    'update_tractor_daily': 'daily_tractor',
    'tractor_entries_pdf': 'daily_tractor',
    'threshar_form': 'threshar_entry',
    'insert_threshar': 'threshar_entry',
    'seed_form': 'seed_distribution',
    'insert_seed': 'seed_distribution',
    'crop_form': 'crop_production',
    'insert_crop_production': 'crop_production',
    'fertilizer_purchase_form': 'fertilizer_purchase',
    'insert_fertilizer_purchase': 'fertilizer_purchase',
    'initialize_stock': 'fertilizer_purchase',
    'update_stock_manual': 'fertilizer_purchase',
    'view_stock': ('fertilizer_purchase', 'fertilizer_usage', 'fertilizer_register'),
    'get_fertilizer_price': ('fertilizer_purchase', 'fertilizer_usage'),
    'fertilizer_uses_form': 'fertilizer_usage',
    'insert_fertilizer_uses': 'fertilizer_usage',
    'medicine_purchase_form': 'medicine_purchase',
    'insert_medicine_purchase': 'medicine_purchase',
    'initialize_medicine_stock_route': 'medicine_purchase',
    'get_medicine_purchase_details': ('medicine_purchase', 'medicine_usage'),
    'medicine_uses_form': 'medicine_usage',
    'insert_medicine_uses': 'medicine_usage',
    'weedicide_purchase_form': 'weedicide_purchase',
    'insert_weedicide_purchase': 'weedicide_purchase',
    'weedicide_uses_form': 'weedicide_usage',
    'insert_weedicide_uses': 'weedicide_usage',
    'sold_crop_form': 'sold_crop',
    'insert_sold_crop': 'sold_crop',
    'labour_payment_form': 'labour_payment',
    'insert_labour_payment': 'labour_payment',
    'expenses_form': 'expenses_entry',
    'insert_expenses': 'expenses_entry',
    'sugarcane_form': 'sugarcane_entry',
    'insert_sugarcane_n': 'sugarcane_entry',
    'sugarcane_transport_form': 'sugarcane_transport',
    'insert_sugarcane_transport': 'sugarcane_transport',
    'update_sugarcane_transport': ('sugarcane_transport', 'sugarcane_transport_report'),
    'diesel_add': 'diesel_purchase',
    'add_purchase_route': 'diesel_purchase',
    'diesel_edit': 'diesel_purchase',
    'diesel_delete': 'diesel_purchase',
    # Registers & Payments
    'fertilizer_purchase_list': 'fertilizer_register',
    'medicine_purchase_list': 'medicine_register',
    'weedicide_purchase_list': 'weedicide_register',
    'sugarcane_list': 'sugarcane_register',
    'diesel_index': 'diesel_register',
    'uploaded_file': ('diesel_register', 'diesel_purchase'),
    'farmer_dues': 'farmer_dues',
    'record_payment': 'payments',
    'farmer_due_status': 'payments',
    'delete_farmer_due_payment': 'payments',
    'delete_farmer_due': 'payments',
}

def _sync_session_permissions():
    uid = session.get('user_id')
    if not isinstance(uid, int):
        return
    conn = get_db_connection()
    if not conn:
        return
    try:
        cur = conn.cursor()
        cur.execute("SELECT user_category, permissions FROM public.user_name WHERE sl_no = %s LIMIT 1", (uid,))
        row = cur.fetchone()
        cur.close()
        if row:
            cat = _normalize_category(row[0])
            perms = (row[1] or '').strip()
            if cat == 'Admin' and not perms:
                perms = 'all'
            elif cat == 'Demo':
                perms = ','.join(ALL_PERMISSION_KEYS)
            session['user_category'] = cat
            session['permissions'] = perms
    except Exception as e:
        logger.debug(f"Session permission sync skipped: {e}")
    finally:
        conn.close()

@app.before_request
def require_authentication():
    if request.endpoint in PUBLIC_ENDPOINTS or request.path.startswith('/api/weather'):
        return None
    if request.endpoint == 'static' and not request.path.startswith('/static/uploads/'):
        return None
    if not session.get('user_id'):
        if request.endpoint == 'home' and request.method == 'GET':
            return None
        if request.path.startswith('/get_') or request.accept_mimetypes.best == 'application/json':
            return jsonify({'error': 'Authentication required'}), 401
        next_target = request.full_path.rstrip('?') if request.query_string else request.path
        return redirect(url_for('login', next=next_target))

    _sync_session_permissions()

    if request.endpoint in ADMIN_ENDPOINTS and not _user_has_permission('all'):
        flash("Administrator access is required for user management.", "error")
        return redirect(url_for('home'))

    if is_demo_user():
        is_mutating_method = request.method in ('POST', 'PUT', 'PATCH', 'DELETE')
        is_allowed_demo_post = request.endpoint in DEMO_ALLOWED_POST_ENDPOINTS
        is_edit_get = (
            request.endpoint == 'diesel_edit'
            or (request.endpoint in ('tractor_form', 'tractor_daily_form') and request.args.get('edit'))
        )
        if (is_mutating_method and not is_allowed_demo_post) or is_edit_get:
            if request.path.startswith('/get_') or request.accept_mimetypes.best == 'application/json':
                return jsonify({'error': translate_text('demo_readonly_msg')}), 403
            flash(translate_text('demo_readonly_msg'), "warning")
            ref_target = None
            if request.referrer:
                ref_parsed = urllib.parse.urlparse(request.referrer)
                ref_target = ref_parsed.path + (f"?{ref_parsed.query}" if ref_parsed.query else "")
            if is_edit_get and request.endpoint in ('tractor_form', 'tractor_daily_form'):
                return redirect(url_for(request.endpoint))
            if is_edit_get and request.endpoint == 'diesel_edit':
                return redirect(url_for('diesel_index'))
            return redirect(_safe_next_url(ref_target or url_for('home')))

    required_perm = ENDPOINT_PERMISSION_MAP.get(request.endpoint)
    if required_perm and not _user_has_permission(required_perm):
        if request.path.startswith('/get_') or request.accept_mimetypes.best == 'application/json':
            return jsonify({'error': 'Permission denied'}), 403
        label = PERMISSION_LABELS.get(required_perm[0] if isinstance(required_perm, tuple) else required_perm, 'this page')
        flash(f"Access denied: you do not have permission for '{label}'. Ask an Admin to grant access.", "error")
        return redirect(url_for('home'))

    return None

@app.after_request
def inject_demo_readonly_ui(response):
    try:
        if not is_demo_user():
            return response
        if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint in ('home',):
            return response
        ctype = (response.content_type or '').lower()
        if 'text/html' not in ctype or response.status_code != 200 or response.direct_passthrough:
            return response
        html = response.get_data(as_text=True)
        if 'data-demo-readonly-bar' in html or '</body>' not in html.lower():
            return response
        banner_title = translate_text('demo_banner_title', 'View-Only Demo Mode')
        banner_sub = translate_text('demo_banner_sub', 'You can view all reports, entry forms, and registers. Adding, editing, or deleting records is disabled.')
        snippet = (
            '\n<div data-demo-readonly-bar="1" style="background:#EFF6FF;border:1px solid #BFDBFE;color:#1E3A8A;'
            'padding:10px 16px;font-family:sans-serif;font-size:13px;display:flex;align-items:center;'
            'justify-content:center;gap:8px;text-align:center;flex-wrap:wrap;">'
            f'<strong>{banner_title}:</strong> <span>{banner_sub}</span>'
            '</div>\n'
            '<script>\n'
            '(function(){\n'
            '  var bar=document.querySelector("[data-demo-readonly-bar]");\n'
            '  if(bar && document.body && document.body.firstChild!==bar){document.body.insertBefore(bar, document.body.firstChild);}\n'
            '  var allowed=["/crop_report","/sugarcane_report","/tractor_entries_pdf","/logout"];\n'
            '  document.querySelectorAll("form").forEach(function(f){\n'
            '    var m=(f.getAttribute("method")||"GET").toUpperCase();\n'
            '    var a=(f.getAttribute("action")||window.location.pathname).split("?")[0];\n'
            '    if(m==="POST" && allowed.indexOf(a)===-1){\n'
            '      f.querySelectorAll("button[type=submit],input[type=submit],button:not([type])").forEach(function(b){\n'
            '        b.disabled=true;\n'
            '        b.style.opacity="0.55";\n'
            '        b.style.cursor="not-allowed";\n'
            '        b.title="View-Only Demo Mode";\n'
            '      });\n'
            '    }\n'
            '  });\n'
            '})();\n'
            '</script>\n'
        )
        idx = html.lower().rfind('</body>')
        if idx != -1:
            response.set_data(html[:idx] + snippet + html[idx:])
    except Exception:
        pass
    return response

ENTRY_FORM_ENDPOINTS = {
    'tractor_form',
    'tractor_daily_form',
    'threshar_form',
    'seed_form',
    'crop_form',
    'fertilizer_purchase_form',
    'fertilizer_uses_form',
    'medicine_purchase_form',
    'medicine_uses_form',
    'weedicide_purchase_form',
    'weedicide_uses_form',
    'sold_crop_form',
    'labour_payment_form',
    'expenses_form',
    'sugarcane_form',
    'sugarcane_transport_form',
    'diesel_add',
    'add_purchase_route',
    'diesel_edit',
}

TIME_MANUAL_ENDPOINTS = {
    'tractor_daily_form',
    'tractor_form',
}

@app.after_request
def inject_responsive_viewport_and_layout(response):
    try:
        ctype = (response.content_type or '').lower()
        if 'text/html' not in ctype or response.status_code != 200 or response.direct_passthrough:
            return response
        ep = (request.endpoint or '').lower()
        if 'pdf' in ep or 'image' in ep:
            return response
        html = response.get_data(as_text=True)
        if 'data-agri-responsive' in html:
            return response

        lower_html = html.lower()
        if 'name="viewport"' not in lower_html and "name='viewport'" not in lower_html:
            head_idx = lower_html.find('<head>')
            if head_idx != -1:
                vp_meta = '\n    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">'
                insert_pos = head_idx + len('<head>')
                html = html[:insert_pos] + vp_meta + html[insert_pos:]
                lower_html = html.lower()

        is_entry_form = (request.endpoint or '') in ENTRY_FORM_ENDPOINTS
        is_manual_time_form = (request.endpoint or '') in TIME_MANUAL_ENDPOINTS

        date_style = ''
        date_script = ''
        if is_entry_form:
            date_style = (
                '<style data-agri-ddmmyy="1">\n'
                '.agri-date-wrap { position: relative; display: flex; align-items: center; width: 100%; }\n'
                '.agri-date-wrap > .agri-ddmmyy-display { width: 100% !important; padding-right: 40px !important; font-variant-numeric: tabular-nums; }\n'
                '.agri-date-cal-btn { position: absolute; right: 1px; top: 1px; bottom: 1px; width: 36px; display: flex; align-items: center; justify-content: center; color: #4B5750; pointer-events: none; z-index: 2; }\n'
                '.agri-date-wrap > input.agri-date-native { position: absolute !important; right: 0 !important; top: 0 !important; bottom: 0 !important; width: 40px !important; min-width: 40px !important; max-width: 40px !important; height: 100% !important; padding: 0 !important; margin: 0 !important; border: 0 !important; opacity: 0 !important; cursor: pointer !important; z-index: 3 !important; background: transparent !important; }\n'
                '.agri-date-wrap > input.agri-date-native::-webkit-calendar-picker-indicator { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0; cursor: pointer; }\n'
                '</style>\n'
            )
            date_script = (
                '<script data-agri-ddmmyy="1">\n'
                '(function(){\n'
                '  var protoDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");\n'
                '  function isoToDisplay(iso){\n'
                '    if (!iso || typeof iso !== "string") return "";\n'
                '    var m = /^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(iso.trim());\n'
                '    if (!m) return "";\n'
                '    return m[3] + "/" + m[2] + "/" + m[1].slice(2);\n'
                '  }\n'
                '  function validDate(y, m, d){\n'
                '    if (m < 1 || m > 12 || d < 1 || d > 31) return false;\n'
                '    var dt = new Date(y, m - 1, d);\n'
                '    return dt.getFullYear() === y && dt.getMonth() === (m - 1) && dt.getDate() === d;\n'
                '  }\n'
                '  function parseToIso(raw){\n'
                '    if (!raw || typeof raw !== "string") return null;\n'
                '    var s = raw.trim();\n'
                '    if (!s) return "";\n'
                '    var mIso = /^(\\d{4})[-/](\\d{1,2})[-/](\\d{1,2})$/.exec(s);\n'
                '    if (mIso) {\n'
                '      var y1 = parseInt(mIso[1], 10), mo1 = parseInt(mIso[2], 10), d1 = parseInt(mIso[3], 10);\n'
                '      if (!validDate(y1, mo1, d1)) return null;\n'
                '      return String(y1).padStart(4, "0") + "-" + String(mo1).padStart(2, "0") + "-" + String(d1).padStart(2, "0");\n'
                '    }\n'
                '    var mDmy = /^(\\d{1,2})[/\\-.](\\d{1,2})[/\\-.](\\d{2}|\\d{4})$/.exec(s);\n'
                '    if (mDmy) {\n'
                '      var d2 = parseInt(mDmy[1], 10), mo2 = parseInt(mDmy[2], 10), yRaw = mDmy[3];\n'
                '      var y2 = yRaw.length === 2 ? (parseInt(yRaw, 10) >= 70 ? 1900 + parseInt(yRaw, 10) : 2000 + parseInt(yRaw, 10)) : parseInt(yRaw, 10);\n'
                '      if (!validDate(y2, mo2, d2)) return null;\n'
                '      return String(y2).padStart(4, "0") + "-" + String(mo2).padStart(2, "0") + "-" + String(d2).padStart(2, "0");\n'
                '    }\n'
                '    return null;\n'
                '  }\n'
                '  function enhanceInput(nativeInput){\n'
                '    if (!nativeInput || nativeInput.dataset.agriDdmmyyDone === "1") return;\n'
                '    nativeInput.dataset.agriDdmmyyDone = "1";\n'
                '    var wrap = document.createElement("div");\n'
                '    wrap.className = "agri-date-wrap";\n'
                '    var parent = nativeInput.parentNode;\n'
                '    parent.insertBefore(wrap, nativeInput);\n'
                '    var displayInput = document.createElement("input");\n'
                '    displayInput.type = "text";\n'
                '    displayInput.className = (nativeInput.className ? nativeInput.className + " " : "") + "agri-ddmmyy-display";\n'
                '    if (nativeInput.getAttribute("style")) displayInput.setAttribute("style", nativeInput.getAttribute("style"));\n'
                '    displayInput.placeholder = "dd/mm/yy";\n'
                '    displayInput.setAttribute("inputmode", "numeric");\n'
                '    displayInput.setAttribute("maxlength", "10");\n'
                '    displayInput.setAttribute("autocomplete", "off");\n'
                '    displayInput.setAttribute("aria-label", "Date (dd/mm/yy)");\n'
                '    displayInput.required = nativeInput.required;\n'
                '    displayInput.disabled = nativeInput.disabled;\n'
                '    displayInput.readOnly = nativeInput.readOnly;\n'
                '    nativeInput.required = false;\n'
                '    nativeInput.classList.add("agri-date-native");\n'
                '    nativeInput.tabIndex = -1;\n'
                '    nativeInput._agriDisplay = displayInput;\n'
                '    var calIcon = document.createElement("span");\n'
                '    calIcon.className = "agri-date-cal-btn";\n'
                '    calIcon.setAttribute("aria-hidden", "true");\n'
                '    calIcon.innerHTML = \'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line></svg>\';\n'
                '    if (nativeInput.disabled) nativeInput.style.pointerEvents = "none";\n'
                '    wrap.appendChild(displayInput);\n'
                '    wrap.appendChild(calIcon);\n'
                '    wrap.appendChild(nativeInput);\n'
                '    function syncFromNative(){\n'
                '      var cur = protoDesc.get.call(nativeInput) || "";\n'
                '      displayInput.value = cur ? isoToDisplay(cur) : "";\n'
                '      displayInput.setCustomValidity("");\n'
                '    }\n'
                '    if (protoDesc && protoDesc.configurable) {\n'
                '      Object.defineProperty(nativeInput, "value", {\n'
                '        configurable: true,\n'
                '        get: function(){ return protoDesc.get.call(this); },\n'
                '        set: function(v){\n'
                '          var iso = parseToIso(String(v == null ? "" : v));\n'
                '          protoDesc.set.call(this, iso === null ? String(v || "") : iso);\n'
                '          syncFromNative();\n'
                '        }\n'
                '      });\n'
                '    }\n'
                '    syncFromNative();\n'
                '    if (nativeInput.id) {\n'
                '      document.querySelectorAll(\'label[for="\' + nativeInput.id + \'"]\').forEach(function(lbl){\n'
                '        lbl.addEventListener("click", function(ev){ ev.preventDefault(); if (!displayInput.disabled) displayInput.focus(); });\n'
                '      });\n'
                '    }\n'
                '    displayInput.addEventListener("input", function(e){\n'
                '      var raw = displayInput.value;\n'
                '      var isoDirect = parseToIso(raw);\n'
                '      if (raw.length === 10 && isoDirect && raw.indexOf("-") === 4) {\n'
                '        displayInput.value = isoToDisplay(isoDirect);\n'
                '        protoDesc.set.call(nativeInput, isoDirect);\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      if (e && e.inputType !== "deleteContentBackward" && e.inputType !== "deleteContentForward") {\n'
                '        if (/^\\d+$/.test(raw)) {\n'
                '          var d = raw.slice(0, 6);\n'
                '          if (d.length > 4) displayInput.value = d.slice(0, 2) + "/" + d.slice(2, 4) + "/" + d.slice(4);\n'
                '          else if (d.length > 2) displayInput.value = d.slice(0, 2) + "/" + d.slice(2);\n'
                '        }\n'
                '      }\n'
                '      var trimmed = displayInput.value.trim();\n'
                '      if (!trimmed) {\n'
                '        protoDesc.set.call(nativeInput, "");\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      var parsed = parseToIso(trimmed);\n'
                '      if (parsed) {\n'
                '        protoDesc.set.call(nativeInput, parsed);\n'
                '        displayInput.setCustomValidity("");\n'
                '      }\n'
                '    });\n'
                '    displayInput.addEventListener("blur", function(){\n'
                '      var trimmed = displayInput.value.trim();\n'
                '      if (!trimmed) {\n'
                '        protoDesc.set.call(nativeInput, "");\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      var parsed = parseToIso(trimmed);\n'
                '      if (parsed) {\n'
                '        protoDesc.set.call(nativeInput, parsed);\n'
                '        displayInput.value = isoToDisplay(parsed);\n'
                '        displayInput.setCustomValidity("");\n'
                '        nativeInput.dispatchEvent(new Event("change", { bubbles: true }));\n'
                '      } else {\n'
                '        displayInput.setCustomValidity("Enter date in dd/mm/yy format");\n'
                '      }\n'
                '    });\n'
                '    nativeInput.addEventListener("change", syncFromNative);\n'
                '    nativeInput.addEventListener("click", function(){\n'
                '      if (!this.disabled && typeof this.showPicker === "function") {\n'
                '        try { this.showPicker(); } catch (err) {}\n'
                '      }\n'
                '    });\n'
                '    if (nativeInput.form) {\n'
                '      nativeInput.form.addEventListener("reset", function(){\n'
                '        setTimeout(syncFromNative, 0);\n'
                '      });\n'
                '      if (!nativeInput.form.dataset.agriDdmmyySubmit) {\n'
                '        nativeInput.form.dataset.agriDdmmyySubmit = "1";\n'
                '        nativeInput.form.addEventListener("submit", function(ev){\n'
                '          var ok = true;\n'
                '          this.querySelectorAll("input.agri-date-native").forEach(function(ni){\n'
                '            var disp = ni._agriDisplay;\n'
                '            if (!disp || disp.disabled) return;\n'
                '            var t = disp.value.trim();\n'
                '            if (!t) {\n'
                '              protoDesc.set.call(ni, "");\n'
                '              if (disp.required) { disp.setCustomValidity("Date is required (dd/mm/yy)"); ok = false; }\n'
                '              return;\n'
                '            }\n'
                '            var parsed = parseToIso(t);\n'
                '            if (!parsed) {\n'
                '              disp.setCustomValidity("Enter valid date in dd/mm/yy format");\n'
                '              ok = false;\n'
                '            } else {\n'
                '              protoDesc.set.call(ni, parsed);\n'
                '              disp.value = isoToDisplay(parsed);\n'
                '              disp.setCustomValidity("");\n'
                '            }\n'
                '          });\n'
                '          if (!ok) {\n'
                '            ev.preventDefault();\n'
                '            ev.stopImmediatePropagation();\n'
                '            var bad = this.querySelector("input.agri-ddmmyy-display:invalid");\n'
                '            if (bad && typeof bad.reportValidity === "function") bad.reportValidity();\n'
                '          }\n'
                '        }, true);\n'
                '      }\n'
                '    }\n'
                '  }\n'
                '  function initAll(){\n'
                '    document.querySelectorAll(\'input[type="date"]\').forEach(enhanceInput);\n'
                '  }\n'
                '  initAll();\n'
                '  if (document.readyState === "loading") {\n'
                '    document.addEventListener("DOMContentLoaded", initAll);\n'
                '  }\n'
                '})();\n'
                '</script>\n'
            )

        time_style = ''
        time_script = ''
        if is_manual_time_form:
            time_style = (
                '<style data-agri-time-manual="1">\n'
                '.agri-time-wrap { position: relative; display: flex; align-items: stretch; width: 100%; gap: 4px; }\n'
                '.agri-time-main { position: relative; flex: 1 1 auto; min-width: 0; display: flex; align-items: center; }\n'
                '.agri-time-main > input.agri-time-display { width: 100% !important; min-width: 0 !important; padding-right: 34px !important; font-variant-numeric: tabular-nums; }\n'
                '.agri-time-clock-btn { position: absolute; right: 1px; top: 1px; bottom: 1px; width: 32px; display: flex; align-items: center; justify-content: center; color: #4B5750; pointer-events: none; z-index: 2; }\n'
                '.agri-time-main > input.agri-time-native { position: absolute !important; right: 0 !important; top: 0 !important; bottom: 0 !important; width: 34px !important; min-width: 34px !important; max-width: 34px !important; height: 100% !important; padding: 0 !important; margin: 0 !important; border: 0 !important; opacity: 0 !important; cursor: pointer !important; z-index: 3 !important; background: transparent !important; }\n'
                '.agri-time-main > input.agri-time-native::-webkit-calendar-picker-indicator { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0; cursor: pointer; }\n'
                '.agri-time-ampm { display: inline-flex; flex-shrink: 0; border: 1px solid #C7BC94; border-radius: 6px; overflow: hidden; background: #EFE8D2; }\n'
                '.agri-time-ampm button { border: 0; background: transparent; color: #5B6350; font-size: 11.5px; font-weight: 700; padding: 0 8px; cursor: pointer; min-width: 34px; font-family: inherit; transition: background .15s, color .15s; }\n'
                '.agri-time-ampm button.is-active { background: #3F6B33; color: #fff; }\n'
                '.agri-time-ampm button:disabled { opacity: 0.55; cursor: not-allowed; }\n'
                '</style>\n'
            )
            time_script = (
                '<script data-agri-time-manual="1">\n'
                '(function(){\n'
                '  var protoDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");\n'
                '  function pad2(n){ return String(n).padStart(2, "0"); }\n'
                '  function to24Parts(hh24){\n'
                '    if (!hh24 || typeof hh24 !== "string") return null;\n'
                '    var m = /^(\\d{1,2}):(\\d{2})(?::\\d{2})?$/.exec(hh24.trim());\n'
                '    if (!m) return null;\n'
                '    var h = parseInt(m[1], 10), min = parseInt(m[2], 10);\n'
                '    if (h < 0 || h > 23 || min < 0 || min > 59) return null;\n'
                '    var period = h >= 12 ? "PM" : "AM";\n'
                '    var h12 = h % 12;\n'
                '    if (h12 === 0) h12 = 12;\n'
                '    return { hh24: pad2(h) + ":" + pad2(min), disp: pad2(h12) + ":" + pad2(min), period: period };\n'
                '  }\n'
                '  function toAsciiDigits(val){\n'
                '    return String(val == null ? "" : val).replace(/[०-९]/g, function(ch){ return String(ch.charCodeAt(0) - 0x0966); });\n'
                '  }\n'
                '  function parseManualTime(raw, activePeriod){\n'
                '    if (raw == null) return null;\n'
                '    var s = toAsciiDigits(raw).trim();\n'
                '    if (!s) return { empty: true, hh24: "", disp: "", period: activePeriod || "AM" };\n'
                '    var explicit = null;\n'
                '    var hiAm = /(पूर्वाह्न|पुर्वाह्न|सुबह|प्रातः|प्रात|सवेरे)\\s*$/.exec(s);\n'
                '    var hiPm = /(अपराह्न|अपराहन|दोपहर|शाम|सायं|सांय|रात|रात्रि)\\s*$/.exec(s);\n'
                '    if (hiAm) {\n'
                '      explicit = "AM";\n'
                '      s = s.slice(0, hiAm.index).trim();\n'
                '    } else if (hiPm) {\n'
                '      explicit = "PM";\n'
                '      s = s.slice(0, hiPm.index).trim();\n'
                '    } else {\n'
                '      s = s.toUpperCase();\n'
                '      var mSuffix = /\\b(A\\.?M\\.?|P\\.?M\\.?)\\s*$/.exec(s);\n'
                '      if (mSuffix) {\n'
                '        explicit = mSuffix[1].charAt(0) === "A" ? "AM" : "PM";\n'
                '        s = s.slice(0, mSuffix.index).trim();\n'
                '      } else {\n'
                '        var mShort = /([AP])\\.?M?\\.?\\s*$/.exec(s);\n'
                '        if (mShort) {\n'
                '          explicit = mShort[1] === "A" ? "AM" : "PM";\n'
                '          s = s.slice(0, mShort.index).trim();\n'
                '        }\n'
                '      }\n'
                '    }\n'
                '    var body = s.replace(/\\./g, ":");\n'
                '    var h = -1, min = -1;\n'
                '    var mCol = /^(\\d{1,2}):(\\d{2})(?::\\d{2})?$/.exec(body);\n'
                '    if (mCol) {\n'
                '      h = parseInt(mCol[1], 10);\n'
                '      min = parseInt(mCol[2], 10);\n'
                '    } else if (/^\\d{1,4}$/.test(body)) {\n'
                '      if (body.length <= 2) { h = parseInt(body, 10); min = 0; }\n'
                '      else if (body.length === 3) { h = parseInt(body.slice(0, 1), 10); min = parseInt(body.slice(1), 10); }\n'
                '      else { h = parseInt(body.slice(0, 2), 10); min = parseInt(body.slice(2), 10); }\n'
                '    } else {\n'
                '      return null;\n'
                '    }\n'
                '    if (min < 0 || min > 59) return null;\n'
                '    var period = explicit;\n'
                '    var h24;\n'
                '    if (period) {\n'
                '      if (h < 1 || h > 12) return null;\n'
                '      h24 = period === "AM" ? (h === 12 ? 0 : h) : (h === 12 ? 12 : h + 12);\n'
                '    } else {\n'
                '      if (h < 0 || h > 23) return null;\n'
                '      if (h === 0) { period = "AM"; h24 = 0; }\n'
                '      else if (h >= 13) { period = "PM"; h24 = h; }\n'
                '      else {\n'
                '        period = (activePeriod === "PM") ? "PM" : "AM";\n'
                '        h24 = period === "AM" ? (h === 12 ? 0 : h) : (h === 12 ? 12 : h + 12);\n'
                '      }\n'
                '    }\n'
                '    var h12 = h24 % 12;\n'
                '    if (h12 === 0) h12 = 12;\n'
                '    return { empty: false, hh24: pad2(h24) + ":" + pad2(min), disp: pad2(h12) + ":" + pad2(min), period: period };\n'
                '  }\n'
                '  function enhanceTimeInput(nativeInput){\n'
                '    if (!nativeInput || nativeInput.dataset.agriTimeDone === "1") return;\n'
                '    nativeInput.dataset.agriTimeDone = "1";\n'
                '    nativeInput.setAttribute("lang", "en");\n'
                '    nativeInput.setAttribute("translate", "no");\n'
                '    nativeInput.classList.add("notranslate");\n'
                '    var wrap = document.createElement("div");\n'
                '    wrap.className = "agri-time-wrap notranslate";\n'
                '    wrap.setAttribute("translate", "no");\n'
                '    wrap.setAttribute("lang", "en");\n'
                '    wrap.setAttribute("dir", "ltr");\n'
                '    var main = document.createElement("div");\n'
                '    main.className = "agri-time-main";\n'
                '    var parent = nativeInput.parentNode;\n'
                '    parent.insertBefore(wrap, nativeInput);\n'
                '    var displayInput = document.createElement("input");\n'
                '    displayInput.type = "text";\n'
                '    displayInput.className = (nativeInput.className ? nativeInput.className + " " : "") + "agri-time-display notranslate";\n'
                '    if (nativeInput.getAttribute("style")) displayInput.setAttribute("style", nativeInput.getAttribute("style"));\n'
                '    displayInput.placeholder = "hh:mm";\n'
                '    displayInput.setAttribute("inputmode", "decimal");\n'
                '    displayInput.setAttribute("maxlength", "14");\n'
                '    displayInput.setAttribute("autocomplete", "off");\n'
                '    displayInput.setAttribute("lang", "en");\n'
                '    displayInput.setAttribute("translate", "no");\n'
                '    displayInput.setAttribute("dir", "ltr");\n'
                '    displayInput.setAttribute("aria-label", "Manual Time (hh:mm)");\n'
                '    displayInput.required = nativeInput.required;\n'
                '    displayInput.disabled = nativeInput.disabled;\n'
                '    displayInput.readOnly = nativeInput.readOnly;\n'
                '    nativeInput.required = false;\n'
                '    nativeInput.classList.add("agri-time-native");\n'
                '    nativeInput.tabIndex = -1;\n'
                '    nativeInput._agriTimeDisplay = displayInput;\n'
                '    var clockIcon = document.createElement("span");\n'
                '    clockIcon.className = "agri-time-clock-btn";\n'
                '    clockIcon.setAttribute("aria-hidden", "true");\n'
                '    clockIcon.innerHTML = \'<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>\';\n'
                '    if (nativeInput.disabled) nativeInput.style.pointerEvents = "none";\n'
                '    main.appendChild(displayInput);\n'
                '    main.appendChild(clockIcon);\n'
                '    main.appendChild(nativeInput);\n'
                '    var ampmWrap = document.createElement("div");\n'
                '    ampmWrap.className = "agri-time-ampm notranslate";\n'
                '    ampmWrap.setAttribute("translate", "no");\n'
                '    ampmWrap.setAttribute("lang", "en");\n'
                '    ampmWrap.setAttribute("dir", "ltr");\n'
                '    ampmWrap.setAttribute("role", "group");\n'
                '    ampmWrap.setAttribute("aria-label", "AM or PM");\n'
                '    var amBtn = document.createElement("button");\n'
                '    amBtn.type = "button"; amBtn.textContent = "AM"; amBtn.className = "notranslate"; amBtn.setAttribute("translate", "no"); amBtn.setAttribute("lang", "en"); amBtn.disabled = nativeInput.disabled;\n'
                '    var pmBtn = document.createElement("button");\n'
                '    pmBtn.type = "button"; pmBtn.textContent = "PM"; pmBtn.className = "notranslate"; pmBtn.setAttribute("translate", "no"); pmBtn.setAttribute("lang", "en"); pmBtn.disabled = nativeInput.disabled;\n'
                '    ampmWrap.appendChild(amBtn);\n'
                '    ampmWrap.appendChild(pmBtn);\n'
                '    wrap.appendChild(main);\n'
                '    wrap.appendChild(ampmWrap);\n'
                '    var activePeriod = "AM";\n'
                '    function setPeriod(p){\n'
                '      if (amBtn.textContent !== "AM") amBtn.textContent = "AM";\n'
                '      if (pmBtn.textContent !== "PM") pmBtn.textContent = "PM";\n'
                '      activePeriod = (p === "PM") ? "PM" : "AM";\n'
                '      amBtn.classList.toggle("is-active", activePeriod === "AM");\n'
                '      pmBtn.classList.toggle("is-active", activePeriod === "PM");\n'
                '      amBtn.setAttribute("aria-pressed", activePeriod === "AM" ? "true" : "false");\n'
                '      pmBtn.setAttribute("aria-pressed", activePeriod === "PM" ? "true" : "false");\n'
                '    }\n'
                '    function syncFromNative(){\n'
                '      var cur = protoDesc.get.call(nativeInput) || "";\n'
                '      if (!cur) {\n'
                '        displayInput.value = "";\n'
                '        setPeriod("AM");\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      var info = to24Parts(cur);\n'
                '      if (info) {\n'
                '        displayInput.value = info.disp;\n'
                '        setPeriod(info.period);\n'
                '      } else {\n'
                '        displayInput.value = cur;\n'
                '      }\n'
                '      displayInput.setCustomValidity("");\n'
                '    }\n'
                '    if (protoDesc && protoDesc.configurable) {\n'
                '      Object.defineProperty(nativeInput, "value", {\n'
                '        configurable: true,\n'
                '        get: function(){ return protoDesc.get.call(this); },\n'
                '        set: function(v){\n'
                '          var str = String(v == null ? "" : v).trim();\n'
                '          var p = parseManualTime(str, activePeriod);\n'
                '          protoDesc.set.call(this, p && !p.empty ? p.hh24 : str);\n'
                '          syncFromNative();\n'
                '        }\n'
                '      });\n'
                '    }\n'
                '    syncFromNative();\n'
                '    if (nativeInput.id) {\n'
                '      document.querySelectorAll(\'label[for="\' + nativeInput.id + \'"]\').forEach(function(lbl){\n'
                '        lbl.addEventListener("click", function(ev){ ev.preventDefault(); if (!displayInput.disabled) displayInput.focus(); });\n'
                '      });\n'
                '    }\n'
                '    function handlePeriodClick(targetPeriod){\n'
                '      if (displayInput.disabled) return;\n'
                '      setPeriod(targetPeriod);\n'
                '      var t = displayInput.value.trim();\n'
                '      if (!t) {\n'
                '        protoDesc.set.call(nativeInput, "");\n'
                '        return;\n'
                '      }\n'
                '      var stripped = toAsciiDigits(t).replace(/\\s*(A\\.?M\\.?|P\\.?M\\.?|पूर्वाह्न|पुर्वाह्न|सुबह|प्रातः|प्रात|सवेरे|अपराह्न|अपराहन|दोपहर|शाम|सायं|सांय|रात|रात्रि)\\s*$/i, "").trim();\n'
                '      var parsed = parseManualTime(stripped, activePeriod);\n'
                '      if (parsed && !parsed.empty) {\n'
                '        protoDesc.set.call(nativeInput, parsed.hh24);\n'
                '        displayInput.value = parsed.disp;\n'
                '        setPeriod(parsed.period);\n'
                '        displayInput.setCustomValidity("");\n'
                '        nativeInput.dispatchEvent(new Event("change", { bubbles: true }));\n'
                '      }\n'
                '    }\n'
                '    amBtn.addEventListener("click", function(){ handlePeriodClick("AM"); });\n'
                '    pmBtn.addEventListener("click", function(){ handlePeriodClick("PM"); });\n'
                '    displayInput.addEventListener("input", function(){\n'
                '      var t = toAsciiDigits(displayInput.value).trim();\n'
                '      if (!t) {\n'
                '        protoDesc.set.call(nativeInput, "");\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      var ready = /^(\\d{1,2}[:.]\\d{2}|\\d{3,4})(\\s*(?:[AP]\\.?M?\\.?|पूर्वाह्न|पुर्वाह्न|सुबह|प्रातः|प्रात|सवेरे|अपराह्न|अपराहन|दोपहर|शाम|सायं|सांय|रात|रात्रि))?$/i.test(t);\n'
                '      if (ready) {\n'
                '        var parsed = parseManualTime(t, activePeriod);\n'
                '        if (parsed && !parsed.empty) {\n'
                '          protoDesc.set.call(nativeInput, parsed.hh24);\n'
                '          setPeriod(parsed.period);\n'
                '          displayInput.setCustomValidity("");\n'
                '        }\n'
                '      }\n'
                '    });\n'
                '    displayInput.addEventListener("blur", function(){\n'
                '      var t = toAsciiDigits(displayInput.value).trim();\n'
                '      if (!t) {\n'
                '        protoDesc.set.call(nativeInput, "");\n'
                '        displayInput.setCustomValidity("");\n'
                '        return;\n'
                '      }\n'
                '      var parsed = parseManualTime(t, activePeriod);\n'
                '      if (parsed && !parsed.empty) {\n'
                '        protoDesc.set.call(nativeInput, parsed.hh24);\n'
                '        displayInput.value = parsed.disp;\n'
                '        setPeriod(parsed.period);\n'
                '        displayInput.setCustomValidity("");\n'
                '        nativeInput.dispatchEvent(new Event("change", { bubbles: true }));\n'
                '      } else {\n'
                '        displayInput.setCustomValidity("Enter valid time (e.g. 08:30 or 830)");\n'
                '      }\n'
                '    });\n'
                '    nativeInput.addEventListener("change", syncFromNative);\n'
                '    nativeInput.addEventListener("click", function(){\n'
                '      if (!this.disabled && typeof this.showPicker === "function") {\n'
                '        try { this.showPicker(); } catch (err) {}\n'
                '      }\n'
                '    });\n'
                '    if (nativeInput.form) {\n'
                '      nativeInput.form.addEventListener("reset", function(){\n'
                '        setTimeout(syncFromNative, 0);\n'
                '      });\n'
                '      if (!nativeInput.form.dataset.agriTimeSubmit) {\n'
                '        nativeInput.form.dataset.agriTimeSubmit = "1";\n'
                '        nativeInput.form.addEventListener("submit", function(ev){\n'
                '          var ok = true;\n'
                '          this.querySelectorAll("input.agri-time-native").forEach(function(ni){\n'
                '            var disp = ni._agriTimeDisplay;\n'
                '            if (!disp || disp.disabled) return;\n'
                '            var t = disp.value.trim();\n'
                '            if (!t) {\n'
                '              protoDesc.set.call(ni, "");\n'
                '              if (disp.required) { disp.setCustomValidity("Time is required (hh:mm)"); ok = false; }\n'
                '              return;\n'
                '            }\n'
                '            var wrapEl = disp.closest(".agri-time-wrap");\n'
                '            var pmEl = wrapEl ? wrapEl.querySelectorAll(".agri-time-ampm button")[1] : null;\n'
                '            var curPeriod = (pmEl && pmEl.classList.contains("is-active")) ? "PM" : "AM";\n'
                '            var parsed = parseManualTime(t, curPeriod);\n'
                '            if (!parsed || parsed.empty) {\n'
                '              disp.setCustomValidity("Enter valid time (e.g. 08:30 or 830)");\n'
                '              ok = false;\n'
                '            } else {\n'
                '              protoDesc.set.call(ni, parsed.hh24);\n'
                '              disp.value = parsed.disp;\n'
                '              disp.setCustomValidity("");\n'
                '            }\n'
                '          });\n'
                '          if (!ok) {\n'
                '            ev.preventDefault();\n'
                '            ev.stopImmediatePropagation();\n'
                '            var bad = this.querySelector("input.agri-time-display:invalid");\n'
                '            if (bad && typeof bad.reportValidity === "function") bad.reportValidity();\n'
                '          }\n'
                '        }, true);\n'
                '      }\n'
                '    }\n'
                '  }\n'
                '  function initTimeAll(){\n'
                '    document.querySelectorAll(\'input[type="time"]\').forEach(enhanceTimeInput);\n'
                '  }\n'
                '  initTimeAll();\n'
                '  if (document.readyState === "loading") {\n'
                '    document.addEventListener("DOMContentLoaded", initTimeAll);\n'
                '  }\n'
                '})();\n'
                '</script>\n'
            )

        resp_style = (
            '\n<style data-agri-responsive="1">\n'
            '@media screen {\n'
            '  html { -webkit-text-size-adjust: 100%; box-sizing: border-box; }\n'
            '  *, *::before, *::after { box-sizing: border-box; }\n'
            '  html, body { max-width: 100%; overflow-x: hidden; }\n'
            '  img, video, canvas { max-width: 100%; height: auto; }\n'
            '  button, a, input, select, textarea { touch-action: manipulation; }\n'
            '  .agri-table-scroll { width: 100%; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }\n'
            '}\n'
            '@media screen and (max-width: 1024px) {\n'
            '  .container, .main-container, .container-fluid { max-width: 100%; }\n'
            '  .header, .page-header, .header-card, .card-head, .filter-bar { flex-wrap: wrap; }\n'
            '}\n'
            '@media screen and (max-width: 768px) {\n'
            '  body { padding-left: max(10px, env(safe-area-inset-left)); padding-right: max(10px, env(safe-area-inset-right)); }\n'
            '  .container, .main-container { padding-left: 10px !important; padding-right: 10px !important; max-width: 100% !important; }\n'
            '  .flash-messages, .alert-container { left: 10px !important; right: 10px !important; width: auto !important; min-width: 0 !important; max-width: none !important; }\n'
            '  .modal-dialog, .pay-modal, .camera-box { max-width: calc(100vw - 20px) !important; margin-left: auto; margin-right: auto; }\n'
            '  input, select, textarea { max-width: 100%; }\n'
            '}\n'
            '@media screen and (max-width: 600px) {\n'
            '  input[type="text"], input[type="number"], input[type="tel"], input[type="password"], input[type="date"], input[type="time"], input[type="email"], select, textarea { font-size: 16px; }\n'
            '}\n'
            '</style>\n'
        ) + date_style + time_style
        resp_script = (
            date_script +
            time_script +
            '<script data-agri-responsive="1">\n'
            '(function(){\n'
            '  function syncDeviceLayout(){\n'
            '    var w = window.innerWidth || document.documentElement.clientWidth || 1280;\n'
            '    var mode = w <= 640 ? "mobile" : (w <= 1024 ? "tablet" : "laptop");\n'
            '    document.documentElement.setAttribute("data-device", mode);\n'
            '  }\n'
            '  function wrapWideTables(){\n'
            '    document.querySelectorAll("table").forEach(function(tbl){\n'
            '      var p = tbl.parentElement;\n'
            '      if (!p || p.classList.contains("agri-table-scroll") || p.classList.contains("table-wrap") || p.classList.contains("table-responsive") || p.classList.contains("table-container") || p.classList.contains("ca-table-wrap") || p.classList.contains("users-table-wrap")) return;\n'
            '      var st = window.getComputedStyle(p);\n'
            '      if (st && (st.overflowX === "auto" || st.overflowX === "scroll")) return;\n'
            '      var wrap = document.createElement("div");\n'
            '      wrap.className = "agri-table-scroll";\n'
            '      p.insertBefore(wrap, tbl);\n'
            '      wrap.appendChild(tbl);\n'
            '    });\n'
            '  }\n'
            '  function isMobileOrStandalone(){\n'
            '    var ua = navigator.userAgent || "";\n'
            '    var standalone = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) || window.navigator.standalone === true;\n'
            '    var w = window.innerWidth || document.documentElement.clientWidth || 1280;\n'
            '    return standalone || w <= 768 || /Android|iPhone|iPad|iPod|Mobile|; wv\\)/i.test(ua);\n'
            '  }\n'
            '  function bindMobileWhatsappLinks(){\n'
            '    document.addEventListener("click", function(ev){\n'
            '      var a = ev.target && ev.target.closest ? ev.target.closest("a") : null;\n'
            '      if (!a) return;\n'
            '      var href = a.getAttribute("href") || "";\n'
            '      if (href === "#" || href.indexOf("/send_whatsapp_tractor") === -1) return;\n'
            '      if (isMobileOrStandalone()) {\n'
            '        a.removeAttribute("target");\n'
            '      }\n'
            '    }, true);\n'
            '  }\n'
            '  syncDeviceLayout();\n'
            '  bindMobileWhatsappLinks();\n'
            '  if (document.readyState === "loading") {\n'
            '    document.addEventListener("DOMContentLoaded", function(){ syncDeviceLayout(); wrapWideTables(); });\n'
            '  } else {\n'
            '    wrapWideTables();\n'
            '  }\n'
            '  window.addEventListener("resize", syncDeviceLayout);\n'
            '  window.addEventListener("orientationchange", syncDeviceLayout);\n'
            '})();\n'
            '</script>\n'
        )

        head_end = lower_html.rfind('</head>')
        if head_end != -1:
            html = html[:head_end] + resp_style + html[head_end:]
            lower_html = html.lower()
        body_end = lower_html.rfind('</body>')
        if body_end != -1:
            html = html[:body_end] + resp_script + html[body_end:]
        else:
            html = html + resp_style + resp_script
        response.set_data(html)
    except Exception:
        pass
    return response

def _render_auth(mode='signin', **kwargs):
    first_signup = is_first_user_signup()
    defaults = {
        'mode': mode,
        'first_signup': first_signup,
        'next_url': _safe_next_url(request.values.get('next')),
        'entered_username': '',
        'entered_phone': '',
        'entered_category': 'User',
        'signup_categories': SIGNUP_CATEGORIES,
    }
    defaults.update(kwargs)
    return render_template("login.html", **defaults)

@app.route("/login", methods=["GET", "POST"])
def login():
    next_url = _safe_next_url(request.values.get('next'))
    if session.get('user_id'):
        return redirect(next_url)

    first_signup = is_first_user_signup()
    raw_mode = (request.args.get('mode') or '').strip().lower()
    if raw_mode == 'signup' and not first_signup:
        flash("New user creation is restricted to Administrators only.", "error")
        mode = 'signin'
    elif raw_mode in ('signin', 'forgot') or (raw_mode == 'signup' and first_signup):
        mode = raw_mode
    elif request.method == "GET" and first_signup:
        mode = 'signup'
    else:
        mode = 'signin'

    if request.method == "POST":
        if not verify_csrf_token():
            flash("Session expired or invalid security token. Please try again.", "error")
            return redirect(url_for('login', next=next_url))

        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        remember = request.form.get('remember') == 'on'

        if not username or not password:
            flash("Please enter both username and password.", "error")
            return _render_auth('signin', next_url=next_url, entered_username=username)

        # 1. Optional environment-configured admin credentials
        if ADMIN_PASSWORD and username.lower() == ADMIN_USERNAME.lower() and hmac.compare_digest(password, ADMIN_PASSWORD):
            session.clear()
            session['user_id'] = 'env-admin'
            session['username'] = ADMIN_USERNAME
            session['user_category'] = 'Admin'
            session['phone'] = ''
            session['permissions'] = 'all'
            session.permanent = remember
            get_csrf_token()
            flash(f"Welcome back, {ADMIN_USERNAME}!", "success")
            return redirect(next_url)

        # 2. PostgreSQL public.user_name table
        conn = get_db_connection()
        if conn:
            try:
                ensure_user_tables(conn)
                cur = conn.cursor()
                cur.execute("""SELECT sl_no, user_name, password_u, user_category, phone, permissions
                               FROM public.user_name
                               WHERE LOWER(user_name) = LOWER(%s)
                               ORDER BY sl_no ASC
                               LIMIT 1""", (username,))
                user_row = cur.fetchone()
                if user_row:
                    ok, needs_upgrade = verify_user_password(user_row[2], password)
                    if ok:
                        if needs_upgrade:
                            try:
                                cur.execute("UPDATE public.user_name SET password_u = %s WHERE sl_no = %s",
                                            (hash_user_password(password), user_row[0]))
                                conn.commit()
                            except Exception as up_err:
                                conn.rollback()
                                logger.warning(f"Password hash upgrade skipped: {up_err}")
                        cur.close()
                        user_cat = _normalize_category(user_row[3])
                        perms = (user_row[5] or DEFAULT_PERMISSIONS_BY_CATEGORY.get(user_cat, 'entries,reports')).strip()
                        if user_cat == 'Admin' and not perms:
                            perms = 'all'
                        phone_val = str(int(user_row[4])) if user_row[4] is not None else ''
                        session.clear()
                        session['user_id'] = user_row[0]
                        session['username'] = user_row[1]
                        session['user_category'] = user_cat
                        session['phone'] = phone_val
                        session['permissions'] = perms
                        session.permanent = remember
                        get_csrf_token()
                        flash(f"Welcome back, {user_row[1]}!", "success")
                        return redirect(next_url)
                cur.close()
            except Exception as e:
                conn.rollback()
                logger.error(f"Login error: {e}")
            finally:
                conn.close()
        elif not ADMIN_PASSWORD:
            flash("Database connection failed. Please check PostgreSQL is running.", "error")
            return _render_auth('signin', next_url=next_url, entered_username=username)

        flash("Invalid username or password.", "error")
        return _render_auth('signin', next_url=next_url, entered_username=username)

    return _render_auth(mode, next_url=next_url)

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if session.get('user_id'):
        if _user_has_permission('all'):
            flash("Create new user accounts from Manage Users in the dashboard.", "warning")
        return redirect(url_for('home'))
    if not is_first_user_signup():
        flash("New user creation is restricted to Administrators only. Ask an Admin to create your account.", "error")
        return redirect(url_for('login', mode='signin'))
    if request.method == "GET":
        return _render_auth('signup')

    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('login', mode='signup'))

    username = (request.form.get('user_name') or '').strip()
    phone_raw = (request.form.get('phone') or '').strip()
    requested_category = (request.form.get('user_category') or 'User').strip()
    password = request.form.get('password_u') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if len(username) < 3 or len(username) > 200 or not re.match(r'^[A-Za-z0-9_.\-@ ]+$', username):
        flash("Username must be 3-200 characters (letters, numbers, spaces, _, ., -, @).", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)

    phone_10 = normalize_phone_10(phone_raw)
    if not phone_10:
        flash("Please enter a valid 10-digit mobile number.", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)

    if len(password) < 6:
        flash("Password must be at least 6 characters long.", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)

    if password != confirm_password:
        flash("Passwords do not match.", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed. Cannot create account.", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)

    try:
        ensure_user_tables(conn)
        cur = conn.cursor()
        cur.execute("SELECT sl_no FROM public.user_name WHERE LOWER(user_name) = LOWER(%s) LIMIT 1", (username,))
        if cur.fetchone():
            cur.close()
            flash("This username is already taken. Please choose another or sign in.", "error")
            return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                                entered_category=requested_category)

        cur.execute("""SELECT COUNT(*) FROM public.user_name
                       WHERE LOWER(TRIM(COALESCE(user_category, ''))) = 'admin'
                          OR LOWER(TRIM(COALESCE(permissions, ''))) = 'all'""")
        admin_count = cur.fetchone()[0] or 0

        if admin_count > 0:
            cur.close()
            flash("An Administrator account already exists. Only an Admin can create additional users.", "error")
            return redirect(url_for('login', mode='signin'))

        final_category = 'Admin'
        final_permissions = 'all'

        pw_hash = hash_user_password(password)
        cur.execute("""INSERT INTO public.user_name (user_name, password_u, user_category, phone, permissions)
                       VALUES (%s, %s, %s, %s, %s)
                       RETURNING sl_no""",
                    (username, pw_hash, final_category, int(phone_10), final_permissions))
        new_sl_no = cur.fetchone()[0]
        conn.commit()
        cur.close()

        session.clear()
        session['user_id'] = new_sl_no
        session['username'] = username
        session['user_category'] = final_category
        session['phone'] = phone_10
        session['permissions'] = final_permissions
        get_csrf_token()
        flash(f"✅ Account '{username}' created ({final_category}). Welcome!", "success")
        return redirect(url_for('home'))
    except Exception as e:
        conn.rollback()
        logger.error(f"Signup error: {e}")
        flash(f"Error creating account: {str(e)}", "error")
        return _render_auth('signup', entered_username=username, entered_phone=phone_raw,
                            entered_category=requested_category)
    finally:
        conn.close()

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if session.get('user_id'):
        return redirect(url_for('home'))
    if request.method == "GET":
        return _render_auth('forgot')

    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('login', mode='forgot'))

    username = (request.form.get('user_name') or '').strip()
    phone_raw = (request.form.get('phone') or '').strip()
    phone_10 = normalize_phone_10(phone_raw)
    new_password = request.form.get('new_password') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if not username or not phone_10:
        flash("Please enter your registered username and 10-digit phone number.", "error")
        return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

    if len(new_password) < 6:
        flash("New password must be at least 6 characters long.", "error")
        return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

    client_ip = (request.remote_addr or 'unknown')[:64]

    try:
        ensure_user_tables(conn)
        cur = conn.cursor()

        # Rate-limit failed recovery attempts (max 5 per 15 minutes per username or IP)
        cur.execute("""SELECT COUNT(*) FROM public.password_reset_attempts
                       WHERE attempted_at >= NOW() - INTERVAL '15 minutes'
                         AND (LOWER(user_name) = LOWER(%s) OR client_ip = %s)""",
                    (username, client_ip))
        recent_failures = cur.fetchone()[0] or 0
        if recent_failures >= 5:
            cur.close()
            flash("Too many failed reset attempts. Please wait 15 minutes or ask an Admin to reset your password.", "error")
            return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

        cur.execute("""SELECT sl_no, user_name, phone, user_category
                       FROM public.user_name
                       WHERE LOWER(user_name) = LOWER(%s)
                       ORDER BY sl_no ASC LIMIT 1""", (username,))
        row = cur.fetchone()
        registered_phone = str(int(row[2])) if (row and row[2] is not None) else ''

        if row and _normalize_category(row[3]) == 'Demo':
            cur.close()
            flash("Demo accounts are view-only. Please ask an Admin to reset the password.", "error")
            return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

        if not row or not registered_phone or not hmac.compare_digest(registered_phone, phone_10):
            cur.execute("""INSERT INTO public.password_reset_attempts (user_name, client_ip)
                           VALUES (%s, %s)""", (username[:200], client_ip))
            conn.commit()
            cur.close()
            flash("Username and registered 10-digit phone number did not match.", "error")
            return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)

        pw_hash = hash_user_password(new_password)
        cur.execute("UPDATE public.user_name SET password_u = %s WHERE sl_no = %s", (pw_hash, row[0]))
        cur.execute("""DELETE FROM public.password_reset_attempts
                       WHERE LOWER(user_name) = LOWER(%s) OR client_ip = %s""",
                    (username, client_ip))
        conn.commit()
        cur.close()

        flash("✅ Password updated successfully! Please sign in with your new password.", "success")
        return _render_auth('signin', entered_username=row[1])
    except Exception as e:
        conn.rollback()
        logger.error(f"Forgot password error: {e}")
        flash(f"Error resetting password: {str(e)}", "error")
        return _render_auth('forgot', entered_username=username, entered_phone=phone_raw)
    finally:
        conn.close()

@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    return redirect(url_for('login', mode='forgot'))

@app.route("/admin/users/update/<int:sl_no>", methods=["POST"])
def admin_update_user(sl_no):
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home', manage_users='1'))

    user_category = _normalize_category(request.form.get('user_category'))

    if user_category == 'Admin':
        permissions = 'all'
    elif user_category == 'Demo':
        permissions = ','.join(ALL_PERMISSION_KEYS)
    elif request.form.get('has_perm_items') == '1':
        selected_items = [p.strip().lower() for p in request.form.getlist('perm_items') if p.strip().lower() in PERMISSION_LABELS]
        # Preserve catalog order without duplicates
        seen = set()
        ordered = []
        for k in ALL_PERMISSION_KEYS:
            if k in selected_items and k not in seen:
                ordered.append(k)
                seen.add(k)
        permissions = ','.join(ordered)
    else:
        permissions = (request.form.get('permissions') or DEFAULT_PERMISSIONS_BY_CATEGORY.get(user_category, 'entries,reports')).strip()

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home', manage_users='1'))

    try:
        cur = conn.cursor()
        if user_category != 'Admin' and 'all' not in {p.strip().lower() for p in permissions.split(',')}:
            cur.execute("""SELECT COUNT(*) FROM public.user_name
                           WHERE sl_no <> %s
                             AND (LOWER(TRIM(COALESCE(user_category, ''))) = 'admin'
                                  OR LOWER(TRIM(COALESCE(permissions, ''))) = 'all')""", (sl_no,))
            other_admins = cur.fetchone()[0] or 0
            if other_admins == 0:
                cur.close()
                flash("Cannot remove Admin privileges from the last remaining Administrator account.", "error")
                return redirect(url_for('home', manage_users='1'))
        cur.execute("UPDATE public.user_name SET user_category = %s, permissions = %s WHERE sl_no = %s",
                    (user_category, permissions, sl_no))
        conn.commit()
        cur.close()
        flash("✅ User category and permissions updated.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error updating user: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home', manage_users='1'))

@app.route("/admin/users/reset_password/<int:sl_no>", methods=["POST"])
def admin_reset_user_password(sl_no):
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home', manage_users='1'))

    new_password = request.form.get('new_password') or ''
    if len(new_password) < 6:
        flash("New password must be at least 6 characters.", "error")
        return redirect(url_for('home', manage_users='1'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home', manage_users='1'))

    try:
        cur = conn.cursor()
        cur.execute("UPDATE public.user_name SET password_u = %s WHERE sl_no = %s",
                    (hash_user_password(new_password), sl_no))
        conn.commit()
        cur.close()
        flash("✅ User password reset successfully.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error resetting user password: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home', manage_users='1'))

@app.route("/admin/users/create", methods=["POST"])
def admin_create_user():
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home', manage_users='1'))

    username = (request.form.get('user_name') or '').strip()
    phone_raw = (request.form.get('phone') or '').strip()
    user_category = _normalize_category(request.form.get('user_category'))
    password = request.form.get('password_u') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if len(username) < 3 or len(username) > 200 or not re.match(r'^[A-Za-z0-9_.\-@ ]+$', username):
        flash("Username must be 3-200 characters (letters, numbers, spaces, _, ., -, @).", "error")
        return redirect(url_for('home', manage_users='1'))

    phone_10 = normalize_phone_10(phone_raw)
    if not phone_10:
        flash("Please enter a valid 10-digit mobile number for the new user.", "error")
        return redirect(url_for('home', manage_users='1'))

    if len(password) < 6:
        flash("Initial password must be at least 6 characters long.", "error")
        return redirect(url_for('home', manage_users='1'))

    if password != confirm_password:
        flash("Password and Confirm Password do not match.", "error")
        return redirect(url_for('home', manage_users='1'))

    if user_category == 'Admin':
        permissions = 'all'
    elif user_category == 'Demo':
        permissions = ','.join(ALL_PERMISSION_KEYS)
    elif request.form.get('has_perm_items') == '1':
        selected_items = [p.strip().lower() for p in request.form.getlist('perm_items') if p.strip().lower() in PERMISSION_LABELS]
        seen = set()
        ordered = []
        for k in ALL_PERMISSION_KEYS:
            if k in selected_items and k not in seen:
                ordered.append(k)
                seen.add(k)
        permissions = ','.join(ordered)
    else:
        permissions = DEFAULT_PERMISSIONS_BY_CATEGORY.get(user_category, DEFAULT_PERMISSIONS_BY_CATEGORY['User'])

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home', manage_users='1'))

    try:
        ensure_user_tables(conn)
        cur = conn.cursor()
        cur.execute("SELECT sl_no FROM public.user_name WHERE LOWER(user_name) = LOWER(%s) LIMIT 1", (username,))
        if cur.fetchone():
            cur.close()
            flash(f"Username '{username}' already exists.", "error")
            return redirect(url_for('home', manage_users='1'))

        pw_hash = hash_user_password(password)
        cur.execute("""SELECT column_default FROM information_schema.columns
                       WHERE table_schema = 'public' AND table_name = 'user_name' AND column_name = 'sl_no'""")
        sl_default_row = cur.fetchone()
        has_sl_default = bool(sl_default_row and sl_default_row[0])

        if has_sl_default:
            cur.execute("""INSERT INTO public.user_name (user_name, password_u, user_category, phone, permissions)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (username, pw_hash, user_category, int(phone_10), permissions))
        else:
            cur.execute("SELECT COALESCE(MAX(sl_no), 0) + 1 FROM public.user_name")
            next_sl_no = cur.fetchone()[0]
            cur.execute("""INSERT INTO public.user_name (sl_no, user_name, password_u, user_category, phone, permissions)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        (next_sl_no, username, pw_hash, user_category, int(phone_10), permissions))
        conn.commit()
        cur.close()
        flash(f"✅ New user '{username}' created ({user_category}).", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error creating user: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home', manage_users='1'))

@app.route("/admin/users/delete/<int:sl_no>", methods=["POST"])
def admin_delete_user(sl_no):
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home', manage_users='1'))

    if session.get('user_id') == sl_no:
        flash("You cannot delete your own currently signed-in account.", "error")
        return redirect(url_for('home', manage_users='1'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home', manage_users='1'))

    try:
        cur = conn.cursor()
        cur.execute("""SELECT user_name, user_category, permissions
                       FROM public.user_name
                       WHERE sl_no = %s LIMIT 1""", (sl_no,))
        row = cur.fetchone()
        if not row:
            cur.close()
            flash("User account not found.", "error")
            return redirect(url_for('home', manage_users='1'))

        target_name = row[0]
        target_cat = (row[1] or 'User').strip().lower()
        target_perms = {p.strip().lower() for p in str(row[2] or '').split(',') if p.strip()}
        if target_cat == 'admin' or 'all' in target_perms:
            cur.execute("""SELECT COUNT(*) FROM public.user_name
                           WHERE sl_no <> %s
                             AND (LOWER(TRIM(COALESCE(user_category, ''))) = 'admin'
                                  OR LOWER(TRIM(COALESCE(permissions, ''))) = 'all')""", (sl_no,))
            other_admins = cur.fetchone()[0] or 0
            if other_admins == 0:
                cur.close()
                flash("Cannot delete the last remaining Administrator account.", "error")
                return redirect(url_for('home', manage_users='1'))

        cur.execute("DELETE FROM public.user_name WHERE sl_no = %s", (sl_no,))
        conn.commit()
        cur.close()
        flash(f"✅ User '{target_name}' deleted.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error deleting user: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home', manage_users='1'))

@app.route("/admin/fy-settings", methods=["POST"])
def admin_fy_settings():
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home', fy_settings='1'))

    action = (request.form.get('action') or 'save').strip().lower()
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home', fy_settings='1'))

    try:
        ensure_fy_settings_table(conn)
        cur = conn.cursor()
        actor = session.get('username') or 'Admin'

        if action == 'reset':
            cur.execute("""UPDATE public.app_fy_settings
                           SET agri_start_month = 6, agri_start_day = 1,
                               agri_end_month = 5, agri_end_day = 31, agri_end_next_year = TRUE,
                               sc_fy_mode = 'harvest_offset',
                               sc_after_harvest_days = 5,
                               sc_season_gap_days = 45,
                               sc_last_harvest_date = NULL,
                               sc_last_sale_date = NULL,
                               sc_start_month = 11, sc_start_day = 1,
                               sc_end_month = 12, sc_end_day = 31, sc_end_next_year = TRUE,
                               active_fy_mode = 'auto', pinned_agri_year = NULL,
                               pinned_sc_year = NULL, pinned_sc_cycle = NULL,
                               auto_apply_fy = TRUE, updated_by = %s, updated_at = CURRENT_TIMESTAMP
                           WHERE id = 1""", (actor,))
            conn.commit()
            cur.close()
            invalidate_fy_settings_cache()
            agri_info = fy_summary('agri')
            sc_info = fy_summary('sugarcane')
            flash(f"✅ Financial Year reset to default ({agri_info['label']} · Sugarcane: {sc_info['range_label']}).", "success")
            return redirect(url_for('home', fy_settings='1'))

        def _req_int(name, lo, hi, label, fallback=None):
            raw = (request.form.get(name) or '').strip()
            if not raw and fallback is not None:
                return fallback
            try:
                val = int(raw)
            except Exception:
                raise ValueError(f"Invalid value for {label}.")
            if val < lo or val > hi:
                raise ValueError(f"{label} must be between {lo} and {hi}.")
            return val

        agri_sm = _req_int('agri_start_month', 1, 12, 'Agriculture Start Month')
        agri_sd = _req_int('agri_start_day', 1, 31, 'Agriculture Start Day')
        agri_em = _req_int('agri_end_month', 1, 12, 'Agriculture End Month')
        agri_ed = _req_int('agri_end_day', 1, 31, 'Agriculture End Day')
        agri_next = request.form.get('agri_end_next_year') == '1'

        sc_fy_mode = (request.form.get('sc_fy_mode') or 'harvest_offset').strip().lower()
        if sc_fy_mode not in ('harvest_offset', 'fixed'):
            sc_fy_mode = 'harvest_offset'

        sc_after_days = _req_int(
            'sc_after_harvest_days', 0, 90, 'Days After Last Harvest',
            fallback=SUGARCANE_AFTER_HARVEST_DAYS if sc_fy_mode == 'fixed' else None
        )
        sc_gap_days = _req_int(
            'sc_season_gap_days', 10, 180, 'Season Gap Days',
            fallback=SUGARCANE_SEASON_GAP_DAYS if sc_fy_mode == 'fixed' else None
        )

        sc_last_raw = (request.form.get('sc_last_harvest_date') or '').strip()
        sc_last_date = None
        if sc_last_raw:
            sc_last_date = _parse_iso_date(sc_last_raw)
            if not sc_last_date:
                raise ValueError("Invalid Last Sugarcane Harvest Date format.")

        sc_sale_raw = (request.form.get('sc_last_sale_date') or '').strip()
        sc_sale_date = None
        if sc_sale_raw:
            sc_sale_date = _parse_iso_date(sc_sale_raw)
            if not sc_sale_date:
                raise ValueError("Invalid Last Sugarcane Sale Date format.")

        sc_sm = _req_int('sc_start_month', 1, 12, 'Sugarcane Start Month', fallback=11 if sc_fy_mode == 'harvest_offset' else None)
        sc_sd = _req_int('sc_start_day', 1, 31, 'Sugarcane Start Day', fallback=1 if sc_fy_mode == 'harvest_offset' else None)
        sc_em = _req_int('sc_end_month', 1, 12, 'Sugarcane End Month', fallback=12 if sc_fy_mode == 'harvest_offset' else None)
        sc_ed = _req_int('sc_end_day', 1, 31, 'Sugarcane End Day', fallback=31 if sc_fy_mode == 'harvest_offset' else None)
        sc_next = request.form.get('sc_end_next_year') == '1'

        if not agri_next and (agri_em, agri_ed) < (agri_sm, agri_sd):
            raise ValueError("Agriculture End Date cannot be earlier than Start Date in the same year.")
        if sc_fy_mode == 'fixed' and not sc_next and (sc_em, sc_ed) < (sc_sm, sc_sd):
            raise ValueError("Sugarcane End Date cannot be earlier than Start Date in the same year.")

        active_mode = (request.form.get('active_fy_mode') or 'auto').strip().lower()
        if active_mode not in ('auto', 'pinned'):
            active_mode = 'auto'

        pinned_agri_raw = (request.form.get('pinned_agri_year') or '').strip()
        pinned_sc_raw = (request.form.get('pinned_sc_year') or '').strip()
        pinned_agri = int(pinned_agri_raw) if pinned_agri_raw.isdigit() else None
        parsed_pin_cycle = _parse_fy_cycle_value(pinned_sc_raw)
        if parsed_pin_cycle:
            pinned_sc_cycle = pinned_sc_raw
            pinned_sc = parsed_pin_cycle[0].year
        elif pinned_sc_raw.isdigit():
            pinned_sc_cycle = None
            pinned_sc = int(pinned_sc_raw)
        else:
            pinned_sc_cycle = None
            pinned_sc = None
        auto_apply = request.form.get('auto_apply_fy') == '1'

        cur.execute("""UPDATE public.app_fy_settings
                       SET agri_start_month = %s, agri_start_day = %s,
                           agri_end_month = %s, agri_end_day = %s, agri_end_next_year = %s,
                           sc_fy_mode = %s, sc_after_harvest_days = %s,
                           sc_season_gap_days = %s, sc_last_harvest_date = %s,
                           sc_last_sale_date = %s,
                           sc_start_month = %s, sc_start_day = %s,
                           sc_end_month = %s, sc_end_day = %s, sc_end_next_year = %s,
                           active_fy_mode = %s, pinned_agri_year = %s,
                           pinned_sc_year = %s, pinned_sc_cycle = %s,
                           auto_apply_fy = %s, updated_by = %s, updated_at = CURRENT_TIMESTAMP
                       WHERE id = 1""",
                    (agri_sm, agri_sd, agri_em, agri_ed, agri_next,
                     sc_fy_mode, sc_after_days, sc_gap_days, sc_last_date,
                     sc_sale_date,
                     sc_sm, sc_sd, sc_em, sc_ed, sc_next,
                     active_mode, pinned_agri, pinned_sc, pinned_sc_cycle,
                     auto_apply, actor))
        conn.commit()
        cur.close()
        invalidate_fy_settings_cache()
        agri_info = fy_summary('agri')
        sc_info = fy_summary('sugarcane')
        flash(f"✅ Financial Year updated: Agriculture {agri_info['label']} ({agri_info['range_label']}) · Sugarcane {sc_info['label']}.", "success")
    except ValueError as ve:
        conn.rollback()
        flash(str(ve), "error")
    except Exception as e:
        conn.rollback()
        flash(f"Error saving Financial Year settings: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home', fy_settings='1'))

@app.route("/change-password", methods=["POST"])
def user_reset_own_password():
    if not verify_csrf_token():
        flash("Invalid security token.", "error")
        return redirect(url_for('home'))

    uid = session.get('user_id')
    if not isinstance(uid, int):
        flash("Environment admin password cannot be changed here; update ADMIN_PASSWORD in environment settings.", "warning")
        return redirect(url_for('home'))

    current_password = request.form.get('current_password') or ''
    new_password = request.form.get('new_password') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if not current_password or len(new_password) < 6:
        flash("Enter your current password and a new password of at least 6 characters.", "error")
        return redirect(url_for('home'))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "error")
        return redirect(url_for('home'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed.", "error")
        return redirect(url_for('home'))

    try:
        cur = conn.cursor()
        cur.execute("SELECT password_u FROM public.user_name WHERE sl_no = %s LIMIT 1", (uid,))
        row = cur.fetchone()
        if not row:
            cur.close()
            flash("User account not found.", "error")
            return redirect(url_for('home'))
        ok, _ = verify_user_password(row[0], current_password)
        if not ok:
            cur.close()
            flash("Current password is incorrect.", "error")
            return redirect(url_for('home'))

        cur.execute("UPDATE public.user_name SET password_u = %s WHERE sl_no = %s",
                    (hash_user_password(new_password), uid))
        conn.commit()
        cur.close()
        flash("✅ Your password has been reset successfully.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error resetting password: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for('home'))

@app.route("/logout", methods=["POST"])
def logout():
    if not verify_csrf_token():
        flash("Invalid logout request.", "error")
        return redirect(url_for('home'))
    session.clear()
    flash("You have been signed out.", "success")
    return redirect("/")

# ================================================
# PUBLIC WEATHER PROXY (Google Maps Platform)
# ================================================
_GMP_SOLUTION_ID = "gmp_mcp_codeassist_v1_aistudio"


def _get_gmp_api_key():
    return (os.getenv("VITE_GOOGLE_MAPS_API_KEY") or os.getenv("GOOGLE_MAPS_API_KEY") or "").strip()


def _gmp_fetch_json(url, method="GET", payload=None, extra_headers=None, timeout=10):
    headers = {"X-Goog-Maps-Solution-ID": _GMP_SOLUTION_ID}
    if extra_headers:
        headers.update(extra_headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")
        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            body = {"error": {"message": f"HTTP {e.code}"}}
        return e.code, body
    except Exception:
        return 502, {"error": {"message": "Unable to reach weather service."}}


def _parse_lat_lng(args):
    try:
        lat = float(args.get("lat", ""))
        lng = float(args.get("lng", ""))
    except (TypeError, ValueError):
        return None, None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
        return None, None
    return lat, lng


_WMO_MAP = {
    0: ("CLEAR", "Clear sky", "साफ़ आसमान"),
    1: ("MOSTLY_CLEAR", "Mainly clear", "मुख्यतः साफ़"),
    2: ("PARTLY_CLOUDY", "Partly cloudy", "आंशिक बादल"),
    3: ("CLOUDY", "Overcast", "घने बादल"),
    45: ("FOG", "Fog", "कोहरा"),
    48: ("FOG", "Rime fog", "घना कोहरा"),
    51: ("LIGHT_RAIN", "Light drizzle", "हल्की बूंदाबांदी"),
    53: ("DRIZZLE", "Moderate drizzle", "मध्यम बूंदाबांदी"),
    55: ("DRIZZLE", "Dense drizzle", "तेज़ बूंदाबांदी"),
    61: ("LIGHT_RAIN", "Light rain", "हल्की बारिश"),
    63: ("RAIN", "Moderate rain", "मध्यम बारिश"),
    65: ("HEAVY_RAIN", "Heavy rain", "भारी बारिश"),
    71: ("SNOW", "Light snow", "हल्की बर्फ़बारी"),
    73: ("SNOW", "Moderate snow", "मध्यम बर्फ़बारी"),
    75: ("SNOW", "Heavy snow", "भारी बर्फ़बारी"),
    80: ("RAIN_SHOWERS", "Light showers", "हल्की बौछारें"),
    81: ("RAIN_SHOWERS", "Rain showers", "बारिश की बौछारें"),
    82: ("HEAVY_RAIN", "Heavy showers", "तेज़ बौछारें"),
    95: ("THUNDERSTORM", "Thunderstorm", "गरज के साथ आंधी"),
    96: ("THUNDERSTORM", "Thunderstorm with hail", "ओलावृष्टि के साथ आंधी"),
    99: ("THUNDERSTORM", "Severe thunderstorm", "भीषण आंधी-तूफ़ान"),
}


def _deg_to_cardinal(deg):
    if deg is None:
        return ""
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[int((float(deg) + 11.25) / 22.5) % 16]


def _wmo_condition(code, lang="en"):
    ctype, desc_en, desc_hi = _WMO_MAP.get(int(code or 0), ("PARTLY_CLOUDY", "Partly cloudy", "आंशिक बादल"))
    return {"type": ctype, "description": {"text": desc_hi if lang == "hi" else desc_en}}


def _fetch_open_meteo_payload(lat, lng, units, lang="en"):
    is_imp = (units == "IMPERIAL")
    is_hi = (lang == "hi")
    temp_unit = "fahrenheit" if is_imp else "celsius"
    wind_unit = "mph" if is_imp else "kmh"
    precip_unit = "inch" if is_imp else "mm"

    qs = urllib.parse.urlencode({
        "latitude": lat,
        "longitude": lng,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,dew_point_2m,is_day,precipitation,weather_code,cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m",
        "hourly": "temperature_2m,precipitation_probability,weather_code,is_day,visibility",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,uv_index_max,precipitation_probability_max,relative_humidity_2m_mean,wind_speed_10m_max",
        "forecast_days": 7,
        "timezone": "auto",
        "temperature_unit": temp_unit,
        "wind_speed_unit": wind_unit,
        "precipitation_unit": precip_unit,
    })
    st, d = _gmp_fetch_json(f"https://api.open-meteo.com/v1/forecast?{qs}", timeout=10)
    if st != 200 or not d.get("current"):
        return st, {"error": "लाइव मौसम डेटा लोड नहीं हो सका।" if is_hi else "Unable to load live weather data."}

    cur = d["current"]
    h_raw = d.get("hourly") or {}
    h_times = h_raw.get("time") or []
    cur_hour_prefix = str(cur.get("time") or "")[:13]
    start_idx = 0
    for i, t in enumerate(h_times):
        if str(t)[:13] >= cur_hour_prefix:
            start_idx = i
            break

    hourly = []
    for i in range(start_idx, min(len(h_times), start_idx + 24)):
        t_str = str(h_times[i])
        try:
            hr = int(t_str[11:13])
        except Exception:
            hr = 0
        hourly.append({
            "interval": {"startTime": t_str},
            "displayDateTime": {"hours": hr},
            "isDaytime": bool((h_raw.get("is_day") or [1])[i] if i < len(h_raw.get("is_day") or []) else 1),
            "weatherCondition": _wmo_condition((h_raw.get("weather_code") or [0])[i] if i < len(h_raw.get("weather_code") or []) else 0, lang),
            "temperature": {"degrees": (h_raw.get("temperature_2m") or [None])[i] if i < len(h_raw.get("temperature_2m") or []) else None},
            "precipitation": {"probability": {"percent": (h_raw.get("precipitation_probability") or [0])[i] if i < len(h_raw.get("precipitation_probability") or []) else 0}},
        })

    vis_m = None
    h_vis = h_raw.get("visibility") or []
    if start_idx < len(h_vis) and h_vis[start_idx] is not None:
        vis_m = float(h_vis[start_idx])
    vis_dist = round((vis_m / 1609.34) if is_imp else (vis_m / 1000.0), 1) if vis_m is not None else None

    d_raw = d.get("daily") or {}
    d_times = d_raw.get("time") or []
    daily = []
    for i, t_str in enumerate(d_times[:7]):
        parts = str(t_str).split("-")
        disp = {"year": int(parts[0]), "month": int(parts[1]), "day": int(parts[2])} if len(parts) == 3 else {}
        d_cond = _wmo_condition((d_raw.get("weather_code") or [0])[i] if i < len(d_raw.get("weather_code") or []) else 0, lang)
        d_rain = (d_raw.get("precipitation_probability_max") or [0])[i] if i < len(d_raw.get("precipitation_probability_max") or []) else 0
        d_hum = (d_raw.get("relative_humidity_2m_mean") or [None])[i] if i < len(d_raw.get("relative_humidity_2m_mean") or []) else None
        d_uv = (d_raw.get("uv_index_max") or [None])[i] if i < len(d_raw.get("uv_index_max") or []) else None
        d_wind = (d_raw.get("wind_speed_10m_max") or [0])[i] if i < len(d_raw.get("wind_speed_10m_max") or []) else 0
        daily.append({
            "displayDate": disp,
            "maxTemperature": {"degrees": (d_raw.get("temperature_2m_max") or [None])[i] if i < len(d_raw.get("temperature_2m_max") or []) else None},
            "minTemperature": {"degrees": (d_raw.get("temperature_2m_min") or [None])[i] if i < len(d_raw.get("temperature_2m_min") or []) else None},
            "daytimeForecast": {
                "weatherCondition": d_cond,
                "relativeHumidity": d_hum,
                "uvIndex": round(d_uv) if isinstance(d_uv, (int, float)) else None,
                "precipitation": {"probability": {"percent": d_rain or 0}},
            },
            "nighttimeForecast": {
                "weatherCondition": d_cond,
                "precipitation": {"probability": {"percent": d_rain or 0}},
                "wind": {"speed": {"value": d_wind or 0}},
            },
            "sunEvents": {
                "sunriseTime": (d_raw.get("sunrise") or [None])[i] if i < len(d_raw.get("sunrise") or []) else None,
                "sunsetTime": (d_raw.get("sunset") or [None])[i] if i < len(d_raw.get("sunset") or []) else None,
            },
        })

    aq_qs = urllib.parse.urlencode({"latitude": lat, "longitude": lng, "current": "us_aqi,pm2_5"})
    aq_st, aq_raw = _gmp_fetch_json(f"https://air-quality-api.open-meteo.com/v1/air-quality?{aq_qs}", timeout=8)
    air_quality = None
    if aq_st == 200 and aq_raw.get("current"):
        aq_c = aq_raw["current"]
        aqi_val = aq_c.get("us_aqi")
        pm25_val = aq_c.get("pm_2_5")
        if aqi_val is not None:
            if is_hi:
                cat = "अच्छा" if aqi_val <= 50 else ("मध्यम" if aqi_val <= 100 else ("संवेदनशील" if aqi_val <= 150 else ("अस्वस्थ" if aqi_val <= 200 else "बहुत अस्वस्थ")))
                advice = "हवा की गुणवत्ता सामान्य खेती के काम के लिए बिल्कुल उपयुक्त है।" if aqi_val <= 50 else ("हवा की गुणवत्ता ठीक है; संवेदनशील लोग लंबे समय तक भारी श्रम कम करें।" if aqi_val <= 100 else "धूल या धुएं का स्तर बढ़ा हुआ है; लंबे समय तक खेत में काम करते समय मास्क का उपयोग करें।")
            else:
                cat = "Good" if aqi_val <= 50 else ("Moderate" if aqi_val <= 100 else ("Sensitive" if aqi_val <= 150 else ("Unhealthy" if aqi_val <= 200 else "Very Unhealthy")))
                advice = "Air quality is satisfactory for normal outdoor farm work." if aqi_val <= 50 else ("Air quality is acceptable; sensitive individuals should limit prolonged heavy exertion." if aqi_val <= 100 else "Elevated dust or smoke levels; consider wearing a mask during long outdoor fieldwork.")
            air_quality = {
                "indexes": [{"displayName": "US AQI", "aqi": aqi_val, "aqiDisplay": str(aqi_val), "category": cat}],
                "healthRecommendations": {"generalPopulation": advice},
                "pollutants": ([{"code": "pm25", "concentration": {"value": float(pm25_val), "units": "µg/m³"}}] if pm25_val is not None else []),
            }

    cur_uv = (d_raw.get("uv_index_max") or [None])[0] if d_raw.get("uv_index_max") else None
    rain_prob = (d_raw.get("precipitation_probability_max") or [0])[0] if d_raw.get("precipitation_probability_max") else 0
    return 200, {
        "provider": "open-meteo",
        "current": {
            "timeZone": {"id": d.get("timezone") or "UTC"},
            "isDaytime": bool(cur.get("is_day", 1)),
            "weatherCondition": _wmo_condition(cur.get("weather_code"), lang),
            "temperature": {"degrees": cur.get("temperature_2m")},
            "feelsLikeTemperature": {"degrees": cur.get("apparent_temperature")},
            "dewPoint": {"degrees": cur.get("dew_point_2m")},
            "relativeHumidity": cur.get("relative_humidity_2m"),
            "uvIndex": round(cur_uv) if isinstance(cur_uv, (int, float)) else None,
            "cloudCover": cur.get("cloud_cover"),
            "airPressure": {"meanSeaLevelMillibars": cur.get("pressure_msl")},
            "visibility": {"distance": vis_dist},
            "wind": {
                "speed": {"value": cur.get("wind_speed_10m")},
                "direction": {"cardinal": _deg_to_cardinal(cur.get("wind_direction_10m"))},
            },
            "precipitation": {
                "probability": {"percent": rain_prob or 0},
                "qpf": {"quantity": cur.get("precipitation") or 0},
            },
        },
        "hourly": hourly,
        "daily": daily,
        "airQuality": air_quality,
        "quota_exceeded": False,
    }


@app.route("/api/weather")
def api_weather():
    lat, lng = _parse_lat_lng(request.args)
    if lat is None or lng is None:
        return jsonify({"error": "Valid lat and lng query parameters are required."}), 400

    units = (request.args.get("units") or "METRIC").strip().upper()
    if units not in ("METRIC", "IMPERIAL"):
        units = "METRIC"
    lang = "hi" if (request.args.get("lang") or "").strip().lower() == "hi" else "en"

    api_key = _get_gmp_api_key()
    if api_key:
        base_q = urllib.parse.urlencode({
            "key": api_key,
            "location.latitude": lat,
            "location.longitude": lng,
            "unitsSystem": units,
            "languageCode": lang,
        })
        cur_status, cur_json = _gmp_fetch_json(f"https://weather.googleapis.com/v1/currentConditions:lookup?{base_q}")
        if cur_status == 429 or (cur_json.get("error") or {}).get("status") == "RESOURCE_EXHAUSTED":
            return jsonify({"error": "Daily weather quota reached. Please try again later.", "quota_exceeded": True}), 429
        if cur_status == 200:
            hour_q = urllib.parse.urlencode({
                "key": api_key,
                "location.latitude": lat,
                "location.longitude": lng,
                "hours": 24,
                "pageSize": 24,
                "unitsSystem": units,
                "languageCode": lang,
            })
            day_q = urllib.parse.urlencode({
                "key": api_key,
                "location.latitude": lat,
                "location.longitude": lng,
                "days": 7,
                "pageSize": 7,
                "unitsSystem": units,
                "languageCode": lang,
            })
            hour_status, hour_json = _gmp_fetch_json(f"https://weather.googleapis.com/v1/forecast/hours:lookup?{hour_q}")
            day_status, day_json = _gmp_fetch_json(f"https://weather.googleapis.com/v1/forecast/days:lookup?{day_q}")
            aq_url = f"https://airquality.googleapis.com/v1/currentConditions:lookup?{urllib.parse.urlencode({'key': api_key})}"
            aq_status, aq_json = _gmp_fetch_json(
                aq_url,
                method="POST",
                payload={
                    "universalAqi": True,
                    "location": {"latitude": lat, "longitude": lng},
                    "extraComputations": ["HEALTH_RECOMMENDATIONS", "POLLUTANT_CONCENTRATION"],
                    "languageCode": lang,
                },
            )
            return jsonify({
                "provider": "google",
                "current": cur_json,
                "hourly": hour_json.get("forecastHours", []) if hour_status == 200 else [],
                "daily": (day_json.get("forecastDays", [])[:7]) if day_status == 200 else [],
                "airQuality": aq_json if aq_status == 200 else None,
                "quota_exceeded": (hour_status == 429 or day_status == 429 or aq_status == 429),
            })

    st, payload = _fetch_open_meteo_payload(lat, lng, units, lang)
    return jsonify(payload), st


@app.route("/api/weather/geocode")
def api_weather_geocode():
    q = (request.args.get("q") or "").strip()
    if not q or len(q) > 120:
        return jsonify({"error": "Please enter a valid city or village name."}), 400
    lang = "hi" if (request.args.get("lang") or "").strip().lower() == "hi" else "en"

    api_key = _get_gmp_api_key()
    if api_key:
        encoded = urllib.parse.quote(q, safe="")
        url = f"https://geocode.googleapis.com/v4/geocode/address/{encoded}?languageCode={lang}"
        status, body = _gmp_fetch_json(
            url,
            extra_headers={
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": "results.location,results.formattedAddress,results.postalAddress",
            },
        )
        if status == 429 or (body.get("error") or {}).get("status") == "RESOURCE_EXHAUSTED":
            return jsonify({"error": "Location search quota reached.", "quota_exceeded": True}), 429
        if status == 200:
            return jsonify(body)

    qs = urllib.parse.urlencode({"name": q, "count": 1, "language": lang, "format": "json"})
    st, om = _gmp_fetch_json(f"https://geocoding-api.open-meteo.com/v1/search?{qs}", timeout=8)
    if st != 200:
        return jsonify({"error": "Unable to search that location."}), st
    items = om.get("results") or []
    mapped = []
    for it in items:
        mapped.append({
            "location": {"latitude": it.get("latitude"), "longitude": it.get("longitude")},
            "formattedAddress": ", ".join([p for p in [it.get("name"), it.get("admin1"), it.get("country")] if p]),
            "postalAddress": {"locality": it.get("name"), "administrativeArea": it.get("admin1"), "regionCode": it.get("country_code")},
        })
    return jsonify({"results": mapped})


@app.route("/api/weather/reverse")
def api_weather_reverse():
    lat, lng = _parse_lat_lng(request.args)
    if lat is None or lng is None:
        return jsonify({"error": "Valid lat and lng query parameters are required."}), 400
    lang = "hi" if (request.args.get("lang") or "").strip().lower() == "hi" else "en"

    api_key = _get_gmp_api_key()
    if api_key:
        qs = urllib.parse.urlencode({
            "location.latitude": lat,
            "location.longitude": lng,
            "languageCode": lang,
        })
        url = f"https://geocode.googleapis.com/v4/geocode/location?{qs}"
        status, body = _gmp_fetch_json(
            url,
            extra_headers={
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": "results.formattedAddress,results.addressComponents",
            },
        )
        if status == 429 or (body.get("error") or {}).get("status") == "RESOURCE_EXHAUSTED":
            return jsonify({"error": "Location lookup quota reached.", "quota_exceeded": True}), 429
        if status == 200 and body.get("results"):
            return jsonify(body)

    # Fallback 1: OpenStreetMap Nominatim (supports Hindi & English village/city names)
    nom_qs = urllib.parse.urlencode({
        "format": "jsonv2",
        "lat": lat,
        "lon": lng,
        "zoom": 14,
        "accept-language": lang,
    })
    nom_st, nom = _gmp_fetch_json(
        f"https://nominatim.openstreetmap.org/reverse?{nom_qs}",
        extra_headers={"User-Agent": "AgriLedgerWeather/1.0"},
        timeout=8,
    )
    if nom_st == 200 and isinstance(nom, dict) and (nom.get("address") or nom.get("display_name")):
        addr = nom.get("address") or {}
        place = (
            addr.get("village")
            or addr.get("town")
            or addr.get("city")
            or addr.get("municipality")
            or addr.get("suburb")
            or addr.get("hamlet")
            or addr.get("county")
            or addr.get("state_district")
            or ""
        )
        state = addr.get("state") or ""
        comps = []
        if place:
            comps.append({"longText": place, "types": ["locality"]})
        if state:
            comps.append({"longText": state, "types": ["administrative_area_level_1"]})
        formatted = ", ".join([p for p in [place, state] if p]) or nom.get("display_name") or ""
        if formatted:
            return jsonify({
                "provider": "nominatim",
                "results": [{"formattedAddress": formatted, "addressComponents": comps}],
            })

    # Fallback 2: Photon reverse geocoding
    ph_qs = urllib.parse.urlencode({"lat": lat, "lon": lng, "lang": "en"})
    ph_st, ph = _gmp_fetch_json(f"https://photon.komoot.io/reverse?{ph_qs}", timeout=8)
    if ph_st == 200 and isinstance(ph, dict) and ph.get("features"):
        props = (ph["features"][0] or {}).get("properties") or {}
        place = props.get("city") or props.get("town") or props.get("village") or props.get("district") or props.get("county") or props.get("name") or ""
        state = props.get("state") or ""
        comps = []
        if place:
            comps.append({"longText": place, "types": ["locality"]})
        if state:
            comps.append({"longText": state, "types": ["administrative_area_level_1"]})
        formatted = ", ".join([p for p in [place, state] if p])
        if formatted:
            return jsonify({
                "provider": "photon",
                "results": [{"formattedAddress": formatted, "addressComponents": comps}],
            })

    return jsonify({"results": []})


@app.route("/landing")
def landing():
    if session.get('user_id'):
        return redirect(url_for('home'))
    return render_template("landing.html")

# ================================================
# HOME + STOCK
# ================================================
@app.route("/")
@app.route("/index")
def home():
    if not session.get('user_id'):
        return render_template("landing.html")
    farmers = get_farmers_from_database()
    stock = get_fertilizer_stock()
    users_list = []
    if _user_has_permission('all'):
        conn = get_db_connection()
        if conn:
            try:
                ensure_user_tables(conn)
                cur = conn.cursor()
                cur.execute("""SELECT sl_no, user_name, user_category, phone, permissions
                               FROM public.user_name
                               ORDER BY sl_no ASC""")
                for r in cur.fetchall():
                    safe_cat = _normalize_category(r[2])
                    raw_perms = r[4] or ''
                    expanded_set = _expand_permissions(raw_perms, safe_cat)
                    users_list.append({
                        'sl_no': r[0],
                        'user_name': r[1],
                        'user_category': safe_cat,
                        'phone': str(int(r[3])) if r[3] is not None else '',
                        'permissions': raw_perms,
                        'expanded_perms': sorted(k for k in expanded_set if k in PERMISSION_LABELS),
                    })
                cur.close()
            except Exception as e:
                logger.error(f"Load users error: {e}")
            finally:
                conn.close()
    return render_template("home.html", farmers=farmers, stock=stock, users_list=users_list,
                           all_categories=ALL_CATEGORIES)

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
def ensure_fertilizer_purchase_columns(conn):
    cur = conn.cursor()
    cur.execute("ALTER TABLE public.fertilizer_purchase ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.fertilizer_purchase ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    conn.commit()
    cur.close()

@app.route("/fertilizer_purchase_form")
def fertilizer_purchase_form():
    conn = get_db_connection()
    if conn:
        try:
            ensure_fertilizer_purchase_columns(conn)
        except Exception as e:
            logger.warning(f"ensure_fertilizer_purchase_columns skipped: {e}")
        finally:
            conn.close()
    return render_template("fertilizer_purchase_form.html")

@app.route("/fertilizer_purchase_list")
def fertilizer_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        ensure_fertilizer_purchase_columns(conn)
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, i_date, permit_no, product_name, qty, rate, unit, amount, bill_path, farmer_name,
                              COALESCE(entered_by, ''),
                              COALESCE(TO_CHAR(entered_at, 'YYYY-MM-DD HH24:MI'), '')
                       FROM fertilizer_purchase ORDER BY i_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("fertilizer_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/fertilizer_purchase", methods=["POST"])
def insert_fertilizer_purchase():
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('fertilizer_purchase_form'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('fertilizer_purchase_form'))
    ensure_fertilizer_purchase_columns(conn)
    cur = conn.cursor()
    saved_file_path = None
    try:
        i_date = _normalize_entry_date(request.form.get('i_date', ''))
        permit_no = request.form.get('permit_no', '').strip()
        farmer_name = request.form.get('farmer_name', '').strip()
        entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]

        if not i_date or not permit_no or not farmer_name:
            flash('Date, permit number, and farmer name are required', 'error')
            return redirect(url_for('fertilizer_purchase_form'))

        file = request.files.get('bill_file')
        if not file or not file.filename or file.filename.strip() == '':
            flash('Bill/Photo upload is required. Please upload a file or capture one with the Camera.', 'error')
            return redirect(url_for('fertilizer_purchase_form'))

        if not allowed_file(file.filename):
            flash('Invalid Bill/Photo file type. Allowed formats: PDF, JPG, JPEG, PNG.', 'error')
            return redirect(url_for('fertilizer_purchase_form'))

        file.stream.seek(0, os.SEEK_END)
        file_size = file.stream.tell()
        file.stream.seek(0)
        if file_size <= 0 or file_size > 5 * 1024 * 1024:
            flash('Bill/Photo file must be non-empty and under 5 MB.', 'error')
            return redirect(url_for('fertilizer_purchase_form'))

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = secure_filename(file.filename) or 'bill.jpg'
        name, ext = os.path.splitext(filename)
        unique_filename = f"{name}_{timestamp}_{secrets.token_hex(4)}{ext.lower()}"
        saved_file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        file.save(saved_file_path)
        bill_path = f"/static/uploads/bills/{unique_filename}"

        inserted_count = 0
        for key in request.form.keys():
            if key.startswith('product_name_'):
                num = key.split('_')[-1]
                product_name = request.form.get(f'product_name_{num}', '').strip()
                qty = request.form.get(f'qty_{num}', '').strip()
                rate = request.form.get(f'rate_{num}', '').strip()
                unit = request.form.get(f'unit_{num}', 'KG').strip()
                if product_name and qty and rate:
                    cur.execute("""INSERT INTO fertilizer_purchase
                                   (i_date, permit_no, farmer_name, product_name, qty, rate, unit, bill_path, entered_by, entered_at)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)""",
                                (i_date, permit_no, farmer_name, product_name, float(qty), float(rate), unit, bill_path, entered_by))
                    inserted_count += 1

        if inserted_count == 0:
            conn.rollback()
            if saved_file_path and os.path.exists(saved_file_path):
                os.remove(saved_file_path)
            flash('Please fill at least one complete product entry.', 'error')
            return redirect(url_for('fertilizer_purchase_form'))

        conn.commit()
        flash('✅ Fertilizer purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        if saved_file_path and os.path.exists(saved_file_path):
            try:
                os.remove(saved_file_path)
            except OSError:
                pass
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
        i_date = _normalize_entry_date(request.form.get('i_date', ''))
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
def ensure_medicine_purchase_columns(conn):
    cur = conn.cursor()
    cur.execute("ALTER TABLE public.medicine_purchase ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.medicine_purchase ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    conn.commit()
    cur.close()

@app.route("/medicine_purchase_form")
def medicine_purchase_form():
    conn = get_db_connection()
    if conn:
        try:
            ensure_medicine_purchase_columns(conn)
        except Exception as e:
            logger.warning(f"ensure_medicine_purchase_columns skipped: {e}")
        finally:
            conn.close()
    return render_template("medicine_purchase_form.html")

@app.route("/medicine_purchase_list")
def medicine_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        ensure_medicine_purchase_columns(conn)
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, p_date, m_name, qty, unit_qty, unit,
                              (qty * unit_qty) as total_qty, price, amount, bill_path, medi_use_for,
                              COALESCE(entered_by, ''),
                              COALESCE(TO_CHAR(entered_at, 'YYYY-MM-DD HH24:MI'), '')
                       FROM medicine_purchase ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("medicine_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/medicine_purchase", methods=["POST"])
def insert_medicine_purchase():
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('medicine_purchase_form'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('medicine_purchase_form'))
    ensure_medicine_purchase_columns(conn)
    cur = conn.cursor()
    saved_file_path = None
    try:
        p_date = _normalize_entry_date(request.form.get('p_date', ''))
        entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('medicine_purchase_form'))

        file = request.files.get('bill_file')
        if not file or not file.filename or file.filename.strip() == '':
            flash('Bill/Photo upload is required. Please upload a file or capture one with the Camera.', 'error')
            return redirect(url_for('medicine_purchase_form'))

        if not allowed_file(file.filename):
            flash('Invalid Bill/Photo file type. Allowed formats: PDF, JPG, JPEG, PNG.', 'error')
            return redirect(url_for('medicine_purchase_form'))

        file.stream.seek(0, os.SEEK_END)
        file_size = file.stream.tell()
        file.stream.seek(0)
        if file_size <= 0 or file_size > 5 * 1024 * 1024:
            flash('Bill/Photo file must be non-empty and under 5 MB.', 'error')
            return redirect(url_for('medicine_purchase_form'))

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = secure_filename(file.filename) or 'bill.jpg'
        name, ext = os.path.splitext(filename)
        unique_filename = f"{name}_{timestamp}_{secrets.token_hex(4)}{ext.lower()}"
        saved_file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        file.save(saved_file_path)
        bill_path = f"/static/uploads/bills/{unique_filename}"

        inserted_count = 0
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
                                   (p_date, m_name, qty, unit_qty, unit, price, bill_path, medi_use_for, entered_by, entered_at)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)""",
                                (p_date, m_name, float(qty), float(unit_qty), unit, float(price), bill_path, medi_use_for or None, entered_by))
                    inserted_count += 1

        if inserted_count == 0:
            conn.rollback()
            if saved_file_path and os.path.exists(saved_file_path):
                os.remove(saved_file_path)
            flash('Please fill at least one complete medicine entry.', 'error')
            return redirect(url_for('medicine_purchase_form'))

        conn.commit()
        flash('✅ Medicine purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        if saved_file_path and os.path.exists(saved_file_path):
            try:
                os.remove(saved_file_path)
            except OSError:
                pass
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
        p_date = _normalize_entry_date(request.form.get('p_date', ''))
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
def ensure_weedicide_purchase_columns(conn):
    cur = conn.cursor()
    cur.execute("ALTER TABLE public.weedicide_purchase ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.weedicide_purchase ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    conn.commit()
    cur.close()

@app.route("/weedicide_purchase_form")
def weedicide_purchase_form():
    conn = get_db_connection()
    if conn:
        try:
            ensure_weedicide_purchase_columns(conn)
        except Exception as e:
            logger.warning(f"ensure_weedicide_purchase_columns skipped: {e}")
        finally:
            conn.close()
    return render_template("weedicide_purchase_form.html")

@app.route("/weedicide_purchase_list")
def weedicide_purchase_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        ensure_weedicide_purchase_columns(conn)
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, p_date, m_name, qty, unit_qty, unit,
                              (qty * unit_qty) as total_qty, price, amount, bill_path,
                              COALESCE(entered_by, ''),
                              COALESCE(TO_CHAR(entered_at, 'YYYY-MM-DD HH24:MI'), '')
                       FROM weedicide_purchase ORDER BY p_date DESC, sl_no DESC""")
        purchases = cur.fetchall()
        cur.close(); conn.close()
        return render_template("weedicide_purchase_list.html", purchases=purchases)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/weedicide_purchase", methods=["POST"])
def insert_weedicide_purchase():
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('weedicide_purchase_form'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('weedicide_purchase_form'))
    ensure_weedicide_purchase_columns(conn)
    cur = conn.cursor()
    saved_file_path = None
    try:
        p_date = _normalize_entry_date(request.form.get('p_date', ''))
        entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]
        if not p_date:
            flash('Date is required', 'error')
            return redirect(url_for('weedicide_purchase_form'))

        file = request.files.get('bill_file')
        if not file or not file.filename or file.filename.strip() == '':
            flash('Bill/Photo upload is required. Please upload a file or capture one with the Camera.', 'error')
            return redirect(url_for('weedicide_purchase_form'))

        if not allowed_file(file.filename):
            flash('Invalid Bill/Photo file type. Allowed formats: PDF, JPG, JPEG, PNG.', 'error')
            return redirect(url_for('weedicide_purchase_form'))

        file.stream.seek(0, os.SEEK_END)
        file_size = file.stream.tell()
        file.stream.seek(0)
        if file_size <= 0 or file_size > 5 * 1024 * 1024:
            flash('Bill/Photo file must be non-empty and under 5 MB.', 'error')
            return redirect(url_for('weedicide_purchase_form'))

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = secure_filename(file.filename) or 'bill.jpg'
        name, ext = os.path.splitext(filename)
        unique_filename = f"{name}_{timestamp}_{secrets.token_hex(4)}{ext.lower()}"
        saved_file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        file.save(saved_file_path)
        bill_path = f"/static/uploads/bills/{unique_filename}"

        inserted_count = 0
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
                                   (p_date, m_name, qty, unit_qty, unit, price, bill_path, entered_by, entered_at)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)""",
                                (p_date, m_name, float(qty), float(unit_qty), unit, float(price), bill_path, entered_by))
                    inserted_count += 1

        if inserted_count == 0:
            conn.rollback()
            if saved_file_path and os.path.exists(saved_file_path):
                os.remove(saved_file_path)
            flash('Please fill at least one complete weedicide entry.', 'error')
            return redirect(url_for('weedicide_purchase_form'))

        conn.commit()
        flash('✅ Weedicide purchase record(s) saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        if saved_file_path and os.path.exists(saved_file_path):
            try:
                os.remove(saved_file_path)
            except OSError:
                pass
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
        p_date = _normalize_entry_date(request.form.get('p_date', ''))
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
def ensure_sugarcane_n_columns(conn):
    cur = conn.cursor()
    cur.execute("ALTER TABLE public.sugarcane_n ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.sugarcane_n ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    conn.commit()
    cur.close()

@app.route("/sugarcane_form")
def sugarcane_form():
    conn = get_db_connection()
    if conn:
        try:
            ensure_sugarcane_n_columns(conn)
        except Exception as e:
            logger.warning(f"ensure_sugarcane_n_columns skipped: {e}")
        finally:
            conn.close()
    return render_template("sugarcane_form.html", names=get_batayidars())

@app.route("/sugarcane_list")
def sugarcane_list():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    try:
        ensure_sugarcane_n_columns(conn)
        cur = conn.cursor()
        cur.execute("""SELECT sl_no, s_date, slipno, vehicle, contractor, net_wet, rate, amount,
                              transport_charge, t_amount, harvesting_charge, h_amount, net_amount,
                              name_batayidar, reasion, receipt, COALESCE(entered_by, ''), entered_at
                       FROM sugarcane_n ORDER BY s_date DESC, sl_no DESC""")
        entries = cur.fetchall()
        cur.close(); conn.close()
        return render_template("sugarcane_list.html", entries=entries)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))

@app.route("/insert/sugarcane_n", methods=["POST"])
def insert_sugarcane_n():
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('sugarcane_form'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_form'))
    ensure_sugarcane_n_columns(conn)
    cur = conn.cursor()
    saved_file_path = None
    try:
        s_date = _normalize_entry_date(request.form.get('s_date', ''))
        slipno = request.form.get('slipno', '').strip()
        vehicle = request.form.get('vehicle', '').strip()
        contractor = request.form.get('contractor', '').strip()
        net_wet = request.form.get('net_wet', '').strip()
        rate = request.form.get('rate', '').strip()
        transport_charge = request.form.get('transport_charge', '').strip()
        harvesting_charge = request.form.get('harvesting_charge', '').strip()
        name_batayidar = request.form.get('name_batayidar', '').strip()
        reasion = request.form.get('reasion', '').strip()
        entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]

        if not (s_date and slipno and vehicle and contractor and net_wet and rate and transport_charge and harvesting_charge and name_batayidar):
            flash('Please fill all required sugarcane harvest fields.', 'error')
            return redirect(url_for('sugarcane_form'))

        file = request.files.get('receipt_file')
        if not file or not file.filename or file.filename.strip() == '':
            flash('Receipt / Bill upload is required. Please upload a file or capture one with the Camera.', 'error')
            return redirect(url_for('sugarcane_form'))

        if not allowed_file(file.filename):
            flash('Invalid Receipt / Bill file type. Allowed formats: PDF, JPG, JPEG, PNG.', 'error')
            return redirect(url_for('sugarcane_form'))

        file.stream.seek(0, os.SEEK_END)
        file_size = file.stream.tell()
        file.stream.seek(0)
        if file_size <= 0 or file_size > 5 * 1024 * 1024:
            flash('Receipt / Bill file must be non-empty and under 5 MB.', 'error')
            return redirect(url_for('sugarcane_form'))

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = secure_filename(file.filename) or 'receipt.jpg'
        name, ext = os.path.splitext(filename)
        unique_filename = f"{name}_{timestamp}_{secrets.token_hex(4)}{ext.lower()}"
        saved_file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        file.save(saved_file_path)
        receipt_path = f"/static/uploads/bills/{unique_filename}"

        cur.execute("""INSERT INTO sugarcane_n
                       (s_date, slipno, vehicle, contractor, net_wet, rate,
                        transport_charge, harvesting_charge, name_batayidar, reasion, receipt, entered_by, entered_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)""",
                    (s_date, slipno, vehicle, contractor, net_wet, rate,
                     transport_charge, harvesting_charge, name_batayidar, reasion, receipt_path, entered_by))
        conn.commit()
        invalidate_fy_settings_cache()
        flash('✅ Sugarcane record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        if saved_file_path and os.path.exists(saved_file_path):
            try:
                os.remove(saved_file_path)
            except OSError:
                pass
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_form'))

def _get_sugarcane_transport_columns(conn):
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'sugarcane_transport'
        """)
        return {r[0] for r in cur.fetchall()}
    except Exception:
        return set()
    finally:
        cur.close()

def ensure_sugarcane_transport_columns(conn):
    cur = conn.cursor()
    cur.execute("ALTER TABLE public.sugarcane_transport ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.sugarcane_transport ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
    cur.execute("ALTER TABLE public.sugarcane_transport ADD COLUMN IF NOT EXISTS paid BOOLEAN DEFAULT FALSE")
    cur.execute("ALTER TABLE public.sugarcane_transport ADD COLUMN IF NOT EXISTS phone VARCHAR(20)")
    conn.commit()
    cur.close()

@app.route("/sugarcane_transport_form")
def sugarcane_transport_form():
    conn = get_db_connection()
    if conn:
        try:
            ensure_sugarcane_transport_columns(conn)
        except Exception as e:
            logger.warning(f"ensure_sugarcane_transport_columns skipped: {e}")
        finally:
            conn.close()
    return render_template("sugarcane_transport_form.html")

@app.route("/insert/sugarcane_transport", methods=["POST"])
def insert_sugarcane_transport():
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return redirect(url_for('sugarcane_transport_form'))

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_transport_form'))
    ensure_sugarcane_transport_columns(conn)
    cur = conn.cursor()
    try:
        i_date = _normalize_entry_date(request.form.get('i_date', ''))
        slip_no = request.form.get('slip_no', '').strip()
        i_name = _normalize_hindi_farmer_name(request.form.get('i_name', ''))
        phone = re.sub(r'\D', '', (request.form.get('phone') or '').strip())
        wet = request.form.get('wet', '').strip()
        transport_charge = request.form.get('transport_charge', '').strip()
        entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]

        if not (i_date and slip_no and i_name and phone and wet and transport_charge):
            flash('Please fill all required sugarcane transport fields.', 'error')
            return redirect(url_for('sugarcane_transport_form'))

        if len(phone) != 10:
            flash('Please enter a valid 10-digit phone number.', 'error')
            return redirect(url_for('sugarcane_transport_form'))

        cols = _get_sugarcane_transport_columns(conn)
        if 'phone_number' in cols:
            cur.execute("""INSERT INTO sugarcane_transport
                           (i_date, slip_no, i_name, phone, phone_number, wet, transport_charge, entered_by, entered_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)""",
                        (i_date, slip_no, i_name, phone, phone, wet, transport_charge, entered_by))
        else:
            cur.execute("""INSERT INTO sugarcane_transport
                           (i_date, slip_no, i_name, phone, wet, transport_charge, entered_by, entered_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)""",
                        (i_date, slip_no, i_name, phone, wet, transport_charge, entered_by))
        conn.commit()
        flash('✅ Transport record saved successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error: {str(e)}', 'error')
    finally:
        cur.close(); conn.close()
    return redirect(url_for('sugarcane_transport_form'))

@app.route("/update/sugarcane_transport/<int:sl_no>", methods=["POST"])
def update_sugarcane_transport(sl_no):
    next_farmer = (request.form.get('return_farmer') or '').strip()
    next_fy = (request.form.get('return_fy') or 'all').strip()
    next_from = (request.form.get('return_from_date') or '').strip()
    next_to = (request.form.get('return_to_date') or '').strip()
    back_kwargs = {}
    if next_farmer:
        back_kwargs['farmer_name'] = next_farmer
    if next_fy:
        back_kwargs['fy'] = next_fy
    if next_from:
        back_kwargs['from_date'] = next_from
    if next_to:
        back_kwargs['to_date'] = next_to
    back = redirect(url_for('sugarcane_transport_report', **back_kwargs))

    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "error")
        return back

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return back

    cur = conn.cursor()
    try:
        ensure_sugarcane_transport_columns(conn)
        i_date = _normalize_entry_date(request.form.get('i_date', ''))
        slip_no = (request.form.get('slip_no') or '').strip()
        i_name = _normalize_hindi_farmer_name(request.form.get('i_name', ''))
        phone_raw = (request.form.get('phone') or '').strip()
        phone = re.sub(r'\D', '', phone_raw)
        wet_raw = (request.form.get('wet') or '').strip()
        charge_raw = (request.form.get('transport_charge') or '').strip()
        paid_val = (request.form.get('paid') or '').strip().lower() in ('1', 'true', 'yes', 'paid', 'on')

        if not (i_date and slip_no and i_name and wet_raw and charge_raw):
            flash('Please fill all required transport fields.', 'error')
            return back

        if phone and len(phone) != 10:
            flash('Phone number must be 10 digits (or leave blank).', 'error')
            return back

        try:
            wet = float(wet_raw)
            transport_charge = float(charge_raw)
            if wet < 0 or transport_charge < 0:
                raise ValueError("negative")
        except (ValueError, TypeError):
            flash('Weight and transport charge must be valid non-negative numbers.', 'error')
            return back

        cur.execute("""
            SELECT column_name, COALESCE(is_generated, 'NEVER')
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'sugarcane_transport'
        """)
        col_meta = {r[0]: r[1] for r in cur.fetchall()}

        sets = [
            "i_date = %s",
            "slip_no = %s",
            "i_name = %s",
            "wet = %s",
            "transport_charge = %s",
            "paid = %s",
        ]
        params = [i_date, slip_no, i_name, wet, transport_charge, paid_val]

        phone_to_save = phone or None
        if 'phone' in col_meta:
            sets.append("phone = %s")
            params.append(phone_to_save)
        if 'phone_number' in col_meta:
            sets.append("phone_number = %s")
            params.append(phone_to_save)
        if 'amount' in col_meta and col_meta['amount'] == 'NEVER':
            sets.append("amount = %s")
            params.append(round(wet * transport_charge, 2))

        params.append(sl_no)
        cur.execute(f"UPDATE sugarcane_transport SET {', '.join(sets)} WHERE sl_no = %s", params)
        if cur.rowcount == 0:
            conn.rollback()
            flash('Transport record not found.', 'error')
            return back
        conn.commit()
        flash('✅ Transport record updated successfully!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Error updating record: {str(e)}', 'error')
    finally:
        cur.close()
        conn.close()
    return back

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
        ensure_sugarcane_n_columns(conn)
        cur = conn.cursor()
        is_post_submit = request.method == 'POST'
        raw_src = request.form if is_post_submit else request.args
        selected_farmer = raw_src.get('farmer', '')
        from_date = raw_src.get('from_date', '').strip()
        to_date = raw_src.get('to_date', '').strip()
        selected_fy = raw_src.get('fy', '').strip()
        allow_auto = not (is_post_submit and ('from_date' in request.form or 'to_date' in request.form or 'fy' in request.form))
        if not is_post_submit and ('fy' in request.args or 'from_date' in request.args or 'to_date' in request.args):
            allow_auto = False
        from_date, to_date, selected_fy = resolve_fy_state('sugarcane', from_date, to_date, selected_fy, allow_auto=allow_auto)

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
                                  transport_charge, t_amount, harvesting_charge, h_amount, net_amount,
                                  COALESCE(entered_by, ''), entered_at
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

def _build_sugarcane_pdf_reportlab(
    farmer, from_date, to_date, sugarcane_rows, fertilizer_rows, medicine_rows,
    s_amount, s_net_wet, s_t_amt, s_h_amt, s_tc, s_net_amount,
    f_total, m_total, total_expenses, net_amount, half_harvest, quarter_share, farmer_share,
    print_date
):
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4),
        topMargin=8*mm, bottomMargin=8*mm, leftMargin=8*mm, rightMargin=8*mm
    )
    styles = getSampleStyleSheet()
    base_font = HINDI_FONT
    bold_font = HINDI_BOLD_FONT

    def _d(v): return v.strftime('%d/%m/%y') if v else ''
    def _n(v):
        try: return f"{float(v or 0):,.2f}"
        except Exception: return "0.00"
    def _esc(v):
        s = str(v) if v is not None else ''
        return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    accent = colors.HexColor('#4a7c4e')
    hdr_bg = colors.HexColor('#d9e2d3')
    sec_bg = colors.HexColor('#e6ebe0')
    tot_bg = colors.HexColor('#f0f4ee')
    bd_light = colors.HexColor('#d9e2d3')

    title_st = ParagraphStyle('ScTitle', parent=styles['Normal'], fontName=bold_font, fontSize=16, leading=20, textColor=colors.HexColor('#2e6b3e'))
    meta_st = ParagraphStyle('ScMeta', parent=styles['Normal'], fontName=base_font, fontSize=10, leading=13, textColor=colors.HexColor('#1f2d24'))
    meta_r_st = ParagraphStyle('ScMetaR', parent=meta_st, alignment=2)
    sec_st = ParagraphStyle('ScSec', parent=styles['Normal'], fontName=bold_font, fontSize=9.5, leading=12, textColor=colors.HexColor('#1f2d24'), backColor=sec_bg, spaceBefore=6, spaceAfter=2, leftIndent=2)
    cell_st = ParagraphStyle('ScCell', parent=styles['Normal'], fontName=base_font, fontSize=7, leading=8.5, textColor=colors.HexColor('#1f2d24'))

    date_range_str = ""
    if from_date and to_date:
        date_range_str = f" &nbsp;|&nbsp; <b>Period:</b> {_esc(from_date)} to {_esc(to_date)}"
    elif from_date:
        date_range_str = f" &nbsp;|&nbsp; <b>From:</b> {_esc(from_date)}"
    elif to_date:
        date_range_str = f" &nbsp;|&nbsp; <b>To:</b> {_esc(to_date)}"

    elems = []
    hdr_tbl = Table([[Paragraph("Sugarcane Report", title_st)]], colWidths=[doc.width])
    hdr_tbl.setStyle(TableStyle([
        ('LINEBELOW', (0, 0), (-1, -1), 1.6, accent),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elems.append(hdr_tbl)
    elems.append(Spacer(1, 2*mm))

    meta_tbl = Table(
        [[Paragraph(f"<b>Farmer:</b> {_esc(farmer)}{date_range_str}", meta_st),
          Paragraph(f"<b>Date:</b> {_esc(print_date)}", meta_r_st)]],
        colWidths=[doc.width * 0.70, doc.width * 0.30]
    )
    meta_tbl.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    elems.append(meta_tbl)
    elems.append(Spacer(1, 2*mm))

    # Financial Summary Strip (2 rows x 5 cards)
    sum_rows = [
        [
            Paragraph(f"<b>Harvest Revenue</b><br/>Rs. {s_amount:,.2f}", cell_st),
            Paragraph(f"<b>Net Weight</b><br/>{s_net_wet:,.2f} Qt", cell_st),
            Paragraph(f"<b>Transport</b><br/>Rs. {s_t_amt:,.2f}", cell_st),
            Paragraph(f"<b>Fertilizer</b><br/>Rs. {f_total:,.2f}", cell_st),
            Paragraph(f"<b>Medicine</b><br/>Rs. {m_total:,.2f}", cell_st),
        ],
        [
            Paragraph(f"<b>Total Expenses</b><br/>Rs. {total_expenses:,.2f}", cell_st),
            Paragraph(f"<b>Net Amount</b><br/>Rs. {net_amount:,.2f}", cell_st),
            Paragraph(f"<b>Quarter Share</b><br/>Rs. {quarter_share:,.2f}", cell_st),
            Paragraph(f"<b>Half Harvest</b><br/>Rs. {half_harvest:,.2f}", cell_st),
            Paragraph(f"<b>FARMER FINAL SHARE</b><br/><b>Rs. {farmer_share:,.2f}</b>", cell_st),
        ],
    ]
    sum_tbl = Table(sum_rows, colWidths=[doc.width / 5.0] * 5)
    sum_tbl.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), base_font),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f6f8f5')),
        ('BACKGROUND', (4, 1), (4, 1), colors.HexColor('#e8f1e4')),
        ('BOX', (0, 0), (-1, -1), 0.6, accent),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, bd_light),
        ('BOX', (4, 1), (4, 1), 1.2, accent),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elems.append(sum_tbl)

    # Sugarcane Transactions
    elems.append(Paragraph("SUGARCANE TRANSACTIONS", sec_st))
    sc_data = [["Date", "Slip", "Vehicle", "Contractor", "Wet(Qt)", "Rate", "Amount", "Trans", "T.Amt", "Harv", "H.Amt", "Net Amt", "By"]]
    for r in sugarcane_rows:
        sc_data.append([
            _d(r[0]), str(r[1] or ''), str(r[2] or ''), Paragraph(_esc(r[3] or ''), cell_st),
            _n(r[4]), _n(r[5]), f"Rs. {_n(r[6])}", _n(r[7]), _n(r[8]), _n(r[9]), _n(r[10]), _n(r[11]),
            Paragraph(_esc(r[12] or '-'), cell_st)
        ])
    if not sugarcane_rows:
        sc_data.append(["No records"] + [""] * 12)
    sc_data.append(["TOTAL", "", "", "", _n(s_net_wet), "", f"Rs. {_n(s_amount)}", _n(s_tc), f"Rs. {_n(s_t_amt)}", "", f"Rs. {_n(s_h_amt)}", f"Rs. {_n(s_net_amount)}", ""])
    sc_w = [doc.width * x for x in (0.065, 0.06, 0.075, 0.11, 0.065, 0.065, 0.095, 0.065, 0.08, 0.06, 0.08, 0.095, 0.085)]
    sc_tbl = Table(sc_data, colWidths=sc_w, repeatRows=1)
    sc_st = [
        ('FONTNAME', (0, 0), (-1, 0), bold_font),
        ('FONTNAME', (0, 1), (-1, -2), base_font),
        ('FONTNAME', (0, -1), (-1, -1), bold_font),
        ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
        ('BACKGROUND', (0, -1), (-1, -1), tot_bg),
        ('GRID', (0, 0), (-1, -1), 0.4, bd_light),
        ('LINEABOVE', (0, -1), (-1, -1), 1.0, accent),
        ('ALIGN', (4, 0), (11, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2.5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2.5),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('SPAN', (0, -1), (3, -1)),
    ]
    if not sugarcane_rows:
        sc_st.extend([('SPAN', (0, 1), (-1, 1)), ('ALIGN', (0, 1), (-1, 1), 'CENTER')])
    sc_tbl.setStyle(TableStyle(sc_st))
    elems.append(sc_tbl)

    # Fertilizer & Medicine
    for heading, rows_list, tot_val, col2 in (
        ("FERTILIZER TRANSACTIONS", fertilizer_rows, f_total, "Product"),
        ("MEDICINE TRANSACTIONS", medicine_rows, m_total, "Medicine"),
    ):
        elems.append(Paragraph(heading, sec_st))
        tbl_d = [["Date", col2, "Qty", "Price", "Amount"]]
        for r in rows_list:
            tbl_d.append([_d(r[0]), Paragraph(_esc(r[1] or ''), cell_st), _n(r[2]), f"Rs. {_n(r[3])}", f"Rs. {_n(r[4])}"])
        if not rows_list:
            tbl_d.append(["No records", "", "", "", ""])
        tbl_d.append(["Total", "", "", "", f"Rs. {_n(tot_val)}"])
        sub_tbl = Table(tbl_d, colWidths=[doc.width*0.12, doc.width*0.42, doc.width*0.14, doc.width*0.16, doc.width*0.16], repeatRows=1)
        sub_st = [
            ('FONTNAME', (0, 0), (-1, 0), bold_font),
            ('FONTNAME', (0, 1), (-1, -2), base_font),
            ('FONTNAME', (0, -1), (-1, -1), bold_font),
            ('FONTSIZE', (0, 0), (-1, -1), 7.5),
            ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
            ('BACKGROUND', (0, -1), (-1, -1), tot_bg),
            ('GRID', (0, 0), (-1, -1), 0.4, bd_light),
            ('LINEABOVE', (0, -1), (-1, -1), 1.0, accent),
            ('ALIGN', (2, 0), (4, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ('SPAN', (0, -1), (3, -1)),
        ]
        if not rows_list:
            sub_st.extend([('SPAN', (0, 1), (-1, 1)), ('ALIGN', (0, 1), (-1, 1), 'CENTER')])
        sub_tbl.setStyle(TableStyle(sub_st))
        elems.append(sub_tbl)

    doc.build(elems)
    buf.seek(0)
    return buf.getvalue()


@app.route("/download-sugarcane-pdf")
def download_sugarcane_pdf():
    try:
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
        ensure_sugarcane_n_columns(conn)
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
                              transport_charge, t_amount, harvesting_charge, h_amount, net_amount,
                              COALESCE(entered_by, ''), entered_at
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

        print_date = datetime.now().strftime('%d/%m/%Y %H:%M')

        pdf_bytes = None
        if PLAYWRIGHT_AVAILABLE:
            sc_rows = "".join(f"""<tr>
                <td>{_d(r[0])}</td><td>{_esc(r[1])}</td>
                <td>{_esc(r[2])}</td><td>{_esc(r[3])}</td>
                <td class="num">{_n(r[4])}</td><td class="num">{_n(r[5])}</td>
                <td class="num">Rs. {_n(r[6])}</td><td class="num">{_n(r[7])}</td>
                <td class="num">{_n(r[8])}</td><td class="num">{_n(r[9])}</td>
                <td class="num">{_n(r[10])}</td><td class="num">{_n(r[11])}</td>
                <td>{_esc(r[12] or '—')}</td>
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
    <span><b>Farmer:</b> {_esc(farmer)}{date_range_str}</span>
    <span><b>Date:</b> {print_date}</span>
</div>
<div class="cols">
<div class="left">
    <h2>SUGARCANE TRANSACTIONS</h2>
    <table><thead><tr>
        <th>Date</th><th>Slip No</th><th>Vehicle</th><th>Contractor</th>
        <th class="num">Net Wet (Quintal)</th><th class="num">Rate</th>
        <th class="num">Amount</th><th class="num">Transport</th>
        <th class="num">T.Amount</th><th class="num">Harvesting</th>
        <th class="num">H.Amount</th><th class="num">Net Amount</th><th>Entered By</th>
    </tr></thead><tbody>
        {sc_rows or '<tr><td colspan="13" style="text-align:center;">No records</td></tr>'}
        <tr class="total"><td colspan="4"><b>TOTAL</b></td>
            <td class="num"><b>{_n(s_net_wet)}</b></td><td></td>
            <td class="num"><b>Rs. {_n(s_amount)}</b></td>
            <td class="num"><b>{_n(s_tc)}</b></td>
            <td class="num"><b>Rs. {_n(s_t_amt)}</b></td><td></td>
            <td class="num"><b>Rs. {_n(s_h_amt)}</b></td>
            <td class="num"><b>Rs. {_n(s_net_amount)}</b></td>
            <td></td>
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
        <div class="value">{s_net_wet:,.2f} Quintal</div></div>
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

            pdf_bytes = _render_html_to_pdf_via_playwright(
                html, format='A4', landscape=True,
                margin={'top': '8mm', 'bottom': '8mm', 'left': '8mm', 'right': '8mm'}
            )

        if not pdf_bytes:
            pdf_bytes = _build_sugarcane_pdf_reportlab(
                farmer, from_date, to_date, sugarcane_rows, fertilizer_rows, medicine_rows,
                s_amount, s_net_wet, s_t_amt, s_h_amt, s_tc, s_net_amount,
                f_total, m_total, total_expenses, net_amount, half_harvest, quarter_share, farmer_share,
                print_date
            )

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
def _daily_entry_locked(cur, conn, sl_no, paid_flag):
    """An entry that already has payments must not have its money fields changed."""
    if paid_flag:
        return True
    try:
        cur.execute("SELECT COUNT(*) FROM payment_transactions WHERE sl_no = %s", (sl_no,))
        return (cur.fetchone()[0] or 0) > 0
    except Exception:
        conn.rollback()          # payment_transactions missing -> treat as no payments
        return False

def _get_daily_tractor_columns(cur, conn):
    """Return lowercase column names present on daily_tractor, or empty set on failure."""
    try:
        cur.execute("""
            SELECT LOWER(column_name)
            FROM information_schema.columns
            WHERE table_name = 'daily_tractor'
              AND table_schema = ANY(current_schemas(FALSE))
        """)
        cols = {r[0] for r in cur.fetchall() if r and r[0]}
        if cols:
            return cols
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.debug(f"_get_daily_tractor_columns info_schema fallback: {e}")
    try:
        cur.execute("SELECT * FROM daily_tractor LIMIT 0")
        return {d[0].lower() for d in (cur.description or []) if d and d[0]}
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.debug(f"_get_daily_tractor_columns describe failed: {e}")
        return set()

def ensure_daily_tractor_whatsapp_column(conn):
    for tbl in ("daily_tractor", "public.daily_tractor"):
        try:
            cur = conn.cursor()
            cur.execute(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS whatsapp_full_sent BOOLEAN NOT NULL DEFAULT FALSE")
            conn.commit()
            cur.close()
            return True
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.debug(f"ensure_daily_tractor_whatsapp_column ({tbl}) skipped: {e}")
    return False

def _fmt_entry_date_short(val):
    if val is None:
        return ''
    if hasattr(val, 'strftime'):
        return val.strftime('%d/%m/%y')
    norm = _normalize_entry_date(str(val))
    if norm and re.match(r'^\d{4}-\d{2}-\d{2}$', norm):
        try:
            return datetime.strptime(norm, '%Y-%m-%d').strftime('%d/%m/%y')
        except ValueError:
            pass
    return str(val).strip()

def _fmt_entry_date_iso(val):
    if val is None:
        return ''
    if hasattr(val, 'isoformat'):
        return val.isoformat()[:10]
    norm = _normalize_entry_date(str(val))
    return norm or ''


@app.route("/tractor_daily_form")
def tractor_daily_form():
    reason_options = list(TRACTOR_REASON_OPTIONS)
    edit_id = request.args.get('edit', type=int)
    selected_farmer = request.args.get('farmer_name', '').strip()
    entries = []
    farmer_names = []
    farmer_phones = {}
    edit_entry = None

    conn = get_db_connection()
    if conn:
        cur = None
        try:
            ensure_daily_tractor_whatsapp_column(conn)
            cur = conn.cursor()
            dt_cols = _get_daily_tractor_columns(cur, conn)
            has_paid = (not dt_cols) or ('paid' in dt_cols)
            has_rem_bal = (not dt_cols) or ('remaining_balance' in dt_cols)
            has_wa_sent = (not dt_cols) or ('whatsapp_full_sent' in dt_cols)
            has_phone = (not dt_cols) or ('phone' in dt_cols)
            has_total_time = (not dt_cols) or ('total_time' in dt_cols)
            has_bal_amt = (not dt_cols) or ('balance_amount' in dt_cols)
            has_reason = (not dt_cols) or ('reason' in dt_cols)

            # 1) Distinct farmer names
            try:
                cur.execute("""
                    SELECT DISTINCT iname
                    FROM daily_tractor
                    WHERE iname IS NOT NULL AND TRIM(iname) != ''
                    ORDER BY iname
                """)
                farmer_names = [r[0] for r in cur.fetchall()]
            except Exception as e:
                conn.rollback()
                logger.error(f"Error fetching daily_tractor farmer_names: {e}")

            # 2) Latest phone per farmer (with safe fallback if DISTINCT ON fails)
            if has_phone:
                try:
                    cur.execute("""
                        SELECT DISTINCT ON (iname) iname, phone::text
                        FROM daily_tractor
                        WHERE iname IS NOT NULL AND TRIM(iname) != ''
                          AND phone IS NOT NULL AND TRIM(phone::text) != ''
                        ORDER BY iname, s_date DESC, sl_no DESC
                    """)
                    for r in cur.fetchall():
                        farmer_phones[r[0]] = str(r[1]).strip().replace('.0', '')
                except Exception as e:
                    conn.rollback()
                    logger.warning(f"DISTINCT ON farmer_phones failed, falling back: {e}")
                    try:
                        cur.execute("""
                            SELECT iname, phone
                            FROM daily_tractor
                            WHERE iname IS NOT NULL AND phone IS NOT NULL
                            ORDER BY s_date DESC, sl_no DESC
                        """)
                        for r in cur.fetchall():
                            name_k = r[0]
                            p_val = str(r[1] or '').strip().replace('.0', '')
                            if name_k and p_val and name_k not in farmer_phones:
                                farmer_phones[name_k] = p_val
                    except Exception as e2:
                        conn.rollback()
                        logger.error(f"Fallback farmer_phones query failed: {e2}")

            # 3) Recent entries (resilient to missing optional columns)
            try:
                phone_expr = "phone" if has_phone else "''"
                tt_expr = "total_time" if has_total_time else "NULL"
                bal_expr = "balance_amount" if has_bal_amt else "0"
                reason_expr = "reason" if has_reason else "''"
                paid_expr = "COALESCE(paid, FALSE)" if has_paid else "FALSE"
                rem_expr = "COALESCE(remaining_balance, 0)" if has_rem_bal else "0"
                wa_expr = "COALESCE(whatsapp_full_sent, FALSE)" if has_wa_sent else "FALSE"

                cur.execute(f"""
                    SELECT sl_no, s_date, iname, {phone_expr}, start_time, stop_time,
                           {tt_expr}, rate, amount, advance_amount, {bal_expr},
                           {reason_expr}, {paid_expr}, {rem_expr}, {wa_expr}
                    FROM daily_tractor
                    ORDER BY s_date DESC, sl_no DESC
                    LIMIT 500
                """)
                for r in cur.fetchall():
                    tt = r[6]
                    if tt is not None and hasattr(tt, 'total_seconds'):
                        ts = tt.total_seconds()
                        duration = f"{int(ts // 3600)}h {int((ts % 3600) // 60)}m"
                    else:
                        duration = str(tt) if tt else '0h 0m'

                    iname_val = r[2] or ''
                    phone_val = str(r[3] or '').strip().replace('.0', '')
                    if iname_val and phone_val and iname_val not in farmer_phones:
                        farmer_phones[iname_val] = phone_val
                    if iname_val and iname_val not in farmer_names:
                        farmer_names.append(iname_val)

                    entries.append({
                        'sl_no': r[0],
                        's_date': r[1],
                        'date_str': _fmt_entry_date_short(r[1]),
                        'iname': iname_val,
                        'phone': phone_val,
                        'start_time': r[4],
                        'stop_time': r[5],
                        'start_str': _hhmm(r[4]),
                        'stop_str': _hhmm(r[5]),
                        'total_time': duration,
                        'rate': float(r[7] or 0),
                        'amount': float(r[8] or 0),
                        'advance_amount': float(r[9] or 0),
                        'balance_amount': float(r[10] or 0),
                        'reason': r[11] or '',
                        'paid': bool(r[12]),
                        'remaining_balance': float(r[13] or 0),
                        'whatsapp_full_sent': bool(r[14]),
                    })
            except Exception as e:
                conn.rollback()
                logger.error(f"Error fetching daily_tractor entries: {e}")
                traceback.print_exc()
                flash(f"Could not load previous tractor entries: {e}", "error")

            # 4) Active edit row (isolated)
            if edit_id:
                try:
                    paid_expr = "COALESCE(paid, FALSE)" if has_paid else "FALSE"
                    phone_expr = "phone" if has_phone else "''"
                    reason_expr = "reason" if has_reason else "''"
                    cur.execute(f"""SELECT sl_no, s_date, iname, {phone_expr}, start_time, stop_time,
                                           rate, advance_amount, {reason_expr}, {paid_expr}
                                    FROM daily_tractor WHERE sl_no = %s""", (edit_id,))
                    row = cur.fetchone()
                    if row:
                        edit_entry = {
                            'sl_no': row[0],
                            'date_val': _fmt_entry_date_iso(row[1]),
                            'date_str': _fmt_entry_date_short(row[1]),
                            'iname': row[2] or '',
                            'phone': str(row[3] or '').strip().replace('.0', ''),
                            'start_val': _hhmm(row[4]),
                            'stop_val': _hhmm(row[5]),
                            'rate': float(row[6] or 0),
                            'advance': float(row[7] or 0),
                            'reason': row[8] or '',
                            'paid': bool(row[9]),
                            'locked': _daily_entry_locked(cur, conn, row[0], bool(row[9])),
                        }
                        if edit_entry['reason'] and edit_entry['reason'] not in [v for v, _ in reason_options]:
                            reason_options.append((edit_entry['reason'], edit_entry['reason']))
                    else:
                        flash("Entry not found.", "error")
                except Exception as e:
                    conn.rollback()
                    logger.error(f"Error fetching edit entry #{edit_id}: {e}")
                    flash("Could not load the entry for editing.", "error")
        except Exception as e:
            logger.error(f"Error in tractor_daily_form DB block: {e}")
            traceback.print_exc()
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            conn.close()

    batayidars = get_batayidars()
    seen_names = set()
    all_farmer_names = []
    for n in farmer_names + batayidars:
        if n and n not in seen_names:
            seen_names.add(n)
            all_farmer_names.append(n)

    total_amount = sum(e['amount'] for e in entries)
    total_advance = sum(e['advance_amount'] for e in entries)
    total_balance = sum(e['balance_amount'] for e in entries)

    whatsapp_auto_enabled = bool(
        os.environ.get('WHATSAPP_PHONE_NUMBER_ID', '').strip()
        and os.environ.get('WHATSAPP_ACCESS_TOKEN', '').strip()
    )

    return render_template("tractor_daily_form.html",
                           names=all_farmer_names,
                           farmer_names=farmer_names,
                           farmer_phones=farmer_phones,
                           selected_farmer=selected_farmer,
                           whatsapp_auto_enabled=whatsapp_auto_enabled,
                           reason_options=reason_options,
                           entries=entries,
                           edit_entry=edit_entry,
                           today=datetime.now().strftime('%Y-%m-%d'),
                           now_str=_fmt_dt_en_ampm(datetime.now(), '%d %b %Y'),
                           total_amount=total_amount,
                           total_advance=total_advance,
                           total_balance=total_balance,
                           upi_id=UPI_ID,
                           upi_payee_name=UPI_PAYEE_NAME,
                           upi_note=UPI_NOTE)

@app.route("/api/transliterate_hi")
def api_transliterate_hi():
    q = (request.args.get('q') or '').strip()
    if not q:
        return jsonify({'ok': True, 'candidates': []})
    cands = _google_transliterate_hi_candidates(q, num=5)
    return jsonify({'ok': True, 'candidates': cands})

@app.route("/update/daily_tractor/<int:sl_no>", methods=["POST"])
def update_tractor_daily(sl_no):
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_daily_form', edit=sl_no))
    cur = conn.cursor()
    try:
        cur.execute("SELECT COALESCE(paid, FALSE) FROM daily_tractor WHERE sl_no = %s", (sl_no,))
        row = cur.fetchone()
        if not row:
            flash("Entry not found.", "error")
            return redirect(url_for('tractor_daily_form'))

        phone = request.form.get('phone', '').strip().translate(_DEVA_TO_ASCII_DIGITS)
        reason = request.form.get('reason', '').strip()

        if _daily_entry_locked(cur, conn, sl_no, bool(row[0])):
            # payments exist: only phone and reason may change
            cur.execute("UPDATE daily_tractor SET phone = %s, reason = %s WHERE sl_no = %s",
                        (phone, reason, sl_no))
            note = " (payments exist, so only phone and reason were changed)"
        else:
            iname_hi = _normalize_hindi_farmer_name(request.form.get('iname', ''))
            if not iname_hi:
                flash("कृपया किसान का नाम हिन्दी में लिखें।", "error")
                return redirect(url_for('tractor_daily_form', edit=sl_no))
            cur.execute("""UPDATE daily_tractor
                           SET s_date = %s, iname = %s, start_time = %s, stop_time = %s,
                               rate = %s, advance_amount = %s, reason = %s, phone = %s
                           WHERE sl_no = %s""",
                        (_normalize_entry_date(request.form.get('s_date')), iname_hi,
                         _normalize_entry_time(request.form.get('start_time')),
                         _normalize_entry_time(request.form.get('stop_time')),
                         float(request.form.get('rate') or 0),
                         float(request.form.get('advance_amount') or 0),
                         reason, phone, sl_no))
            note = ""
        conn.commit()
        flash(f'✅ Entry updated successfully!{note}', 'success')
        return redirect(url_for('tractor_daily_form'))
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('tractor_daily_form', edit=sl_no))
    finally:
        cur.close(); conn.close()

@app.route("/insert/daily_tractor", methods=["POST"])
def insert_tractor_daily():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_daily_form'))
    cur = conn.cursor()
    try:
        s_date = _normalize_entry_date(request.form.get('s_date'))
        iname = _normalize_hindi_farmer_name(request.form.get('iname', ''))
        if not iname:
            flash("कृपया किसान का नाम हिन्दी में लिखें।", "error")
            return redirect(url_for('tractor_daily_form'))
        start_time = _normalize_entry_time(request.form.get('start_time'))
        stop_time = _normalize_entry_time(request.form.get('stop_time'))
        rate = float(request.form.get('rate', 0))
        advance_amount = float(request.form.get('advance_amount', 0))
        reason = request.form.get('reason', '').strip()
        phone = request.form.get('phone', '').strip().translate(_DEVA_TO_ASCII_DIGITS)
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

def _fmt_tractor_duration_hi(tt, start_time=None, stop_time=None):
    total_secs = None
    if tt is not None and hasattr(tt, 'total_seconds'):
        total_secs = int(max(0, tt.total_seconds()))
    elif tt is not None and hasattr(tt, 'hour') and hasattr(tt, 'minute'):
        total_secs = tt.hour * 3600 + tt.minute * 60 + getattr(tt, 'second', 0)
    elif tt is not None and str(tt).strip():
        s = str(tt).strip()
        m = re.match(r'^(\d+):(\d+)', s)
        if m:
            total_secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60
        else:
            return s
    if total_secs is None and start_time is not None and stop_time is not None:
        if hasattr(start_time, 'hour') and hasattr(stop_time, 'hour'):
            s1 = start_time.hour * 3600 + start_time.minute * 60
            s2 = stop_time.hour * 3600 + stop_time.minute * 60
            if s2 < s1:
                s2 += 86400
            total_secs = s2 - s1
    if total_secs is None:
        return '-'
    hrs = total_secs // 3600
    mins = (total_secs % 3600) // 60
    if hrs > 0 and mins > 0:
        return f"{hrs} घंटे {mins} मिनट"
    if hrs > 0:
        return f"{hrs} घंटे"
    return f"{mins} मिनट"


def _build_tractor_receipt_html(rows, padded=False):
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
        dur_str = _fmt_tractor_duration_hi(r[6], r[4], r[5])

        cards_html += f"""
        <div class="card">
            <div class="row"><span class="lbl">नाम</span><span class="sep">:</span><span class="val">{_esc(r[2])}</span></div>
            <div class="row"><span class="lbl">तारीख</span><span class="sep">:</span><span class="val">{_d(r[1])}</span></div>
            <div class="row"><span class="lbl">चालू</span><span class="sep">:</span><span class="val">{_t(r[4])}</span></div>
            <div class="row"><span class="lbl">बंद</span><span class="sep">:</span><span class="val">{_t(r[5])}</span></div>
            <div class="row"><span class="lbl">टोटल समय</span><span class="sep">:</span><span class="val">{_esc(dur_str)}</span></div>
            <div class="row"><span class="lbl">रेट</span><span class="sep">:</span><span class="val">Rs. {_n(r[7])}</span></div>
            <div class="row"><span class="lbl">कुल</span><span class="sep">:</span><span class="val">Rs. {_n(r[8])}</span></div>
            <div class="row"><span class="lbl">एडवांस</span><span class="sep">:</span><span class="val">Rs. {_n(r[9])}</span></div>
            <div class="row"><span class="lbl">कारण</span><span class="sep">:</span><span class="val">{_esc(r[11])}</span></div>
            <div class="row grand"><span class="lbl">वाकी</span><span class="sep">:</span><span class="val">Rs. {shown_balance:,.2f}</span></div>
        </div>
        """

    print_date = _fmt_dt_en_ampm(datetime.now(), '%d/%m/%Y')
    body_pad = "10px 14px" if padded else "0"
    body_width = "380px" if padded else "76mm"

    return f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
    font-family: "Noto Sans Devanagari", "Nirmala UI", "Mangal", "Arial", sans-serif;
    font-size: 10pt;
    color: #000;
    background: #fff;
    width: {body_width};
    margin: 0;
    padding: {body_pad};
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
    line-height: 1.25;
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


def _build_tractor_receipt_pdf_reportlab(rows):
    buf = BytesIO()
    use_hi = (HINDI_FONT != 'Helvetica')
    base_font = HINDI_FONT
    bold_font = HINDI_BOLD_FONT
    est_h = max(85, 24 + len(rows) * 58) * mm
    doc = SimpleDocTemplate(
        buf, pagesize=(80*mm, est_h),
        topMargin=4*mm, bottomMargin=4*mm, leftMargin=3*mm, rightMargin=3*mm
    )
    styles = getSampleStyleSheet()
    hdr_title = ParagraphStyle('TrRecTitle', parent=styles['Normal'], fontName=bold_font, fontSize=12, alignment=1, leading=14)
    hdr_meta = ParagraphStyle('TrRecMeta', parent=styles['Normal'], fontName=base_font, fontSize=8, alignment=1, leading=10, textColor=colors.HexColor('#333333'))
    lbl_st = ParagraphStyle('TrRecLbl', parent=styles['Normal'], fontName=bold_font, fontSize=9, leading=11)
    val_st = ParagraphStyle('TrRecVal', parent=styles['Normal'], fontName=base_font, fontSize=9, leading=11)

    def _d(v): return v.strftime('%d-%m-%Y') if v else ''
    def _n(v):
        try: return f"{float(v or 0):,.2f}"
        except Exception: return "0.00"
    def _esc(v):
        s = str(v) if v is not None else ''
        return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    elems = [
        Paragraph("Tractor Report", hdr_title),
        Paragraph(_fmt_dt_en_ampm(datetime.now(), '%d/%m/%Y'), hdr_meta),
        Spacer(1, 2*mm),
    ]
    labels = {
        'name': 'नाम' if use_hi else 'Name',
        'date': 'तारीख' if use_hi else 'Date',
        'start': 'चालू' if use_hi else 'Start',
        'stop': 'बंद' if use_hi else 'Stop',
        'dur': 'टोटल समय' if use_hi else 'Total Time',
        'rate': 'रेट' if use_hi else 'Rate',
        'amt': 'कुल' if use_hi else 'Amount',
        'adv': 'एडवांस' if use_hi else 'Advance',
        'reason': 'कारण' if use_hi else 'Reason',
        'bal': 'वाकी' if use_hi else 'Balance',
    }
    for idx, r in enumerate(rows):
        remaining = float(r[13] or 0)
        original = float(r[10] or 0)
        shown_balance = 0.0 if r[12] else (remaining if remaining > 0 else original)
        dur_str = _fmt_tractor_duration_hi(r[6], r[4], r[5]) if use_hi else (fmt_duration(r[6]) or '-')
        card_rows = [
            [Paragraph(labels['name'], lbl_st), ":", Paragraph(_esc(r[2] or ''), val_st)],
            [Paragraph(labels['date'], lbl_st), ":", Paragraph(_esc(_d(r[1])), val_st)],
            [Paragraph(labels['start'], lbl_st), ":", Paragraph(_esc(fmt_time_12h(r[4])), val_st)],
            [Paragraph(labels['stop'], lbl_st), ":", Paragraph(_esc(fmt_time_12h(r[5])), val_st)],
            [Paragraph(labels['dur'], lbl_st), ":", Paragraph(_esc(dur_str), val_st)],
            [Paragraph(labels['rate'], lbl_st), ":", Paragraph(f"Rs. {_n(r[7])}", val_st)],
            [Paragraph(labels['amt'], lbl_st), ":", Paragraph(f"Rs. {_n(r[8])}", val_st)],
            [Paragraph(labels['adv'], lbl_st), ":", Paragraph(f"Rs. {_n(r[9])}", val_st)],
            [Paragraph(labels['reason'], lbl_st), ":", Paragraph(_esc(r[11] or ''), val_st)],
            [Paragraph(f"<b>{_esc(labels['bal'])}</b>", lbl_st), ":", Paragraph(f"<b>Rs. {shown_balance:,.2f}</b>", val_st)],
        ]
        card_tbl = Table(card_rows, colWidths=[doc.width*0.33, doc.width*0.05, doc.width*0.62])
        card_tbl.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 1),
            ('RIGHTPADDING', (0, 0), (-1, -1), 1),
            ('TOPPADDING', (0, 0), (-1, -1), 1.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
            ('LINEABOVE', (0, -1), (-1, -1), 0.7, colors.black),
            ('LINEBELOW', (0, -1), (-1, -1), 0.7, colors.grey),
        ]))
        if idx == 0:
            card_tbl.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 0.8, colors.black)]))
        elems.append(card_tbl)
        elems.append(Spacer(1, 2*mm))

    doc.build(elems)
    buf.seek(0)
    return buf.getvalue()


@app.route("/tractor_entries_pdf", methods=["POST"])
def tractor_entries_pdf():
    try:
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

        pdf_bytes = None
        if PLAYWRIGHT_AVAILABLE:
            html = _build_tractor_receipt_html(rows, padded=False)
            est_height_mm = 20 + (len(rows) * 48) + 10
            if est_height_mm < 60:
                est_height_mm = 60

            pdf_bytes = _render_html_to_pdf_via_playwright(
                html,
                width='80mm',
                height=f'{est_height_mm}mm',
                margin={'top': '3mm', 'bottom': '3mm', 'left': '2mm', 'right': '2mm'},
                viewport={'width': 302, 'height': 1200},
            )

        if not pdf_bytes:
            pdf_bytes = _build_tractor_receipt_pdf_reportlab(rows)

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

        dt_cols = _get_daily_tractor_columns(cur, conn)
        has_paid = (not dt_cols) or ('paid' in dt_cols)
        has_rem_bal = (not dt_cols) or ('remaining_balance' in dt_cols)
        paid_expr = "COALESCE(paid, FALSE)" if has_paid else "FALSE"
        rem_expr = "COALESCE(remaining_balance, 0)" if has_rem_bal else "0"

        cur.execute("SELECT DISTINCT iname FROM daily_tractor WHERE iname IS NOT NULL ORDER BY iname")
        farmer_names = [row[0] for row in cur.fetchall()]

        query = f"""SELECT sl_no, s_date, iname, phone, start_time, stop_time,
                           total_time, rate, amount, advance_amount, balance_amount,
                           reason, {paid_expr}, {rem_expr}
                    FROM daily_tractor WHERE 1=1"""
        params = []
        if selected_farmer:
            query += " AND iname = %s"
            params.append(selected_farmer)
        if not show_full and has_paid:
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
def _fetch_tractor_unpaid_rows_for_whatsapp(cur, farmer, selected_ids):
    base_sql = """
        SELECT sl_no, s_date, iname, phone, start_time, stop_time,
               total_time, rate, amount, advance_amount, balance_amount,
               reason, paid, COALESCE(remaining_balance, 0),
               COALESCE(NULLIF(remaining_balance, 0), balance_amount) AS outstanding,
               COALESCE(whatsapp_full_sent, FALSE) AS whatsapp_full_sent
        FROM daily_tractor
        WHERE LOWER(TRIM(iname)) = LOWER(TRIM(%s))
          AND COALESCE(paid, FALSE) = FALSE
    """
    if selected_ids:
        cur.execute(base_sql + " AND sl_no = ANY(%s) ORDER BY s_date ASC, sl_no ASC", (farmer, selected_ids))
        rows = cur.fetchall()
        if rows:
            return rows
    cur.execute(base_sql + " ORDER BY s_date ASC, sl_no ASC", (farmer,))
    return cur.fetchall()


def _render_tractor_receipt_png(rows):
    if not rows or not PLAYWRIGHT_AVAILABLE:
        return None
    html = _build_tractor_receipt_html(rows, padded=True)
    try:
        with sync_playwright() as p:
            browser = _launch_playwright_browser(p)
            if not browser:
                return None
            try:
                page = browser.new_page(device_scale_factor=2)
                page.set_viewport_size({'width': 380, 'height': 60})
                page.set_content(html, wait_until='domcontentloaded')
                try:
                    page.evaluate("() => document.fonts && document.fonts.ready")
                except Exception:
                    pass
                return page.screenshot(full_page=True, type='png')
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Tractor receipt PNG render failed: {e}")
        return None


def _send_whatsapp_cloud_api_with_image(phone, message, png_bytes=None, filename="tractor_report.png"):
    """Send WhatsApp image + Hindi statement automatically via Meta WhatsApp Cloud API when configured."""
    phone_number_id = os.environ.get('WHATSAPP_PHONE_NUMBER_ID', '').strip()
    access_token = os.environ.get('WHATSAPP_ACCESS_TOKEN', '').strip()
    if not phone_number_id or not access_token:
        return False, "not_configured"

    api_version = os.environ.get('WHATSAPP_API_VERSION', 'v21.0').strip() or 'v21.0'
    auth_headers = {'Authorization': f'Bearer {access_token}'}

    def _send_text(text_body):
        msg_url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
        payload = json.dumps({
            'messaging_product': 'whatsapp',
            'recipient_type': 'individual',
            'to': phone,
            'type': 'text',
            'text': {'preview_url': False, 'body': text_body},
        }).encode('utf-8')
        req = urllib.request.Request(
            msg_url,
            data=payload,
            headers={**auth_headers, 'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode('utf-8'))

    try:
        if png_bytes:
            boundary = f"----AgriLedgerBoundary{uuid.uuid4().hex}"
            body = bytearray()
            body.extend(f"--{boundary}\r\n".encode('utf-8'))
            body.extend(b'Content-Disposition: form-data; name="messaging_product"\r\n\r\nwhatsapp\r\n')
            body.extend(f"--{boundary}\r\n".encode('utf-8'))
            body.extend(b'Content-Disposition: form-data; name="type"\r\n\r\nimage/png\r\n')
            body.extend(f"--{boundary}\r\n".encode('utf-8'))
            body.extend(
                (
                    f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                    'Content-Type: image/png\r\n\r\n'
                ).encode('utf-8')
            )
            body.extend(png_bytes)
            body.extend(f"\r\n--{boundary}--\r\n".encode('utf-8'))

            media_url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/media"
            media_req = urllib.request.Request(
                media_url,
                data=bytes(body),
                headers={**auth_headers, 'Content-Type': f'multipart/form-data; boundary={boundary}'},
                method='POST',
            )
            with urllib.request.urlopen(media_req, timeout=25) as resp:
                media_res = json.loads(resp.read().decode('utf-8'))
            media_id = media_res.get('id')
            if media_id:
                caption = message if len(message) <= 1024 else message[:1020] + "..."
                msg_url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
                img_payload = json.dumps({
                    'messaging_product': 'whatsapp',
                    'recipient_type': 'individual',
                    'to': phone,
                    'type': 'image',
                    'image': {'id': media_id, 'caption': caption},
                }).encode('utf-8')
                img_req = urllib.request.Request(
                    msg_url,
                    data=img_payload,
                    headers={**auth_headers, 'Content-Type': 'application/json'},
                    method='POST',
                )
                with urllib.request.urlopen(img_req, timeout=20) as resp:
                    json.loads(resp.read().decode('utf-8'))
                if len(message) > 1024:
                    _send_text(message)
                return True, "sent_with_image"

        _send_text(message)
        return True, "sent_text"
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8', errors='replace')
        logger.error(f"WhatsApp Cloud API HTTP error: {e.code} {err_body}")
        return False, f"WhatsApp API error ({e.code}): {err_body}"
    except Exception as e:
        logger.error(f"WhatsApp Cloud API error: {e}")
        return False, str(e)


def _normalize_whatsapp_phone(raw_phone):
    text = str(raw_phone or '').strip()
    text = re.sub(r'\.0+$', '', text)
    digits = re.sub(r'\D', '', text)
    if digits.startswith('00'):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith('0'):
        digits = '91' + digits[1:]
    elif len(digits) == 10:
        digits = '91' + digits
    return digits


def _fit_whatsapp_url_message(full_message, summary_message, header_hindi, summary_lines, footer_hindi, send_full_report, max_encoded_len=3200):
    if len(urllib.parse.quote(full_message)) <= max_encoded_len:
        return full_message, False
    if len(urllib.parse.quote(summary_message)) <= max_encoded_len:
        return summary_message, True
    kept = []
    total_lines = len(summary_lines)
    for idx, line in enumerate(summary_lines):
        remaining = total_lines - (idx + 1)
        suffix = f"\n... (+{remaining} और प्रविष्टियाँ)" if remaining > 0 else ""
        candidate = header_hindi + "\n".join(kept + [line]) + suffix + footer_hindi
        if len(urllib.parse.quote(candidate)) > max_encoded_len:
            break
        kept.append(line)
    if not kept:
        compact = header_hindi + f"• {total_lines} प्रविष्टियाँ लंबित" + footer_hindi
        return compact, True
    remaining = total_lines - len(kept)
    suffix = f"\n... (+{remaining} और प्रविष्टियाँ)" if remaining > 0 else ""
    return header_hindi + "\n".join(kept) + suffix + footer_hindi, True


def _render_whatsapp_launch_page(farmer, phone, full_message, url_message, back_url, send_full_report, was_truncated):
    encoded_msg = urllib.parse.quote(url_message)
    native_url = f"whatsapp://send?phone={phone}&text={encoded_msg}"
    api_url = f"https://api.whatsapp.com/send?phone={phone}&text={encoded_msg}"
    wa_me_url = f"https://wa.me/{phone}?text={encoded_msg}"

    esc_farmer = html_escape(farmer)
    esc_phone = html_escape(f"+{phone}" if not phone.startswith('+') else phone)
    esc_msg = html_escape(full_message)
    esc_native = html_escape(native_url)
    esc_api = html_escape(api_url)
    esc_wa_me = html_escape(wa_me_url)
    esc_back = html_escape(back_url)

    payload_json = json.dumps({
        'nativeUrl': native_url,
        'apiUrl': api_url,
        'waMeUrl': wa_me_url,
        'fullMessage': full_message,
        'shareTitle': f"Tractor Report - {farmer}",
        'backUrl': back_url,
    }).replace('</', '<\\/')

    mode_note = "1st-time Full Tractor Report" if send_full_report else "Pending Balance Reminder"
    trunc_note = (
        '<div class="wa-note">Message is long for a single URL link &mdash; WhatsApp will open with summary, or tap <b>Copy Message</b> / <b>Share</b> to send the complete details.</div>'
        if was_truncated else ''
    )

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
    <title>Send WhatsApp &mdash; {esc_farmer}</title>
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: 'Noto Sans Devanagari', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #EBE3CC;
            color: #26301E;
            min-height: 100vh;
            padding: 16px 14px 36px;
            display: flex;
            align-items: flex-start;
            justify-content: center;
        }}
        .wa-card {{
            width: 100%;
            max-width: 520px;
            background: #FBF8EE;
            border: 1px solid #C7BC94;
            border-radius: 14px;
            box-shadow: 0 12px 28px rgba(38,48,30,0.16);
            overflow: hidden;
            margin-top: 8px;
        }}
        .wa-head {{
            background: #3F6B33;
            color: #fff;
            padding: 16px 18px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
        }}
        .wa-head h1 {{ font-size: 17px; font-weight: 700; line-height: 1.25; }}
        .wa-head .sub {{ font-size: 12px; opacity: 0.9; margin-top: 2px; }}
        .wa-body {{ padding: 16px 18px 20px; display: flex; flex-direction: column; gap: 12px; }}
        .wa-meta {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px 14px;
            font-size: 13px;
            background: #EFE8D2;
            border: 1px solid #C7BC94;
            border-radius: 8px;
            padding: 10px 12px;
        }}
        .wa-status {{
            font-size: 13px;
            color: #294A20;
            background: #dcfce7;
            border: 1px solid #86efac;
            border-radius: 8px;
            padding: 9px 12px;
        }}
        .wa-note {{
            font-size: 12.5px;
            color: #7a5b00;
            background: #fffbeb;
            border: 1px solid #fde68a;
            border-radius: 8px;
            padding: 9px 12px;
        }}
        .wa-btn {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            width: 100%;
            padding: 13px 16px;
            border-radius: 10px;
            font-size: 15px;
            font-weight: 700;
            text-decoration: none;
            border: none;
            cursor: pointer;
            font-family: inherit;
        }}
        .wa-btn-primary {{ background: #25D366; color: #fff; box-shadow: 0 4px 12px rgba(37,211,102,0.28); }}
        .wa-btn-primary:active {{ background: #1DA851; }}
        .wa-btn-secondary {{ background: #fff; color: #166534; border: 1.5px solid #25D366; }}
        .wa-btn-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
        .wa-btn-light {{ background: #EFE8D2; color: #26301E; border: 1px solid #C7BC94; font-size: 13.5px; padding: 11px 12px; }}
        .wa-btn-back {{ background: #eef2f7; color: #26301E; border: 1px solid #cbd5e1; font-size: 14px; padding: 11px 14px; }}
        .wa-preview-lbl {{ font-size: 12px; font-weight: 700; color: #5B6350; text-transform: uppercase; letter-spacing: 0.4px; margin-top: 2px; }}
        .wa-preview {{
            white-space: pre-wrap;
            word-break: break-word;
            font-size: 13px;
            line-height: 1.45;
            background: #fff;
            border: 1px solid #D7CEAE;
            border-radius: 8px;
            padding: 11px 12px;
            max-height: 240px;
            overflow-y: auto;
        }}
        .is-hidden {{ display: none !important; }}
    </style>
</head>
<body>
    <div class="wa-card">
        <div class="wa-head">
            <div>
                <h1>Send Daily Tractor Report</h1>
                <div class="sub">{mode_note}</div>
            </div>
        </div>
        <div class="wa-body">
            <div class="wa-meta">
                <span><b>Farmer:</b> {esc_farmer}</span>
                <span><b>Mobile:</b> {esc_phone}</span>
            </div>
            <div class="wa-status" id="waStatus">Opening WhatsApp... If it does not open automatically, tap <b>Open WhatsApp App</b> below.</div>
            {trunc_note}
            <a href="{esc_native}" id="btnOpenNative" class="wa-btn wa-btn-primary">Open WhatsApp App</a>
            <a href="{esc_api}" id="btnOpenWeb" class="wa-btn wa-btn-secondary" target="_blank" rel="noopener noreferrer">Open WhatsApp Web Link</a>
            <div class="wa-btn-row">
                <button type="button" id="btnCopyMsg" class="wa-btn wa-btn-light">Copy Message</button>
                <button type="button" id="btnNativeShare" class="wa-btn wa-btn-light is-hidden">Share via Apps</button>
            </div>
            <div class="wa-preview-lbl">Message Preview</div>
            <div class="wa-preview">{esc_msg}</div>
            <a href="{esc_back}" class="wa-btn wa-btn-back">&larr; Back to Tractor Records</a>
        </div>
    </div>
    <script>
        (function () {{
            var cfg = {payload_json};
            var statusEl = document.getElementById('waStatus');
            var btnCopy = document.getElementById('btnCopyMsg');
            var btnShare = document.getElementById('btnNativeShare');
            var ua = navigator.userAgent || '';
            var isMobile = /Android|iPhone|iPad|iPod|Mobile|; wv\\)/i.test(ua) || (window.innerWidth <= 768);
            var inIframe = false;
            try {{ inIframe = (window.self !== window.top); }} catch (e) {{ inIframe = true; }}

            if (navigator.share && btnShare) {{
                btnShare.classList.remove('is-hidden');
                btnShare.addEventListener('click', function () {{
                    navigator.share({{ title: cfg.shareTitle, text: cfg.fullMessage }}).catch(function () {{}});
                }});
            }}

            if (btnCopy) {{
                btnCopy.addEventListener('click', function () {{
                    var done = function () {{
                        btnCopy.textContent = 'Copied!';
                        setTimeout(function () {{ btnCopy.textContent = 'Copy Message'; }}, 2000);
                    }};
                    if (navigator.clipboard && navigator.clipboard.writeText) {{
                        navigator.clipboard.writeText(cfg.fullMessage).then(done).catch(function () {{
                            fallbackCopy(cfg.fullMessage, done);
                        }});
                    }} else {{
                        fallbackCopy(cfg.fullMessage, done);
                    }}
                }});
            }}

            function fallbackCopy(txt, cb) {{
                var ta = document.createElement('textarea');
                ta.value = txt;
                ta.style.position = 'fixed';
                ta.style.left = '-9999px';
                document.body.appendChild(ta);
                ta.select();
                try {{ document.execCommand('copy'); cb(); }} catch (err) {{}}
                document.body.removeChild(ta);
            }}

            if (isMobile) {{
                setTimeout(function () {{
                    try {{
                        window.location.href = cfg.nativeUrl;
                    }} catch (e) {{}}
                }}, 120);
                setTimeout(function () {{
                    if (document.visibilityState === 'visible' && statusEl) {{
                        statusEl.innerHTML = 'Tap <b>Open WhatsApp App</b> (or <b>Open WhatsApp Web Link</b>) below to send on WhatsApp.';
                    }}
                }}, 1500);
            }} else if (!inIframe) {{
                setTimeout(function () {{
                    try {{
                        window.location.replace(cfg.apiUrl || cfg.waMeUrl);
                    }} catch (e) {{}}
                }}, 120);
            }}
        }})();
    </script>
</body>
</html>"""
    resp = Response(page_html, status=200, mimetype='text/html')
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp


@app.route("/send_whatsapp_tractor")
def send_whatsapp_tractor():
    farmer = request.args.get('farmer_name', '').strip()
    selected_raw = request.args.get('selected', '').strip()
    next_endpoint = request.args.get('next', 'daily_tractor_report').strip()
    wants_json = request.args.get('format', '').strip().lower() == 'json'
    if next_endpoint not in ('daily_tractor_report', 'tractor_daily_form'):
        next_endpoint = 'daily_tractor_report'

    def _redirect_back(with_farmer=True):
        if with_farmer and farmer:
            return redirect(url_for(next_endpoint, farmer_name=farmer))
        return redirect(url_for(next_endpoint))

    if not farmer:
        if wants_json:
            return jsonify({'ok': False, 'error': 'Please select a farmer first.'}), 400
        flash("Please select a farmer first.", "error")
        return _redirect_back(with_farmer=False)

    selected_ids = []
    if selected_raw:
        for part in selected_raw.split(','):
            part = part.strip()
            if part.isdigit():
                selected_ids.append(int(part))

    conn = get_db_connection()
    if not conn:
        if wants_json:
            return jsonify({'ok': False, 'error': 'Database connection failed'}), 500
        flash("Database connection failed", "error")
        return _redirect_back(with_farmer=False)

    ensure_daily_tractor_whatsapp_column(conn)
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT phone::text FROM daily_tractor 
            WHERE LOWER(TRIM(iname)) = LOWER(TRIM(%s))
              AND phone IS NOT NULL AND TRIM(phone::text) != '' 
            ORDER BY s_date DESC, sl_no DESC LIMIT 1
        """, (farmer,))
        phone_row = cur.fetchone()
        
        if not phone_row or not phone_row[0]:
            msg = f"WhatsApp number not found for {farmer}. Please ensure a phone number is entered in their tractor records."
            if wants_json:
                return jsonify({'ok': False, 'error': msg}), 404
            flash(msg, "error")
            return _redirect_back()
        
        phone = _normalize_whatsapp_phone(phone_row[0])
        if len(phone) < 10:
            msg = f"Invalid WhatsApp number for {farmer}. Please update a valid 10-digit mobile number."
            if wants_json:
                return jsonify({'ok': False, 'error': msg}), 400
            flash(msg, "error")
            return _redirect_back()

        unpaid_rows = _fetch_tractor_unpaid_rows_for_whatsapp(cur, farmer, selected_ids)
        if not unpaid_rows:
            msg = f"No unpaid records found for {farmer}."
            if wants_json:
                return jsonify({'ok': False, 'error': msg}), 404
            flash(msg, "warning")
            return _redirect_back()

        total_due = sum(float(r[14] or 0) for r in unpaid_rows)
        unsent_full_rows = [r for r in unpaid_rows if not bool(r[15])]
        send_full_report = (next_endpoint == 'tractor_daily_form' and len(unsent_full_rows) > 0)

        summary_lines = []
        for r in unpaid_rows:
            date_str = r[1].strftime('%d-%m-%Y') if r[1] else ''
            reason_str = (r[11] or '-').strip()
            out_val = float(r[14] or 0)
            summary_lines.append(f"• {date_str} | {reason_str} | बकाया: ₹{out_val:.2f}")

        blocks = []
        if send_full_report:
            for r in unsent_full_rows:
                entry_name = (r[2] or farmer).strip()
                date_str = r[1].strftime('%d-%m-%Y') if r[1] else ''
                start_str = fmt_time_12h(r[4]) or '-'
                stop_str = fmt_time_12h(r[5]) or '-'
                dur_str = _fmt_tractor_duration_hi(r[6], r[4], r[5])
                rate_val = float(r[7] or 0)
                amt_val = float(r[8] or 0)
                adv_val = float(r[9] or 0)
                reason_str = (r[11] or '-').strip()
                out_val = float(r[14] or 0)
                blocks.append(
                    f"*नाम :* {entry_name}\n"
                    f"*तारीख :* {date_str}\n"
                    f"*चालू :* {start_str}\n"
                    f"*बंद :* {stop_str}\n"
                    f"*टोटल समय :* {dur_str}\n"
                    f"*रेट :* Rs. {rate_val:,.2f}\n"
                    f"*कुल :* Rs. {amt_val:,.2f}\n"
                    f"*एडवांस :* Rs. {adv_val:,.2f}\n"
                    f"*कारण :* {reason_str}\n"
                    f"*बाकी :* Rs. {out_val:,.2f}"
                )

        footer_hindi = (
            f"\n\n*कुल बकाया राशि:* ₹{total_due:,.2f}\n\n"
            "कृपया शीघ्र ही बकाया राशि जमा करें।\n\n"
            f"*UPI से भुगतान करें:* {UPI_ID}\n"
            f"नाम: {UPI_PAYEE_NAME}"
        )
        header_hindi = (
            "*दैनिक ट्रैक्टर विवरण*\n\n"
            f"नमस्ते {farmer},\n"
            "आपकी बकाया राशि का विवरण नीचे दिया गया है:\n\n"
        )
        summary_message = header_hindi + "\n".join(summary_lines) + footer_hindi
        full_message = header_hindi + "\n----------------------\n".join(blocks) + footer_hindi if send_full_report else summary_message

        # Mark first-time full report entries as sent so subsequent reminders only send summary
        if send_full_report and not is_demo_user():
            sent_sl_nos = [r[0] for r in unsent_full_rows]
            cur.execute(
                "UPDATE daily_tractor SET whatsapp_full_sent = TRUE WHERE sl_no = ANY(%s)",
                (sent_sl_nos,)
            )
            conn.commit()

        # Try automatic background send via WhatsApp Cloud API if configured
        safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', farmer).strip('_') or 'farmer'
        png_bytes = None
        if os.environ.get('WHATSAPP_PHONE_NUMBER_ID', '').strip() and os.environ.get('WHATSAPP_ACCESS_TOKEN', '').strip():
            if send_full_report:
                try:
                    png_bytes = _render_tractor_receipt_png(unsent_full_rows)
                except Exception as img_err:
                    logger.warning(f"Receipt PNG render skipped during auto-send: {img_err}")
            sent_ok, send_status = _send_whatsapp_cloud_api_with_image(
                phone, summary_message, png_bytes=png_bytes, filename=f"tractor_report_{safe_name}.png"
            )
            if sent_ok:
                if wants_json:
                    return jsonify({'ok': True, 'auto_sent': True, 'message': f"WhatsApp sent to {farmer}"})
                flash(f"✅ WhatsApp message automatically sent to {farmer} ({phone})!", "success")
                return _redirect_back()
            if send_status != "not_configured":
                flash(f"Auto WhatsApp send failed ({send_status}). Opening WhatsApp link instead.", "warning")

        url_message, was_truncated = _fit_whatsapp_url_message(
            full_message, summary_message, header_hindi, summary_lines, footer_hindi, send_full_report
        )
        encoded_message = urllib.parse.quote(url_message)
        native_url = f"whatsapp://send?phone={phone}&text={encoded_message}"
        api_url = f"https://api.whatsapp.com/send?phone={phone}&text={encoded_message}"
        wa_me_url = f"https://wa.me/{phone}?text={encoded_message}"
        back_url = url_for(next_endpoint, farmer_name=farmer)

        if wants_json:
            return jsonify({
                'ok': True,
                'auto_sent': False,
                'phone': phone,
                'native_url': native_url,
                'api_url': api_url,
                'wa_me_url': wa_me_url,
                'message': full_message,
                'was_truncated': was_truncated,
            })

        return _render_whatsapp_launch_page(
            farmer=farmer,
            phone=phone,
            full_message=full_message,
            url_message=url_message,
            back_url=back_url,
            send_full_report=send_full_report,
            was_truncated=was_truncated,
        )

    except Exception as e:
        if wants_json:
            return jsonify({'ok': False, 'error': str(e)}), 500
        flash(f"Error: {str(e)}", "error")
        return _redirect_back()
    finally:
        cur.close()
        conn.close()


@app.route("/tractor_whatsapp_receipt_image")
def tractor_whatsapp_receipt_image():
    farmer = request.args.get('farmer_name', '').strip()
    selected_raw = request.args.get('selected', '').strip()
    if not farmer or not PLAYWRIGHT_AVAILABLE:
        return ("", 204)

    selected_ids = []
    if selected_raw:
        for part in selected_raw.split(','):
            part = part.strip()
            if part.isdigit():
                selected_ids.append(int(part))

    conn = get_db_connection()
    if not conn:
        return ("Database connection failed", 500)
    cur = conn.cursor()
    try:
        rows = _fetch_tractor_unpaid_rows_for_whatsapp(cur, farmer, selected_ids)
    finally:
        cur.close()
        conn.close()

    if not rows:
        return ("", 204)

    png_bytes = _render_tractor_receipt_png(rows)
    if not png_bytes:
        return ("", 204)

    safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', farmer).strip('_') or 'farmer'
    return send_file(
        BytesIO(png_bytes),
        as_attachment=True,
        download_name=f"tractor_report_{safe_name}.png",
        mimetype='image/png'
    )

# ================================================
# RECORD PAYMENT
# ================================================
@app.route("/record_payment", methods=["POST"])
def record_payment():
    farmer = (request.form.get("farmer") or "").strip()
    method = (request.form.get("method") or "CASH").upper()
    if method not in ("CASH", "UPI", "BANK", "CHEQUE", "PHONEPE", "GPAY", "ONLINE"):
        method = "CASH"
    notes  = (request.form.get("notes") or "").strip()
    redirect_to_full = request.form.get("show_full", "false") == "true"
    next_ep = (request.form.get("next") or "daily_tractor_report").strip()
    if next_ep not in ("daily_tractor_report", "tractor_daily_form"):
        next_ep = "daily_tractor_report"

    try:
        amount = float(request.form.get("amount") or 0)
    except (ValueError, TypeError):
        amount = 0

    if next_ep == "tractor_daily_form":
        back = redirect(url_for("tractor_daily_form", farmer_name=farmer) if farmer else url_for("tractor_daily_form"))
    else:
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
# CROP REPORT & PDF  (UPDATED: production entries grid + auto-save due)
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


def calc_total_due(data):
    """किसान से कुल लेना बाकी - one formula used by the report page, the PDF
    and the auto-save:
        due = (tractor + weedicide) + (fertilizer + thresher + medicine) / 3
    """
    return (data['t_total'] + data['w_total']
            + (data['f_total'] + data['th_total'] + data['m_total']) / 3.0)


def save_crop_due(farmer, crop, amount, from_date='', to_date=''):
    """Save the due into farmer_dues (date = today).
    Returns: 'inserted' | 'updated' | 'paid' | 'zero' | 'too_big'.
    - same date + farmer + crop already saved and still pending -> amount is updated
    - same entry already marked PAID -> left untouched
    """
    farmer = normalize_name(farmer)
    crop = normalize_name(crop)
    f_dt = (from_date or '').strip() or None
    t_dt = (to_date or '').strip() or None
    try:
        amt = Decimal(str(round(amount, 2))).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return 'zero'
    if amt <= 0:
        return 'zero'
    if amt > MAX_DUE_AMOUNT:
        return 'too_big'

    conn = get_db_connection()
    if not conn:
        raise RuntimeError("Database connection failed")
    try:
        ensure_farmer_dues_table(conn)
        cur = conn.cursor()
        today = date_cls.today()
        cur.execute("""SELECT id, COALESCE(is_paid, FALSE), COALESCE(paid_amount, 0) FROM farmer_dues
                       WHERE report_date = %s
                         AND LOWER(farmer_name) = LOWER(%s)
                         AND LOWER(crop_name) = LOWER(%s)
                       ORDER BY id DESC LIMIT 1""", (today, farmer, crop))
        row = cur.fetchone()
        if row:
            if row[1] or float(row[2] or 0) > 0:
                status = 'paid'
            else:
                cur.execute("""UPDATE farmer_dues
                               SET total_due_amount = %s, from_date = %s, to_date = %s
                               WHERE id = %s""",
                            (amt, f_dt, t_dt, row[0]))
                status = 'updated'
        else:
            cur.execute("""INSERT INTO farmer_dues
                               (report_date, farmer_name, crop_name, total_due_amount, from_date, to_date, is_paid)
                           VALUES (%s, %s, %s, %s, %s, %s, FALSE)""",
                        (today, farmer, crop, amt, f_dt, t_dt))
            status = 'inserted'
        conn.commit()
        cur.close()
        return status
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.route("/crop_report", methods=["GET", "POST"])
def crop_report():
    is_post_submit = request.method == 'POST'
    raw_src = request.form if is_post_submit else request.args
    from_date = raw_src.get("from_date", "").strip()
    to_date = raw_src.get("to_date", "").strip()
    selected_fy = raw_src.get("fy", "").strip()
    allow_auto = not (is_post_submit and ('from_date' in request.form or 'to_date' in request.form or 'fy' in request.form))
    if not is_post_submit and ('fy' in request.args or 'from_date' in request.args or 'to_date' in request.args):
        allow_auto = False
    from_date, to_date, selected_fy = resolve_fy_state('agri', from_date, to_date, selected_fy, allow_auto=allow_auto)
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
        total_due = 0.0
        if both_selected:
            try:
                fetched = fetch_crop_report_data(selected_farmer, selected_crop, from_date, to_date)
                if fetched:
                    data.update(fetched)
                    total_due = calc_total_due(data)

                    # ---- auto-save into farmer_dues (skipped in Demo view-only mode) ----
                    if is_demo_user():
                        flash("Demo View-Only Mode: report loaded without modifying Farmer Dues.", "info")
                    else:
                        try:
                            st = save_crop_due(selected_farmer, selected_crop, total_due, from_date, to_date)
                            logger.info(f"Report auto-save due: farmer={selected_farmer!r} crop={selected_crop!r} due={total_due:.2f} -> {st}")
                            if st == 'zero':
                                flash(f"Due is Rs. 0.00 for {selected_farmer} / {selected_crop}, so nothing was saved to Farmer Dues.", "error")
                            if st == 'inserted':
                                flash(f"✅ Due Rs. {total_due:,.2f} saved to Farmer Dues.", "success")
                            elif st == 'updated':
                                flash(f"✅ Today's due updated to Rs. {total_due:,.2f} in Farmer Dues.", "success")
                            elif st == 'paid':
                                flash("This due is already marked PAID today, so it was not changed.", "success")
                            elif st == 'too_big':
                                flash("Due amount is too large to save in Farmer Dues.", "error")
                        except Exception as e:
                            logger.error(f"Auto-save due error: {e}")
                            traceback.print_exc()
                            flash(f"Report loaded, but saving the due failed: {str(e)}", "error")
            except Exception as e:
                logger.error(f"Data fetch error: {e}")
                traceback.print_exc()
                flash(f"Error loading data: {str(e)}", "error")

        production_values = data.pop('production_values')
        production_entries = [(i, v) for i, v in enumerate(production_values, 1)]
        # same rule as the PDF: total production - seed return
        net_production = data['cp_total'] - data['s_total_return']
        return render_template("crop_report.html",
            farmers=farmers, crops=crops,
            selected_farmer=selected_farmer, selected_crop=selected_crop,
            from_date=from_date, to_date=to_date, selected_fy=selected_fy,
            s_amount=data['s_total'],
            net_production=net_production,
            total_due=total_due,
            production_entries=production_entries,
            production_total_qty=sum(production_values),
            both_selected=both_selected, len=len, **data)
    except Exception as e:
        logger.error(f"Report error: {e}")
        flash(f"Error: {str(e)}", "error")
        return render_template("crop_report.html", farmers=[], crops=[],
                               both_selected=False, from_date=from_date, to_date=to_date,
                               selected_fy=selected_fy, total_due=0,
                               production_entries=[], production_total_qty=0)

def _build_crop_report_pdf_reportlab(
    farmer, crop, from_date, to_date, data,
    total_production, total_expenses, farmer_share_kg, company_share_kg,
    expense1, expense2, total_due, kisan_total_mila, print_date
):
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        topMargin=8*mm,
        bottomMargin=8*mm,
        leftMargin=8*mm,
        rightMargin=8*mm,
    )
    styles = getSampleStyleSheet()
    use_hi = (HINDI_FONT != 'Helvetica')
    base_font = HINDI_FONT
    bold_font = HINDI_BOLD_FONT

    def _d(v):
        return v.strftime('%d/%m/%y') if v else ''

    def _t(v):
        return fmt_time_12h(v)

    def _dur(start, stop):
        try:
            if not start or not stop:
                return "0h 0m"
            s = datetime.combine(datetime.today(), start)
            e = datetime.combine(datetime.today(), stop)
            if e < s:
                e = e + timedelta(days=1)
            diff = e - s
            total_minutes = int(diff.total_seconds() // 60)
            return f"{total_minutes // 60}.{total_minutes % 60:02d}h"
        except Exception:
            return "0h 0m"

    def _n(v):
        try:
            return f"{float(v or 0):,.2f}"
        except Exception:
            return "0.00"

    def _esc(v):
        s = str(v) if v is not None else ''
        return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    title_style = ParagraphStyle(
        'CropPdfTitle', parent=styles['Normal'], fontName=bold_font,
        fontSize=15, leading=18, textColor=colors.HexColor('#1f2d24')
    )
    sub_style = ParagraphStyle(
        'CropPdfSub', parent=styles['Normal'], fontName=base_font,
        fontSize=8.5, leading=11, textColor=colors.HexColor('#555555')
    )
    meta_l_style = ParagraphStyle(
        'CropPdfMetaL', parent=styles['Normal'], fontName=base_font,
        fontSize=10.5, leading=13, textColor=colors.HexColor('#1f2d24')
    )
    meta_r_style = ParagraphStyle(
        'CropPdfMetaR', parent=styles['Normal'], fontName=base_font,
        fontSize=10.5, leading=13, alignment=2, textColor=colors.HexColor('#1f2d24')
    )
    sec_style = ParagraphStyle(
        'CropPdfSec', parent=styles['Normal'], fontName=bold_font,
        fontSize=9, leading=11, textColor=colors.HexColor('#4a7c4e'),
        spaceBefore=4, spaceAfter=2
    )
    cell_l = ParagraphStyle(
        'CropPdfCellL', parent=styles['Normal'], fontName=base_font,
        fontSize=7.5, leading=9.2, textColor=colors.HexColor('#1f2d24')
    )
    cell_b = ParagraphStyle(
        'CropPdfCellB', parent=styles['Normal'], fontName=bold_font,
        fontSize=7.5, leading=9.2, textColor=colors.HexColor('#1f2d24')
    )
    note_style = ParagraphStyle(
        'CropPdfNote', parent=styles['Normal'], fontName=base_font,
        fontSize=8, leading=10, textColor=colors.HexColor('#1f2d24'), spaceBefore=3
    )

    accent = colors.HexColor('#4a7c4e')
    hdr_bg = colors.HexColor('#e6ebe0')
    tot_bg = colors.HexColor('#f0f4ee')
    hl_bg = colors.HexColor('#fff0b8')
    hl_bd = colors.HexColor('#B9860F')
    bd_med = colors.HexColor('#b8c8b0')
    bd_light = colors.HexColor('#d9e2d3')

    elements = []
    header_tbl = Table(
        [[
            Paragraph("Crop Production Report", title_style),
            Paragraph("View crop production details, expenses, and financial calculations", sub_style),
        ]],
        colWidths=[doc.width * 0.42, doc.width * 0.58]
    )
    header_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('LINEBELOW', (0, 0), (-1, -1), 1.6, accent),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(header_tbl)
    elements.append(Spacer(1, 2.5*mm))

    period_txt = ""
    if from_date and to_date:
        period_txt = f" &nbsp;|&nbsp; <b>Period:</b> {_esc(from_date)} to {_esc(to_date)}"
    elif from_date:
        period_txt = f" &nbsp;|&nbsp; <b>From:</b> {_esc(from_date)}"
    elif to_date:
        period_txt = f" &nbsp;|&nbsp; <b>Up to:</b> {_esc(to_date)}"

    meta_tbl = Table(
        [[
            Paragraph(f"<b>Farmer:</b> {_esc(farmer)} &nbsp;|&nbsp; <b>Crop:</b> {_esc(crop)}{period_txt}", meta_l_style),
            Paragraph(f"<b>Date:</b> {_esc(print_date)}", meta_r_style),
        ]],
        colWidths=[doc.width * 0.68, doc.width * 0.32]
    )
    meta_tbl.setStyle(TableStyle([
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(meta_tbl)

    def _make_grid_style(num_cols, has_total=True):
        st = [
            ('FONTNAME', (0, 0), (-1, 0), bold_font),
            ('FONTNAME', (0, 1), (-1, -1), base_font),
            ('FONTSIZE', (0, 0), (-1, -1), 7.5),
            ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
            ('GRID', (0, 0), (-1, -1), 0.4, bd_light),
            ('BOX', (0, 0), (-1, 0), 0.5, bd_med),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ]
        for c in num_cols:
            st.append(('ALIGN', (c, 0), (c, -1), 'RIGHT'))
        if has_total:
            st.extend([
                ('BACKGROUND', (0, -1), (-1, -1), tot_bg),
                ('FONTNAME', (0, -1), (-1, -1), bold_font),
                ('LINEABOVE', (0, -1), (-1, -1), 1.0, accent),
                ('SPAN', (0, -1), (-2, -1)),
            ])
        return TableStyle(st)

    left_col_w = 138*mm
    right_col_w = 139*mm

    def _build_left_flowables(avail_w):
        items = []
        # TRACTOR
        items.append(Paragraph("TRACTOR", sec_style))
        tr_rows = data['tractor_transactions']
        tr_tbl_data = [["Date", "Start", "Stop", "Time", "Rate", "Amount", "Purpose"]]
        for r in tr_rows:
            tr_tbl_data.append([
                _d(r[0]), _t(r[1]), _t(r[2]), _dur(r[1], r[2]),
                f"Rs.{_n(r[3])}", f"Rs.{_n(r[4])}",
                Paragraph(_esc(r[5] or ''), cell_l)
            ])
        if not tr_rows:
            tr_tbl_data.append(["No records", "", "", "", "", "", ""])
        tr_tbl_data.append(["Total", "", "", "", "", "", f"Rs.{_n(data['t_total'])}"])
        tr_widths = [avail_w * 0.125, avail_w * 0.115, avail_w * 0.115, avail_w * 0.105, avail_w * 0.145, avail_w * 0.155, avail_w * 0.24]
        tr_tbl = Table(tr_tbl_data, colWidths=tr_widths, repeatRows=1)
        tr_st = _make_grid_style([4, 5], has_total=True)
        tr_st.add('ALIGN', (6, -1), (6, -1), 'RIGHT')
        if not tr_rows:
            tr_st.add('SPAN', (0, 1), (-1, 1))
            tr_st.add('ALIGN', (0, 1), (-1, 1), 'CENTER')
        tr_tbl.setStyle(tr_st)
        items.append(tr_tbl)

        # THRESHER
        items.append(Paragraph("THRESHER", sec_style))
        th_rows = data['threshar_transactions']
        th_tbl_data = [["Date", "Start", "Stop", "Time", "Rate", "Amount", "Purpose"]]
        for r in th_rows:
            th_tbl_data.append([
                _d(r[0]), _t(r[1]), _t(r[2]), _dur(r[1], r[2]),
                f"Rs.{_n(r[3])}", f"Rs.{_n(r[4])}",
                Paragraph(_esc(r[5] or ''), cell_l)
            ])
        if not th_rows:
            th_tbl_data.append(["No records", "", "", "", "", "", ""])
        th_tbl_data.append(["Total", "", "", "", "", "", f"Rs.{_n(data['th_total'])}"])
        th_tbl = Table(th_tbl_data, colWidths=tr_widths, repeatRows=1)
        th_st = _make_grid_style([4, 5], has_total=True)
        th_st.add('ALIGN', (6, -1), (6, -1), 'RIGHT')
        if not th_rows:
            th_st.add('SPAN', (0, 1), (-1, 1))
            th_st.add('ALIGN', (0, 1), (-1, 1), 'CENTER')
        th_tbl.setStyle(th_st)
        items.append(th_tbl)

        # MEDICINE TRANSACTIONS
        items.append(Paragraph("MEDICINE TRANSACTIONS", sec_style))
        med_rows = data['medicine_transactions']
        m_tbl_data = [["Date", "Medicine", "Qty", "Price", "Amount"]]
        for r in med_rows:
            m_tbl_data.append([
                _d(r[0]), Paragraph(_esc(r[1] or ''), cell_l),
                _n(r[2]), f"Rs. {_n(r[3])}", f"Rs. {_n(r[4])}"
            ])
        if not med_rows:
            m_tbl_data.append(["No records", "", "", "", ""])
        m_tbl_data.append(["Total", "", "", "", f"Rs. {_n(data['m_total'])}"])
        item_widths = [avail_w * 0.14, avail_w * 0.36, avail_w * 0.13, avail_w * 0.17, avail_w * 0.20]
        m_tbl = Table(m_tbl_data, colWidths=item_widths, repeatRows=1)
        m_st = _make_grid_style([2, 3, 4], has_total=True)
        if not med_rows:
            m_st.add('SPAN', (0, 1), (-1, 1))
            m_st.add('ALIGN', (0, 1), (-1, 1), 'CENTER')
        m_tbl.setStyle(m_st)
        items.append(m_tbl)

        # FERTILIZER TRANSACTIONS
        items.append(Paragraph("FERTILIZER TRANSACTIONS", sec_style))
        fert_rows = data['fertilizer_transactions']
        f_tbl_data = [["Date", "Product", "Qty", "Price", "Amount"]]
        for r in fert_rows:
            f_tbl_data.append([
                _d(r[0]), Paragraph(_esc(r[1] or ''), cell_l),
                _n(r[2]), f"Rs. {_n(r[3])}", f"Rs. {_n(r[4])}"
            ])
        if not fert_rows:
            f_tbl_data.append(["No records", "", "", "", ""])
        f_tbl_data.append(["Total", "", "", "", f"Rs. {_n(data['f_total'])}"])
        f_tbl = Table(f_tbl_data, colWidths=item_widths, repeatRows=1)
        f_st = _make_grid_style([2, 3, 4], has_total=True)
        if not fert_rows:
            f_st.add('SPAN', (0, 1), (-1, 1))
            f_st.add('ALIGN', (0, 1), (-1, 1), 'CENTER')
        f_tbl.setStyle(f_st)
        items.append(f_tbl)
        return items

    def _build_right_flowables(avail_w):
        items = []
        # CROP CALCULATION
        items.append(Paragraph("CROP CALCULATION", sec_style))
        lbls = {
            'seed': 'बीज' if use_hi else 'Seed',
            'prod': 'उत्पादन' if use_hi else 'Production',
            'seed_ret': 'बीज वापस' if use_hi else 'Seed Return',
            'koota': 'कूटा' if use_hi else 'Koota',
            'tot_prod': 'कुल उत्पादन' if use_hi else 'Total Production',
            'tractor': 'ट्रैक्टर' if use_hi else 'Tractor',
            'fert': 'खाद' if use_hi else 'Fertilizer',
            'med': 'दवाई' if use_hi else 'Medicine',
            'weed': 'कचरा मार' if use_hi else 'Weedicide',
            'thresh': 'थ्रेशर' if use_hi else 'Thresher',
            'tot_exp': 'कुल खर्च' if use_hi else 'Total Expenses',
            'f_share': 'किसान भाग (1/3)' if use_hi else 'Farmer Share (1/3)',
            'c_share': 'कंपनी भाग (2/3)' if use_hi else 'Company Share (2/3)',
            'exp1': 'खर्च 1 (ट्रैक्टर+कचरा मार)' if use_hi else 'Expense 1 (Tractor + Weedicide)',
            'exp2': 'खर्च 2 (खाद/3+थ्रेशर/3+दवाई/3)' if use_hi else 'Expense 2 (Fert/3 + Thresher/3 + Med/3)',
            'due': 'किसान से कुल लेना बाकी' if use_hi else 'Total Due from Farmer',
            'mila': 'किसान को कुल मिला (किसान पार्ट+कूता)' if use_hi else 'Farmer Total Received (Share + Koota)',
        }
        cc_data = [
            ["ITEM", "QTY (KG)", "ITEM", "AMOUNT"],
            [lbls['seed'], _n(data['s_total']), lbls['tractor'], f"Rs. {_n(data['t_total'])}"],
            [lbls['prod'], _n(data['cp_total']), lbls['fert'], f"Rs. {_n(data['f_total'])}"],
            [lbls['seed_ret'], _n(data['s_total_return']), lbls['med'], f"Rs. {_n(data['m_total'])}"],
            [lbls['koota'], _n(data['k_total']), lbls['weed'], f"Rs. {_n(data['w_total'])}"],
            [Paragraph(f"<b>{_esc(lbls['tot_prod'])}</b>", cell_b), _n(total_production), lbls['thresh'], f"Rs. {_n(data['th_total'])}"],
            [lbls['tot_exp'], "", "", f"Rs. {_n(total_expenses)}"],
        ]
        cc_tbl = Table(cc_data, colWidths=[avail_w*0.28, avail_w*0.22, avail_w*0.24, avail_w*0.26])
        cc_tbl.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, 0), bold_font),
            ('FONTNAME', (0, 1), (-1, -1), base_font),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
            ('BOX', (0, 0), (-1, 0), 0.5, bd_med),
            ('LINEBELOW', (0, 1), (-1, -2), 0.4, colors.HexColor('#e0e0e0')),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('ALIGN', (3, 0), (3, -1), 'RIGHT'),
            ('FONTNAME', (1, 5), (1, 5), bold_font),
            ('BACKGROUND', (0, -1), (-1, -1), tot_bg),
            ('FONTNAME', (0, -1), (-1, -1), bold_font),
            ('LINEABOVE', (0, -1), (-1, -1), 1.0, accent),
            ('SPAN', (0, -1), (2, -1)),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        items.append(cc_tbl)

        # FINAL CALCULATIONS
        items.append(Paragraph("FINAL CALCULATIONS", sec_style))
        fc_data = [
            ["ITEM", "VALUE"],
            [lbls['f_share'], f"{_n(farmer_share_kg)} kg"],
            [lbls['c_share'], f"{_n(company_share_kg)} kg"],
            [lbls['exp1'], f"Rs. {_n(expense1)}"],
            [lbls['exp2'], f"Rs. {_n(expense2)}"],
            [lbls['due'], f"Rs. {_n(total_due)}"],
            [lbls['mila'], f"{_n(kisan_total_mila)} kg"],
        ]
        fc_tbl = Table(fc_data, colWidths=[avail_w*0.62, avail_w*0.38])
        fc_tbl.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, 0), bold_font),
            ('FONTNAME', (0, 1), (-1, -1), base_font),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
            ('BOX', (0, 0), (-1, 0), 0.5, bd_med),
            ('BACKGROUND', (0, 1), (-1, 1), hl_bg),
            ('FONTNAME', (0, 1), (-1, 1), bold_font),
            ('LINEABOVE', (0, 1), (-1, 1), 0.8, hl_bd),
            ('LINEBELOW', (0, 1), (-1, 1), 0.8, hl_bd),
            ('LINEBELOW', (0, 2), (-1, 4), 0.4, colors.HexColor('#e0e0e0')),
            ('BACKGROUND', (0, 5), (-1, 6), tot_bg),
            ('FONTNAME', (0, 5), (-1, 6), bold_font),
            ('LINEABOVE', (0, 5), (-1, 5), 1.0, accent),
            ('LINEABOVE', (0, 6), (-1, 6), 0.8, accent),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        items.append(fc_tbl)

        # PRODUCTION ENTRIES GRID
        items.append(Paragraph("PRODUCTION ENTRIES (Slip No. - Quantity)", sec_style))
        prod_vals = data['production_values']
        if prod_vals:
            avail_mm = avail_w / mm
            qty_chars = max(len(f"{float(v or 0):,.2f}") for v in prod_vals)
            slip_chars = len(str(len(prod_vals)))
            pair_mm = (slip_chars * 1.6 + 2.0) + (qty_chars * 1.6 + 2.0)
            ppr = max(3, min(10, int(avail_mm // pair_mm)))
            ppr = min(ppr, len(prod_vals))
            pairs = [(i, v) for i, v in enumerate(prod_vals, 1)]
            while len(pairs) % ppr != 0:
                pairs.append((None, None))
            p_head = []
            for _ in range(ppr):
                p_head.extend(["#", "Qty"])
            p_rows = [p_head]
            for idx in range(0, len(pairs), ppr):
                row_cells = []
                for slip, qty in pairs[idx:idx + ppr]:
                    if slip is None:
                        row_cells.extend(["", ""])
                    else:
                        row_cells.extend([str(slip), f"{float(qty or 0):,.2f}"])
                p_rows.append(row_cells)
            slip_w = (avail_w / ppr) * 0.36
            qty_w = (avail_w / ppr) * 0.64
            p_col_w = []
            for _ in range(ppr):
                p_col_w.extend([slip_w, qty_w])
            p_tbl = Table(p_rows, colWidths=p_col_w, repeatRows=1)
            p_st = [
                ('FONTNAME', (0, 0), (-1, 0), bold_font),
                ('FONTNAME', (0, 1), (-1, -1), base_font),
                ('FONTSIZE', (0, 0), (-1, -1), 7),
                ('BACKGROUND', (0, 0), (-1, 0), hdr_bg),
                ('GRID', (0, 0), (-1, -1), 0.35, bd_light),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 1.5),
                ('RIGHTPADDING', (0, 0), (-1, -1), 1.5),
                ('TOPPADDING', (0, 0), (-1, -1), 2),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ]
            for c_idx in range(0, ppr * 2, 2):
                p_st.append(('LINEBEFORE', (c_idx, 0), (c_idx, -1), 0.9, accent))
                p_st.append(('ALIGN', (c_idx + 1, 1), (c_idx + 1, -1), 'RIGHT'))
            p_tbl.setStyle(TableStyle(p_st))
            items.append(p_tbl)
        else:
            items.append(Paragraph("No production entries", note_style))

        prod_sum = sum(prod_vals)
        items.append(Paragraph(
            f"<b>Total Entries:</b> {len(prod_vals)} &nbsp;|&nbsp; <b>Total Quantity:</b> {_n(prod_sum)} kg",
            note_style
        ))
        return items

    measure_tbl = Table(
        [[_build_left_flowables(left_col_w), "", _build_right_flowables(right_col_w)]],
        colWidths=[left_col_w, 4*mm, right_col_w]
    )
    measure_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    _, needed_h = measure_tbl.wrap(doc.width, doc.height)
    if needed_h <= (doc.height - 28*mm):
        two_col = Table(
            [[_build_left_flowables(left_col_w), "", _build_right_flowables(right_col_w)]],
            colWidths=[left_col_w, 4*mm, right_col_w]
        )
        two_col.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        elements.append(two_col)
    else:
        elements.extend(_build_right_flowables(doc.width))
        elements.append(Spacer(1, 3*mm))
        elements.extend(_build_left_flowables(doc.width))

    doc.build(elements)
    buf.seek(0)
    return buf.getvalue()


@app.route("/download-crop-pdf")
def download_crop_pdf():
    open_inline = request.args.get('inline', '').strip() == '1'
    skip_save = request.args.get('no_save', '').strip() == '1' or is_demo_user()
    fallback_endpoint = 'farmer_dues' if request.args.get('no_save', '').strip() == '1' else 'crop_report'
    try:
        farmer = request.args.get('farmer', '')
        crop = request.args.get('crop', '')

        if not farmer or not crop:
            flash("Please select both a farmer and a crop.", "error")
            return redirect(url_for(fallback_endpoint))
        from_date = request.args.get('from_date', '').strip()
        to_date = request.args.get('to_date', '').strip()

        data = fetch_crop_report_data(farmer, crop, from_date, to_date)
        if data is None:
            flash("Database connection failed", "error")
            return redirect(url_for(fallback_endpoint))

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

        # कुल उत्पादन = उत्पादन - बीज वापस
        total_production = cp_total - s_total_return
        total_expenses = t_total + th_total + f_total + m_total + w_total
        
        farmer_share_kg = total_production / 3.0
        company_share_kg = (total_production * 2.0) / 3.0
        
        expense1 = t_total + w_total
        expense2 = (f_total / 3.0) + (th_total / 3.0) + (m_total / 3.0)
        
        # किसान से कुल लेना बाकी (one shared formula)
        total_due = calc_total_due(data)

        # ---- auto-save into farmer_dues when the PDF is generated ----
        if not skip_save:
            try:
                st = save_crop_due(farmer, crop, total_due, from_date, to_date)
                logger.info(f"PDF auto-save due: farmer={farmer!r} crop={crop!r} due={total_due:.2f} -> {st}")
                if st == 'zero':
                    flash(f"Due is Rs. 0.00 for {farmer} / {crop}, so nothing was saved to Farmer Dues.", "error")
            except Exception as e:
                logger.error(f"PDF auto-save due error: {e}")
                traceback.print_exc()
                flash(f"PDF created, but saving the due failed: {str(e)}", "error")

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
                    # (FIX) the old e.replace(day=e.day + 1) crashed on the last day of a month
                    e = e + timedelta(days=1)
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

        print_date = datetime.now().strftime('%d/%m/%Y %H:%M')

        pdf_bytes = None
        if PLAYWRIGHT_AVAILABLE:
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
            <tr class="hl"><td>किसान भाग (1/3)</td><td class="num">{_n(farmer_share_kg)} kg</td></tr>
            <tr><td>कंपनी भाग (2/3)</td><td class="num">{_n(company_share_kg)} kg</td></tr>
            <tr><td>खर्च 1 (ट्रैक्टर+कचरा मार)</td><td class="num">Rs. {_n(expense1)}</td></tr>
            <tr><td>खर्च 2 (खाद/3+थ्रेशर/3+दवाई/3)</td><td class="num">Rs. {_n(expense2)}</td></tr>
            <tr class="total"><td>किसान से कुल लेना बाकी</td><td class="num">Rs. {_n(total_due)}</td></tr>
            <tr class="total"><td>किसान को कुल मिला (किसान पार्ट+कूता)</td><td class="num">{_n(kisan_total_mila)} kg</td></tr>
            """

            period_str = ""
            if from_date and to_date:
                period_str = f" | <b>Period:</b> {from_date} to {to_date}"
            elif from_date:
                period_str = f" | <b>From:</b> {from_date}"
            elif to_date:
                period_str = f" | <b>Up to:</b> {to_date}"

            html = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"><style>
            @page {{ size: A4 landscape; margin: 5mm 10mm 10mm 10mm; }}
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: "Noto Sans Devanagari", "Nirmala UI", "Mangal", sans-serif;
                    font-size: 9pt; color: #1f2d24; }}
            
            .header {{ display: flex; align-items: center; gap: 8px; border-bottom: 2px solid #4a7c4e; padding-bottom: 5px; margin-bottom: 4px; }}
            .icon {{ width: 36px; height: 36px; background: #4a7c4e; border-radius: 4px; display: flex; align-items: center; justify-content: center; }}
            .icon svg {{ width: 22px; height: 22px; fill: white; }}
            .title-box h1 {{ font-size: 18pt; font-weight: 700; color: #1f2d24; margin: 0; }}
            .title-box p {{ font-size: 9pt; color: #666; margin: 0; }}
            
            .meta-info {{ display: flex; justify-content: space-between; font-size: 13pt; margin-bottom: 6px; }}
            
            .cols {{ display: flex; gap: 10px; }}
            .left-col {{ flex: 1; }}
            .right-col {{ flex: 1; }}
            
            h3 {{ font-size: 11pt; padding: 3px 0; border-bottom: 1px solid #4a7c4e; margin-top: 4px; margin-bottom: 3px; color: #4a7c4e; text-transform: uppercase; }}
            
            table {{ width: 100%; border-collapse: collapse; font-size: 9pt; margin-bottom: 2px; }}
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
            .final-calc-table tr.hl td {{ background: #fff0b8; font-weight: 700; font-size: 10pt; border-top: 1px solid #B9860F; border-bottom: 1px solid #B9860F; }}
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
                <span><b>Farmer:</b> {_esc(farmer)} | <b>Crop:</b> {_esc(crop)}{period_str}</span>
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

            pdf_bytes = _render_html_to_pdf_via_playwright(
                html,
                format='A4',
                landscape=True,
                margin={'top': '5mm', 'bottom': '10mm', 'left': '10mm', 'right': '10mm'},
            )

        if not pdf_bytes:
            pdf_bytes = _build_crop_report_pdf_reportlab(
                farmer=farmer,
                crop=crop,
                from_date=from_date,
                to_date=to_date,
                data=data,
                total_production=total_production,
                total_expenses=total_expenses,
                farmer_share_kg=farmer_share_kg,
                company_share_kg=company_share_kg,
                expense1=expense1,
                expense2=expense2,
                total_due=total_due,
                kisan_total_mila=kisan_total_mila,
                print_date=print_date,
            )

        return send_file(BytesIO(pdf_bytes), as_attachment=not open_inline,
                        download_name=f"crop_report_{sanitize_filename(farmer)}_{sanitize_filename(crop)}_{datetime.now().strftime('%Y%m%d')}.pdf",
                        mimetype='application/pdf')

    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for(fallback_endpoint))
    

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
        ensure_sugarcane_transport_columns(conn)
        cols = _get_sugarcane_transport_columns(conn)
        if 'phone' in cols and 'phone_number' in cols:
            phone_expr = "COALESCE(NULLIF(TRIM(phone), ''), NULLIF(TRIM(phone_number), ''), '')"
        elif 'phone' in cols:
            phone_expr = "COALESCE(TRIM(phone), '')"
        elif 'phone_number' in cols:
            phone_expr = "COALESCE(TRIM(phone_number), '')"
        else:
            phone_expr = "''"

        cur = conn.cursor()
        from_date = request.args.get('from_date', '').strip()
        to_date = request.args.get('to_date', '').strip()
        selected_fy = request.args.get('fy', '').strip()
        if 'fy' not in request.args and not from_date and not to_date:
            selected_fy = 'all'
        from_date, to_date, selected_fy = resolve_fy_state('sugarcane', from_date, to_date, selected_fy, allow_auto=False)
        farmer_name = request.args.get('farmer_name', '').strip()
        cur.execute("SELECT DISTINCT TRIM(i_name) FROM sugarcane_transport WHERE i_name IS NOT NULL AND TRIM(i_name) <> '' ORDER BY TRIM(i_name)")
        farmer_names = [row[0] for row in cur.fetchall()]
        query = f"""SELECT sl_no, i_date, slip_no, i_name, wet, transport_charge,
                           COALESCE(amount, wet * transport_charge),
                           COALESCE(entered_by, ''), entered_at, COALESCE(paid, FALSE),
                           {phone_expr}
                    FROM sugarcane_transport WHERE 1=1"""
        params = []
        if from_date:
            query += " AND i_date >= %s"; params.append(from_date)
        if to_date:
            query += " AND i_date <= %s"; params.append(to_date)
        if farmer_name:
            query += " AND TRIM(i_name) = %s"; params.append(farmer_name)
        query += " ORDER BY i_date DESC, sl_no DESC"
        cur.execute(query, params)
        rows = cur.fetchall()
        processed_rows = []
        total_wet = total_transport_charge = total_amount = 0.0
        paid_amount = unpaid_amount = 0.0
        paid_records = unpaid_records = 0
        for row in rows:
            amt = float(row[6] or 0)
            is_paid = bool(row[9])
            processed_rows.append({
                'sl_no': row[0], 'i_date': row[1], 'slip_no': row[2], 'i_name': row[3],
                'wet': float(row[4] or 0),
                'transport_charge': float(row[5] or 0),
                'amount': amt,
                'entered_by': row[7] or '',
                'entered_at': row[8],
                'paid': is_paid,
                'phone': row[10] or '',
            })
            total_wet += float(row[4] or 0)
            total_transport_charge += float(row[5] or 0)
            total_amount += amt
            if is_paid:
                paid_records += 1
                paid_amount += amt
            else:
                unpaid_records += 1
                unpaid_amount += amt
        cur.close(); conn.close()
        return render_template("sugarcane_transport_report.html",
            rows=processed_rows, farmer_names=farmer_names,
            selected_farmer=farmer_name, from_date=from_date, to_date=to_date,
            selected_fy=selected_fy, total_wet=total_wet, total_transport_charge=total_transport_charge,
            total_amount=total_amount, paid_amount=paid_amount, unpaid_amount=unpaid_amount,
            paid_records=paid_records, unpaid_records=unpaid_records,
            upi_id=UPI_ID, upi_payee_name=UPI_PAYEE_NAME)
    except Exception as e:
        traceback.print_exc()
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('home'))


@app.route("/download_transport_report_pdf")
def download_transport_report_pdf():
    open_inline = request.args.get('inline', '').strip() == '1'
    farmer_name = request.args.get('farmer_name', '').strip()
    from_date = request.args.get('from_date', '').strip()
    to_date = request.args.get('to_date', '').strip()
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('sugarcane_transport_report'))
    try:
        ensure_sugarcane_transport_columns(conn)
        cols = _get_sugarcane_transport_columns(conn)
        if 'phone' in cols and 'phone_number' in cols:
            phone_expr = "COALESCE(NULLIF(TRIM(phone), ''), NULLIF(TRIM(phone_number), ''), '')"
        elif 'phone' in cols:
            phone_expr = "COALESCE(TRIM(phone), '')"
        elif 'phone_number' in cols:
            phone_expr = "COALESCE(TRIM(phone_number), '')"
        else:
            phone_expr = "''"

        cur = conn.cursor()
        query = f"""SELECT i_date, slip_no, i_name, wet, transport_charge,
                           COALESCE(amount, wet * transport_charge),
                           COALESCE(entered_by, ''), COALESCE(paid, FALSE),
                           {phone_expr}
                    FROM sugarcane_transport WHERE 1=1"""
        params = []
        if from_date:
            query += " AND i_date >= %s"; params.append(from_date)
        if to_date:
            query += " AND i_date <= %s"; params.append(to_date)
        if farmer_name:
            query += " AND TRIM(i_name) = %s"; params.append(farmer_name)
        query += " ORDER BY i_date DESC, sl_no DESC"
        cur.execute(query, params)
        rows = cur.fetchall()
        cur.close(); conn.close()

        total_wet = sum(float(r[3] or 0) for r in rows)
        total_tc = sum(float(r[4] or 0) for r in rows)
        total_amt = sum(float(r[5] or 0) for r in rows)
        paid_cnt = sum(1 for r in rows if r[7])
        unpaid_cnt = len(rows) - paid_cnt

        def _esc(v):
            s = str(v) if v is not None else ''
            return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        def _num(v):
            return f"{float(v or 0):,.2f}"

        period_label = (
            f"{from_date} to {to_date}" if (from_date and to_date)
            else (f"From {from_date}" if from_date else (f"Up to {to_date}" if to_date else "All Time"))
        )
        farmer_label = farmer_name or "All Farmers"
        filename_farmer = sanitize_filename(farmer_name) if farmer_name else "all_farmers"
        download_name = f"sugarcane_transport_{filename_farmer}_{datetime.now().strftime('%Y%m%d')}.pdf"

        pdf_bytes = None
        if PLAYWRIGHT_AVAILABLE:
            tr_html = "".join(
                f"<tr>"
                f"<td>{idx}</td>"
                f"<td>{r[0].strftime('%d-%m-%Y') if r[0] else ''}</td>"
                f"<td><b>{_esc(r[1])}</b></td>"
                f"<td>{_esc(r[2])}</td>"
                f"<td>{_esc(r[8] or '-')}</td>"
                f"<td class='num'>{_num(r[3])}</td>"
                f"<td class='num'>Rs. {_num(r[4])}</td>"
                f"<td class='num'><b>Rs. {_num(r[5])}</b></td>"
                f"<td>{_esc(r[6] or '-')}</td>"
                f"<td>{'PAID' if r[7] else 'UNPAID'}</td>"
                f"</tr>"
                for idx, r in enumerate(rows, 1)
            ) or '<tr><td colspan="10" style="text-align:center;padding:16px;">No transport records found</td></tr>'

            html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
@page {{ size: A4 landscape; margin: 10mm; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: Arial, sans-serif; color: #1f2937; font-size: 9.5pt; }}
.hdr {{ border-bottom: 2px solid #0f3460; padding-bottom: 8px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: flex-end; }}
.hdr h1 {{ font-size: 16pt; color: #0f3460; }}
.hdr .meta {{ font-size: 9pt; color: #4b5563; text-align: right; }}
.stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }}
.sbox {{ border: 1px solid #d1d5db; border-radius: 6px; padding: 7px 10px; background: #f8fafc; }}
.sbox .lbl {{ font-size: 7.5pt; text-transform: uppercase; color: #6b7280; font-weight: 700; }}
.sbox .val {{ font-size: 12pt; font-weight: 700; color: #111827; margin-top: 2px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9pt; }}
th {{ background: #e5e7eb; padding: 6px 8px; text-align: left; border: 1px solid #9ca3af; font-size: 8.5pt; text-transform: uppercase; }}
td {{ padding: 5px 8px; border: 1px solid #d1d5db; }}
th.num, td.num {{ text-align: right; white-space: nowrap; }}
tfoot td {{ background: #f3f4f6; font-weight: 700; border-top: 2px solid #374151; }}
</style></head><body>
<div class="hdr">
    <div><h1>Sugarcane Transport Report</h1><div>Farmer: <b>{_esc(farmer_label)}</b> &nbsp;|&nbsp; Period: <b>{_esc(period_label)}</b></div></div>
    <div class="meta">Generated: {datetime.now().strftime('%d-%m-%Y %I:%M %p')}</div>
</div>
<div class="stats">
    <div class="sbox"><div class="lbl">Records</div><div class="val">{len(rows)} ({paid_cnt} Paid / {unpaid_cnt} Unpaid)</div></div>
    <div class="sbox"><div class="lbl">Total Wet (kg)</div><div class="val">{_num(total_wet)}</div></div>
    <div class="sbox"><div class="lbl">Transport Charge Sum</div><div class="val">Rs. {_num(total_tc)}</div></div>
    <div class="sbox"><div class="lbl">Total Amount</div><div class="val">Rs. {_num(total_amt)}</div></div>
</div>
<table>
    <thead><tr><th>#</th><th>Date</th><th>Slip No</th><th>Farmer</th><th>Phone</th><th class="num">Wet (kg)</th><th class="num">Rate / Charge</th><th class="num">Amount</th><th>Entered By</th><th>Status</th></tr></thead>
    <tbody>{tr_html}</tbody>
    <tfoot><tr><td colspan="5">TOTAL ({len(rows)} records)</td><td class="num">{_num(total_wet)}</td><td class="num">Rs. {_num(total_tc)}</td><td class="num">Rs. {_num(total_amt)}</td><td colspan="2"></td></tr></tfoot>
</table>
</body></html>"""

            pdf_bytes = _render_html_to_pdf_via_playwright(
                html, format='A4', landscape=True,
                margin={'top': '8mm', 'bottom': '8mm', 'left': '8mm', 'right': '8mm'}
            )

        if pdf_bytes:
            return send_file(BytesIO(pdf_bytes), as_attachment=not open_inline,
                             download_name=download_name, mimetype='application/pdf')

        # ReportLab fallback if Playwright or browser binary is unavailable
        buf = BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4),
                                topMargin=10*mm, bottomMargin=10*mm, leftMargin=10*mm, rightMargin=10*mm)
        styles = getSampleStyleSheet()
        elems = [
            Paragraph(f"Sugarcane Transport Report — {_esc(farmer_label)} ({_esc(period_label)})", styles['Heading2']),
            Spacer(1, 0.15*inch),
        ]
        tbl_data = [["#", "Date", "Slip No", "Farmer", "Phone", "Wet (kg)", "Charge", "Amount", "Status"]]
        for idx, r in enumerate(rows, 1):
            tbl_data.append([
                str(idx), r[0].strftime('%d-%m-%Y') if r[0] else '', str(r[1] or ''),
                str(r[2] or ''), str(r[8] or '-'), _num(r[3]), _num(r[4]), _num(r[5]),
                'PAID' if r[7] else 'UNPAID'
            ])
        tbl_data.append(["", "", "", "TOTAL", "", _num(total_wet), _num(total_tc), _num(total_amt), ""])
        t = Table(tbl_data, repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e5e7eb')),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f3f4f6')),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('FONTNAME', (0, 0), (-1, 0), HINDI_BOLD_FONT),
            ('FONTNAME', (0, 1), (-1, -2), HINDI_FONT),
            ('FONTNAME', (0, -1), (-1, -1), HINDI_BOLD_FONT),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('ALIGN', (5, 0), (7, -1), 'RIGHT'),
        ]))
        elems.append(t)
        doc.build(elems)
        buf.seek(0)
        return send_file(buf, as_attachment=not open_inline,
                         download_name=download_name, mimetype='application/pdf')
    except Exception as e:
        traceback.print_exc()
        flash(f'Error generating PDF: {str(e)}', 'error')
        return redirect(url_for('sugarcane_transport_report', farmer_name=farmer_name, from_date=from_date, to_date=to_date))


@app.route("/record_transport_payment", methods=["POST"])
def record_transport_payment():
    if not verify_csrf_token():
        return jsonify({'success': False, 'error': 'Invalid security token. Please refresh and try again.'}), 403
    data = request.get_json(silent=True) or request.form
    farmer = (data.get('farmer') or '').strip()
    from_date = (data.get('from_date') or '').strip()
    to_date = (data.get('to_date') or '').strip()
    if not farmer:
        return jsonify({'success': False, 'error': 'Farmer name is required.'}), 400
    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'error': 'Database connection failed.'}), 500
    try:
        ensure_sugarcane_transport_columns(conn)
        cur = conn.cursor()
        sql = "UPDATE sugarcane_transport SET paid = TRUE WHERE TRIM(i_name) = %s AND COALESCE(paid, FALSE) = FALSE"
        params = [farmer]
        if from_date:
            sql += " AND i_date >= %s"; params.append(from_date)
        if to_date:
            sql += " AND i_date <= %s"; params.append(to_date)
        cur.execute(sql, params)
        updated = cur.rowcount
        conn.commit()
        cur.close(); conn.close()
        return jsonify({'success': True, 'updated': updated})
    except Exception as e:
        conn.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route("/send_whatsapp_sugarcane_transport")
def send_whatsapp_sugarcane_transport():
    farmer = (request.args.get('farmer_name') or '').strip()
    sl_no_raw = (request.args.get('sl_no') or '').strip()
    from_date = (request.args.get('from_date') or '').strip()
    to_date = (request.args.get('to_date') or '').strip()
    selected_fy = (request.args.get('fy') or 'all').strip()
    single_sl_no = int(sl_no_raw) if sl_no_raw.isdigit() else None

    back_kwargs = {}
    if farmer:
        back_kwargs['farmer_name'] = farmer
    if selected_fy:
        back_kwargs['fy'] = selected_fy
    if from_date:
        back_kwargs['from_date'] = from_date
    if to_date:
        back_kwargs['to_date'] = to_date
    back_url = url_for('sugarcane_transport_report', **back_kwargs)

    if not farmer and single_sl_no is None:
        flash("Please select a farmer first to send the report on WhatsApp.", "warning")
        return redirect(back_url)

    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(back_url)

    cur = conn.cursor()
    try:
        ensure_sugarcane_transport_columns(conn)
        cols = _get_sugarcane_transport_columns(conn)
        if 'phone' in cols and 'phone_number' in cols:
            phone_expr = "COALESCE(NULLIF(TRIM(phone), ''), NULLIF(TRIM(phone_number), ''), '')"
        elif 'phone' in cols:
            phone_expr = "COALESCE(TRIM(phone), '')"
        elif 'phone_number' in cols:
            phone_expr = "COALESCE(TRIM(phone_number), '')"
        else:
            phone_expr = "''"

        query = f"""SELECT sl_no, i_date, slip_no, TRIM(i_name), wet, transport_charge,
                           COALESCE(amount, wet * transport_charge),
                           COALESCE(paid, FALSE), {phone_expr}
                    FROM sugarcane_transport WHERE 1=1"""
        params = []
        if single_sl_no is not None:
            query += " AND sl_no = %s"
            params.append(single_sl_no)
        else:
            query += " AND TRIM(i_name) = %s"
            params.append(farmer)
            if from_date:
                query += " AND i_date >= %s"
                params.append(from_date)
            if to_date:
                query += " AND i_date <= %s"
                params.append(to_date)
        query += " ORDER BY i_date ASC, sl_no ASC"

        cur.execute(query, params)
        rows = cur.fetchall()
        if not rows:
            flash("No sugarcane transport records found to send on WhatsApp.", "warning")
            return redirect(back_url)

        if not farmer:
            farmer = (rows[0][3] or '').strip()
            back_kwargs['farmer_name'] = farmer
            back_url = url_for('sugarcane_transport_report', **back_kwargs)

        raw_phone = next((str(r[8] or '').strip() for r in reversed(rows) if str(r[8] or '').strip()), '')
        if not raw_phone:
            cur.execute(f"""
                SELECT {phone_expr} FROM sugarcane_transport
                WHERE LOWER(TRIM(i_name)) = LOWER(TRIM(%s))
                  AND {phone_expr} <> ''
                ORDER BY i_date DESC, sl_no DESC LIMIT 1
            """, (farmer,))
            p_row = cur.fetchone()
            raw_phone = str(p_row[0]).strip() if (p_row and p_row[0]) else ''

        if not raw_phone:
            flash(f"WhatsApp number not found for {farmer}. Click Edit to add a 10-digit phone number first.", "error")
            return redirect(back_url)

        phone = _normalize_whatsapp_phone(raw_phone)
        if len(phone) < 10:
            flash(f"Invalid WhatsApp number for {farmer}. Click Edit to save a valid 10-digit mobile number.", "error")
            return redirect(back_url)

        total_wet = sum(float(r[4] or 0) for r in rows)
        total_amt = sum(float(r[6] or 0) for r in rows)
        paid_amt = sum(float(r[6] or 0) for r in rows if bool(r[7]))
        unpaid_amt = round(max(0.0, total_amt - paid_amt), 2)

        period_str = (
            f"{from_date} से {to_date}" if (from_date and to_date)
            else (f"{from_date} से आगे" if from_date else (f"{to_date} तक" if to_date else "सभी रिकॉर्ड"))
        )

        header_hindi = (
            "*गन्ना परिवहन विवरण*\n\n"
            f"नमस्ते {farmer},\n"
            f"अवधि: {period_str}\n"
            "आपकी गन्ना परिवहन प्रविष्टियाँ नीचे दी गई हैं:\n\n"
        )

        summary_lines = []
        blocks = []
        for r in rows:
            date_str = r[1].strftime('%d-%m-%Y') if r[1] else '-'
            slip_str = str(r[2] or '-').strip()
            wet_val = float(r[4] or 0)
            rate_val = float(r[5] or 0)
            amt_val = float(r[6] or 0)
            status_hi = "PAID" if bool(r[7]) else "UNPAID"
            summary_lines.append(f"• {date_str} | पर्ची {slip_str} | {wet_val:.2f} कुंतल | ₹{amt_val:.2f} ({status_hi})")
            blocks.append(
                f"*तारीख :* {date_str}\n"
                f"*पर्ची नं :* {slip_str}\n"
                f"*वजन :* {wet_val:.2f} कुंतल\n"
                f"*दर :* Rs. {rate_val:,.2f}/कुंतल\n"
                f"*कुल राशि :* Rs. {amt_val:,.2f}\n"
                f"*स्थिति :* {status_hi}"
            )

        footer_parts = [
            f"\n\n*कुल पर्ची:* {len(rows)}",
            f"*कुल वजन:* {total_wet:.2f} कुंतल",
            f"*कुल राशि:* ₹{total_amt:,.2f}",
        ]
        if paid_amt > 0:
            footer_parts.append(f"*जमा राशि:* ₹{paid_amt:,.2f}")
        footer_parts.append(f"*कुल बकाया राशि:* ₹{unpaid_amt:,.2f}")
        if unpaid_amt > 0:
            footer_parts.append(
                "\nकृपया शीघ्र ही बकाया राशि जमा करें।\n\n"
                f"*UPI से भुगतान करें:* {UPI_ID}\n"
                f"नाम: {UPI_PAYEE_NAME}"
            )
        footer_hindi = "\n".join(footer_parts)

        summary_message = header_hindi + "\n".join(summary_lines) + footer_hindi
        full_message = header_hindi + "\n----------------------\n".join(blocks) + footer_hindi

        safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', farmer).strip('_') or 'farmer'
        if os.environ.get('WHATSAPP_PHONE_NUMBER_ID', '').strip() and os.environ.get('WHATSAPP_ACCESS_TOKEN', '').strip():
            sent_ok, send_status = _send_whatsapp_cloud_api_with_image(
                phone, full_message, png_bytes=None, filename=f"sugarcane_transport_{safe_name}.png"
            )
            if sent_ok:
                flash(f"✅ Sugarcane transport report sent on WhatsApp to {farmer} ({phone})!", "success")
                return redirect(back_url)
            if send_status != "not_configured":
                flash(f"Auto WhatsApp send failed ({send_status}). Opening WhatsApp link instead.", "warning")

        url_message, was_truncated = _fit_whatsapp_url_message(
            full_message, summary_message, header_hindi, summary_lines, footer_hindi, True
        )
        return _render_whatsapp_launch_page(
            farmer=farmer,
            phone=phone,
            full_message=full_message,
            url_message=url_message,
            back_url=back_url,
            send_full_report=True,
            was_truncated=was_truncated,
        )
    except Exception as e:
        traceback.print_exc()
        flash(f"Error preparing WhatsApp message: {str(e)}", "error")
        return redirect(back_url)
    finally:
        cur.close()
        conn.close()

# ================================================
# OTHER FORM ROUTES
# ================================================
_PK_CACHE = {}

def get_table_pk(table, default='sl_no'):
    """Name of the primary-key column of a table (falls back to sl_no)."""
    if table in _PK_CACHE:
        return _PK_CACHE[table]
    pk = default
    conn = get_db_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""SELECT a.attname
                           FROM pg_index i
                           JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
                           WHERE i.indrelid = %s::regclass AND i.indisprimary""", (table,))
            row = cur.fetchone()
            if row:
                pk = row[0]
            cur.close()
        except Exception as e:
            logger.error(f"get_table_pk({table}) error: {e}")
        finally:
            conn.close()
    _PK_CACHE[table] = pk
    return pk

def _hhmm(v):
    """Value for <input type=time> (HH:MM)."""
    if v is None:
        return ''
    if hasattr(v, 'strftime'):
        return v.strftime('%H:%M')
    return str(v).strip()[:5]

TRACTOR_REASON_OPTIONS = [
    ('बखरनी', 'बखरनी (Bakharani)'),
    ('प्लाऊ', 'प्लाऊ (Plough)'),
    ('ट्राली', 'ट्राली (Trolley)'),
    ('रोटरवेटर', 'रोटरवेटर (Rotavator)'),
    ('कैच व्हील', 'कैच व्हील (Cage Wheel )'),
    ('घारे', 'घारे (Ghare)')
]

@app.route("/tractor_form")
def tractor_form():
    pk = get_table_pk('tractor')
    is_admin = _user_has_permission('all')
    edit_id = request.args.get('edit', type=int)
    entries = []
    edit_entry = None

    if edit_id and not is_admin:
        flash("केवल एडमिन ही ट्रैक्टर प्रविष्टि सुधार सकते हैं। (Only Admins can edit tractor operations.)", "error")
        edit_id = None

    def row_to_dict(r):
        mins = calc_run_minutes(r[4], r[5])
        return {
            'id': r[0],
            'date_str': r[1].strftime('%d/%m/%y') if r[1] else '',
            'date_val': r[1].isoformat() if r[1] else '',
            'name': r[2] or '',
            'crop': r[3] or '',
            'start': fmt_time_12h(r[4]), 'stop': fmt_time_12h(r[5]),
            'start_val': _hhmm(r[4]), 'stop_val': _hhmm(r[5]),
            'duration': fmt_minutes(mins),
            'rate': float(r[6] or 0),
            'amount': float(r[7] or 0),
            'reason': r[8] or '',
        }

    cols = f"{pk}, sdate, name_batayidar, crop, start_time, stop_time, rate, amount, reason"
    conn = get_db_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute(f"SELECT {cols} FROM tractor ORDER BY sdate DESC, {pk} DESC LIMIT 100")
            entries = [row_to_dict(r) for r in cur.fetchall()]
            if edit_id and is_admin:
                cur.execute(f"SELECT {cols} FROM tractor WHERE {pk} = %s", (edit_id,))
                row = cur.fetchone()
                if row:
                    edit_entry = row_to_dict(row)
                else:
                    flash("Entry not found.", "error")
            cur.close()
        except Exception as e:
            logger.error(f"tractor_form load error: {e}")
            traceback.print_exc()
            flash(f"Error loading entries: {str(e)}", "error")
        finally:
            conn.close()

    names = list(get_batayidars())
    crops = list(get_crops())
    reason_options = list(TRACTOR_REASON_OPTIONS)
    if edit_entry:      # keep the saved values selectable even if they left the master lists
        if edit_entry['name'] and edit_entry['name'] not in names:
            names.append(edit_entry['name'])
        if edit_entry['crop'] and edit_entry['crop'] not in crops:
            crops.append(edit_entry['crop'])
        if edit_entry['reason'] and edit_entry['reason'] not in [v for v, _ in reason_options]:
            reason_options.append((edit_entry['reason'], edit_entry['reason']))

    return render_template("tractor_form.html", names=names, crops=crops,
                           reason_options=reason_options, entries=entries,
                           edit_entry=edit_entry, is_admin=is_admin,
                           today=datetime.now().strftime('%Y-%m-%d'))

@app.route("/update/tractor/<int:entry_id>", methods=["POST"])
def update_tractor(entry_id):
    if not _user_has_permission('all'):
        flash("केवल एडमिन ही ट्रैक्टर प्रविष्टि सुधार सकते हैं। (Only Admins can edit tractor operations.)", "error")
        return redirect(url_for('tractor_form'))
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_form', edit=entry_id))
    cur = conn.cursor()
    try:
        pk = get_table_pk('tractor')
        cur.execute(f"""UPDATE tractor
                        SET sdate=%s, name_batayidar=%s, crop=%s, start_time=%s,
                            stop_time=%s, rate=%s, reason=%s
                        WHERE {pk}=%s""",
                    (_normalize_entry_date(request.form['sdate']), request.form['name_batayidar'], request.form['crop'],
                     _normalize_entry_time(request.form['start_time']), _normalize_entry_time(request.form['stop_time']),
                     request.form['rate'], request.form['reason'], entry_id))
        conn.commit()
        flash('✅ Entry updated successfully!', 'success')
        return redirect(url_for('tractor_form'))
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('tractor_form', edit=entry_id))
    finally:
        cur.close(); conn.close()

@app.route("/insert/tractor", methods=["POST"])
def insert_tractor():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('tractor_form'))
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO tractor (sdate, name_batayidar, crop, start_time, stop_time, rate, reason) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (_normalize_entry_date(request.form['sdate']), request.form['name_batayidar'], request.form['crop'],
                     _normalize_entry_time(request.form['start_time']), _normalize_entry_time(request.form['stop_time']),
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
                    (_normalize_entry_date(request.form['sdate']), request.form['name_batayidar'], request.form['crop'],
                     _normalize_entry_time(request.form['start_time']), _normalize_entry_time(request.form['stop_time']),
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
                     request.form['qty'], _normalize_entry_date(request.form['date'])))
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
        entry_date = _normalize_entry_date(request.form.get('entry_date', ''))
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
        idate = _normalize_entry_date(request.form.get('idate', ''))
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
        invalidate_fy_settings_cache()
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
        i_date = _normalize_entry_date(request.form.get('i_date', ''))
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
        idate = _normalize_entry_date(request.form.get('idate', ''))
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
        allow_auto = ('fy' not in request.args and 'from_date' not in request.args and 'to_date' not in request.args)
        from_date, to_date, selected_fy = resolve_fy_state('agri', from_date, to_date, selected_fy, allow_auto=allow_auto)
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
        allow_auto = ('fy' not in request.args and 'from_date' not in request.args and 'to_date' not in request.args)
        from_date, to_date, selected_fy = resolve_fy_state('agri', from_date, to_date, selected_fy, allow_auto=allow_auto)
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
                    entered_by VARCHAR(100),
                    entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    cur.execute("ALTER TABLE public.diesel_purchase ADD COLUMN IF NOT EXISTS entered_by VARCHAR(100)")
    cur.execute("ALTER TABLE public.diesel_purchase ADD COLUMN IF NOT EXISTS entered_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP")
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
        cur.execute("""SELECT sl_no AS id, purchase_date, product, amount, rate, total_liter, bill_image_path,
                              COALESCE(entered_by, '') AS entered_by,
                              COALESCE(TO_CHAR(entered_at, 'YYYY-MM-DD HH24:MI'), '') AS entered_at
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

def _diesel_after_save_url():
    return url_for('diesel_index') if _user_has_permission('diesel_register') else url_for('diesel_add')

@app.route("/diesel/add", methods=["GET", "POST"])
def diesel_add():
    if request.method == "POST":
        if not verify_csrf_token():
            flash("Session expired or invalid security token. Please try again.", "danger")
            return redirect(url_for('diesel_add'))
        conn = get_db_connection()
        if not conn:
            flash("Database connection failed", "danger")
            return redirect(url_for('diesel_add'))
        try:
            ensure_diesel_table(conn)
            purchase_date = _normalize_entry_date(request.form.get('purchase_date', ''))
            product = request.form.get('product', '').strip() or 'Diesel'
            amount = float(request.form.get('amount') or 0)
            rate = float(request.form.get('rate') or 0)
            entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]
            if not purchase_date or amount <= 0 or rate <= 0:
                flash("Date, amount and rate are required (greater than zero).", "danger")
                return redirect(url_for('diesel_add'))
            bill_path = save_diesel_bill(request.files.get('bill_image'))
            cur = conn.cursor()
            cur.execute("""INSERT INTO diesel_purchase
                           (purchase_date, product, amount, rate, bill_image_path, entered_by, entered_at)
                           VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)""",
                        (purchase_date, product, amount, rate, bill_path, entered_by))
            conn.commit()
            cur.close(); conn.close()
            flash("✅ Diesel purchase added successfully!", "success")
            return redirect(_diesel_after_save_url())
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
        return redirect(_diesel_after_save_url())
    try:
        ensure_diesel_table(conn)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""SELECT sl_no AS id, purchase_date, product, amount, rate, total_liter, bill_image_path,
                              COALESCE(entered_by, '') AS entered_by,
                              COALESCE(TO_CHAR(entered_at, 'YYYY-MM-DD HH24:MI'), '') AS entered_at
                       FROM diesel_purchase WHERE sl_no = %s""", (purchase_id,))
        purchase = cur.fetchone()
        if not purchase:
            cur.close(); conn.close()
            flash("Purchase not found.", "danger")
            return redirect(_diesel_after_save_url())

        if request.method == "POST":
            if not verify_csrf_token():
                cur.close(); conn.close()
                flash("Session expired or invalid security token. Please try again.", "danger")
                return redirect(url_for('diesel_edit', purchase_id=purchase_id))
            purchase_date = _normalize_entry_date(request.form.get('purchase_date', ''))
            product = request.form.get('product', '').strip() or 'Diesel'
            amount = float(request.form.get('amount') or 0)
            rate = float(request.form.get('rate') or 0)
            entered_by = ((session.get('username') or '').strip() or 'Unknown')[:100]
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
                               bill_image_path=%s,
                               entered_by=COALESCE(NULLIF(entered_by, ''), %s),
                               entered_at=COALESCE(entered_at, CURRENT_TIMESTAMP)
                           WHERE sl_no=%s""",
                        (purchase_date, product, amount, rate, bill_path, entered_by, purchase_id))
            conn.commit()
            cur.close(); conn.close()
            flash("✅ Diesel purchase updated successfully!", "success")
            return redirect(_diesel_after_save_url())

        cur.close(); conn.close()
        return render_template("diesel_form.html", edit_mode=True, purchase=purchase, now=datetime.now())
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        traceback.print_exc()
        flash(f"Error: {str(e)}", "danger")
        return redirect(_diesel_after_save_url())

@app.route("/diesel/delete/<int:purchase_id>", methods=["POST"])
def diesel_delete(purchase_id):
    if not verify_csrf_token():
        flash("Session expired or invalid security token. Please try again.", "danger")
        return redirect(_diesel_after_save_url())
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "danger")
        return redirect(_diesel_after_save_url())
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
    return redirect(_diesel_after_save_url())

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
    allow_auto = ('fy' not in request.args and 'from_date' not in request.args and 'to_date' not in request.args)
    from_date, to_date, selected_fy = resolve_fy_state('agri', from_date, to_date, selected_fy, allow_auto=allow_auto)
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
# FARMER DUES  (search + paid/pending)
# Table: farmer_dues (id, report_date, farmer_name, crop_name, total_due_amount, is_paid, paid_date)
# Dues are saved automatically when a Crop Report is generated (see save_crop_due).
# ================================================
MAX_DUE_AMOUNT = Decimal('99999999.99')      # numeric(10,2) limit


def ensure_farmer_dues_table(conn):
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS farmer_dues (
                    id SERIAL PRIMARY KEY,
                    report_date DATE NOT NULL,
                    farmer_name VARCHAR(150) NOT NULL,
                    crop_name VARCHAR(100) NOT NULL,
                    total_due_amount NUMERIC(10,2) NOT NULL,
                    from_date DATE,
                    to_date DATE,
                    is_paid BOOLEAN DEFAULT FALSE,
                    paid_date DATE,
                    paid_amount NUMERIC(10,2) NOT NULL DEFAULT 0)""")
    # older tables created before paid/date/partial tracking existed
    cur.execute("ALTER TABLE farmer_dues ADD COLUMN IF NOT EXISTS from_date DATE")
    cur.execute("ALTER TABLE farmer_dues ADD COLUMN IF NOT EXISTS to_date DATE")
    cur.execute("ALTER TABLE farmer_dues ADD COLUMN IF NOT EXISTS is_paid BOOLEAN DEFAULT FALSE")
    cur.execute("ALTER TABLE farmer_dues ADD COLUMN IF NOT EXISTS paid_date DATE")
    cur.execute("ALTER TABLE farmer_dues ADD COLUMN IF NOT EXISTS paid_amount NUMERIC(10,2) NOT NULL DEFAULT 0")
    cur.execute("""CREATE TABLE IF NOT EXISTS farmer_due_payments (
                    id SERIAL PRIMARY KEY,
                    due_id INTEGER NOT NULL REFERENCES farmer_dues(id) ON DELETE CASCADE,
                    payment_date DATE NOT NULL,
                    amount NUMERIC(10,2) NOT NULL,
                    note VARCHAR(200),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    # Backfill legacy full-paid rows into paid_amount + farmer_due_payments once
    cur.execute("""UPDATE farmer_dues
                   SET paid_amount = total_due_amount
                   WHERE COALESCE(is_paid, FALSE) = TRUE
                     AND COALESCE(paid_amount, 0) = 0
                     AND total_due_amount > 0""")
    cur.execute("""INSERT INTO farmer_due_payments (due_id, payment_date, amount, note)
                   SELECT d.id, COALESCE(d.paid_date, d.report_date), d.paid_amount, 'Full payment'
                   FROM farmer_dues d
                   WHERE COALESCE(d.paid_amount, 0) > 0
                     AND NOT EXISTS (
                         SELECT 1 FROM farmer_due_payments p WHERE p.due_id = d.id
                     )""")
    conn.commit()
    cur.close()


def _sync_farmer_due_totals(cur, due_id):
    cur.execute("""SELECT total_due_amount FROM farmer_dues WHERE id = %s""", (due_id,))
    d_row = cur.fetchone()
    if not d_row:
        return None
    total_due = Decimal(str(d_row[0] or 0)).quantize(Decimal('0.01'))
    cur.execute("""SELECT COALESCE(SUM(amount), 0), MAX(payment_date)
                   FROM farmer_due_payments WHERE due_id = %s""", (due_id,))
    p_row = cur.fetchone() or (0, None)
    paid_sum = Decimal(str(p_row[0] or 0)).quantize(Decimal('0.01'))
    if paid_sum < 0:
        paid_sum = Decimal('0.00')
    if paid_sum > total_due:
        paid_sum = total_due
    last_dt = p_row[1]
    is_paid = bool(total_due > 0 and paid_sum >= total_due - Decimal('0.01'))
    cur.execute("""UPDATE farmer_dues
                   SET paid_amount = %s,
                       is_paid = %s,
                       paid_date = %s
                   WHERE id = %s""",
                (paid_sum, is_paid, last_dt if paid_sum > 0 else None, due_id))
    return float(total_due), float(paid_sum), is_paid


def _dues_filters_from(source):
    """search / date / status filters, so they survive an action (paid, delete)."""
    status = (source.get('status', 'all') or 'all').strip()
    if status not in ('all', 'pending', 'partial', 'paid'):
        status = 'all'
    return dict(farmer=source.get('farmer', '').strip(),
                from_date=source.get('from_date', '').strip(),
                to_date=source.get('to_date', '').strip(),
                status=status)


@app.route("/farmer_dues")
def farmer_dues():
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))

    cur = conn.cursor()
    try:
        ensure_farmer_dues_table(conn)

        # ---------- LIST / SEARCH / STATUS FILTER ----------
        f = _dues_filters_from(request.args)

        query = ("SELECT id, report_date, farmer_name, crop_name, total_due_amount, "
                 "COALESCE(is_paid, FALSE), paid_date, from_date, to_date, "
                 "COALESCE(paid_amount, 0) "
                 "FROM farmer_dues WHERE 1=1")
        params = []
        if f['farmer']:
            query += " AND LOWER(farmer_name) = LOWER(%s)"
            params.append(f['farmer'])
        if f['from_date']:
            query += " AND report_date >= %s"; params.append(f['from_date'])
        if f['to_date']:
            query += " AND report_date <= %s"; params.append(f['to_date'])
        if f['status'] == 'paid':
            query += " AND COALESCE(is_paid, FALSE) = TRUE"
        elif f['status'] == 'partial':
            query += " AND COALESCE(is_paid, FALSE) = FALSE AND COALESCE(paid_amount, 0) > 0"
        elif f['status'] == 'pending':
            query += " AND COALESCE(is_paid, FALSE) = FALSE AND COALESCE(paid_amount, 0) = 0"
        query += " ORDER BY report_date DESC, id DESC"
        cur.execute(query, params)

        dues_list = []
        due_ids = []
        total_amount = paid_amount = pending_amount = 0.0
        for row in cur.fetchall():
            amt = float(row[4] or 0)
            is_paid = bool(row[5])
            paid_amt = float(row[9] or 0)
            if is_paid and paid_amt <= 0:
                paid_amt = amt
            paid_amt = min(amt, max(0.0, paid_amt))
            balance_amt = max(0.0, round(amt - paid_amt, 2))
            status_key = 'paid' if is_paid or balance_amt <= 0.005 else ('partial' if paid_amt > 0 else 'pending')
            due_ids.append(row[0])
            dues_list.append({
                'id': row[0], 'report_date': row[1],
                'farmer_name': row[2], 'crop_name': row[3],
                'total_due_amount': amt,
                'paid_amount': round(paid_amt, 2),
                'balance_amount': balance_amt,
                'status_key': status_key,
                'is_paid': is_paid, 'paid_date': row[6],
                'from_date': row[7], 'to_date': row[8],
                'payments': [],
            })
            total_amount += amt
            paid_amount += paid_amt
            pending_amount += balance_amt

        if due_ids:
            cur.execute("""SELECT id, due_id, payment_date, amount, COALESCE(note, '')
                           FROM farmer_due_payments
                           WHERE due_id = ANY(%s)
                           ORDER BY payment_date ASC, id ASC""", (due_ids,))
            by_due = {}
            for p in cur.fetchall():
                by_due.setdefault(p[1], []).append({
                    'id': p[0],
                    'payment_date': p[2],
                    'amount': float(p[3] or 0),
                    'note': p[4],
                })
            for d in dues_list:
                d['payments'] = by_due.get(d['id'], [])

        return render_template("farmer_dues.html",
                               dues=dues_list,
                               selected_farmer=f['farmer'],
                               from_date=f['from_date'], to_date=f['to_date'],
                               status=f['status'],
                               total_amount=round(total_amount, 2),
                               paid_amount=round(paid_amount, 2),
                               pending_amount=round(pending_amount, 2),
                               farmers=get_farmers_from_database(),
                               crops=get_crops_from_database(),
                               today=date_cls.today().isoformat())
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for('home'))
    finally:
        try: cur.close()
        except Exception: pass
        conn.close()


@app.route("/farmer_dues/<int:due_id>/status", methods=["POST"])
def farmer_due_status(due_id):
    """Record a full or partial payment, or reset a due back to pending."""
    action = request.form.get('action', '')
    filters = _dues_filters_from(request.form)
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('farmer_dues', **filters))
    cur = conn.cursor()
    try:
        ensure_farmer_dues_table(conn)
        if action in ('paid', 'pay'):
            paid_date = request.form.get('paid_date', '').strip() or date_cls.today().isoformat()
            cur.execute("""SELECT total_due_amount, COALESCE(paid_amount, 0)
                           FROM farmer_dues WHERE id = %s""", (due_id,))
            d_row = cur.fetchone()
            if not d_row:
                conn.rollback()
                flash("Record not found.", "error")
                return redirect(url_for('farmer_dues', **filters))
            total_due = Decimal(str(d_row[0] or 0)).quantize(Decimal('0.01'))
            already_paid = Decimal(str(d_row[1] or 0)).quantize(Decimal('0.01'))
            remaining = max(Decimal('0.00'), total_due - already_paid)
            if remaining <= 0:
                flash("This due is already fully paid.", "info")
                return redirect(url_for('farmer_dues', **filters))

            raw_amt = (request.form.get('payment_amount') or '').strip()
            if raw_amt:
                try:
                    pay_amt = Decimal(raw_amt).quantize(Decimal('0.01'))
                except (InvalidOperation, ValueError):
                    flash("Invalid payment amount.", "error")
                    return redirect(url_for('farmer_dues', **filters))
            else:
                pay_amt = remaining

            if pay_amt <= 0:
                flash("Payment amount must be greater than zero.", "error")
                return redirect(url_for('farmer_dues', **filters))
            if pay_amt > remaining:
                pay_amt = remaining

            note_txt = 'Partial payment' if pay_amt < remaining else ('Final payment' if already_paid > 0 else 'Full payment')
            cur.execute("""INSERT INTO farmer_due_payments (due_id, payment_date, amount, note)
                           VALUES (%s, %s, %s, %s)""",
                        (due_id, paid_date, pay_amt, note_txt))
            res = _sync_farmer_due_totals(cur, due_id)
            conn.commit()
            _, new_paid, now_full = res
            new_bal = max(0.0, float(total_due) - new_paid)
            if now_full:
                flash(f"✅ Payment of Rs. {float(pay_amt):,.2f} recorded. Due is now fully PAID.", "success")
            else:
                flash(f"✅ Partial payment of Rs. {float(pay_amt):,.2f} recorded. Remaining balance: Rs. {new_bal:,.2f}.", "success")
        elif action == 'unpaid':
            cur.execute("DELETE FROM farmer_due_payments WHERE due_id = %s", (due_id,))
            cur.execute("UPDATE farmer_dues SET is_paid = FALSE, paid_amount = 0, paid_date = NULL WHERE id = %s",
                        (due_id,))
            if cur.rowcount == 0:
                conn.rollback()
                flash("Record not found.", "error")
            else:
                conn.commit()
                flash("↩️ Payments cleared and marked as PENDING again.", "success")
        else:
            flash("Unknown action.", "error")
            return redirect(url_for('farmer_dues', **filters))
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
    finally:
        cur.close(); conn.close()
    return redirect(url_for('farmer_dues', **filters))


@app.route("/farmer_dues/payment/<int:payment_id>/delete", methods=["POST"])
def delete_farmer_due_payment(payment_id):
    """Remove one partial/full payment entry and recalculate the parent due balance."""
    filters = _dues_filters_from(request.form)
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('farmer_dues', **filters))
    cur = conn.cursor()
    try:
        ensure_farmer_dues_table(conn)
        cur.execute("SELECT due_id FROM farmer_due_payments WHERE id = %s", (payment_id,))
        row = cur.fetchone()
        if not row:
            conn.rollback()
            flash("Payment entry not found.", "error")
        else:
            due_id = row[0]
            cur.execute("DELETE FROM farmer_due_payments WHERE id = %s", (payment_id,))
            _sync_farmer_due_totals(cur, due_id)
            conn.commit()
            flash("↩️ Payment entry removed and balance updated.", "success")
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        flash(f"Error: {str(e)}", "error")
    finally:
        cur.close(); conn.close()
    return redirect(url_for('farmer_dues', **filters))


@app.route("/delete_farmer_due/<int:id>", methods=["POST"])
def delete_farmer_due(id):
    conn = get_db_connection()
    if not conn:
        flash("Database connection failed", "error")
        return redirect(url_for('farmer_dues'))

    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM farmer_dues WHERE id = %s", (id,))
        conn.commit()
        flash("🗑️ Record deleted successfully.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error deleting record: {str(e)}", "error")
    finally:
        cur.close()
        conn.close()

    # keep the user's current search / date / status filter after deleting
    return redirect(url_for('farmer_dues', **_dues_filters_from(request.form)))

# ================================================
# PROFIT & LOSS
#   Income   : crop sales + daily tractor income + sugarcane sales + sugarcane transport + farmer dues
#   Expenses : purchases (fertilizer, medicine, weedicide, diesel), labour,
#              other expenses, sugarcane transport (t_amount) + harvesting (h_amount)
#   (the *_uses tables are NOT counted - they are what farmers are charged,
#    counting them as well would count the same cost twice; farmer_dues captures
#    the sharecropper's recoverable share as Income)
# Add or remove lines in the two lists inside calc_profit_loss() to change the rules.
# ================================================
def _sum(cur, table, date_col, amt_col, from_date, to_date):
    """Total of one column in a date range. Returns 0 if the table/column is missing."""
    sql = f"SELECT COALESCE(SUM({amt_col}), 0) FROM {table} WHERE 1=1"
    params = []
    if from_date:
        sql += f" AND {date_col} >= %s"; params.append(from_date)
    if to_date:
        sql += f" AND {date_col} <= %s"; params.append(to_date)
    try:
        cur.execute(sql, params)
        return float(cur.fetchone()[0] or 0)
    except Exception as e:
        cur.connection.rollback()
        logger.error(f"_sum({table}.{amt_col}) error: {e}")
        return 0.0


def _farmer_dues_totals(cur, from_date, to_date, dues_mode='all'):
    """Compute Farmer Dues income and Sundry Debtors roll-forward for [from_date, to_date].
    Returns dict with:
      - active_income: cash collected if dues_mode='paid', else collected_total + closing_pending
      - opening_pending: unpaid prior-FY dues carried forward as of from_date
      - new_dues: dues generated in [from_date, to_date]
      - collected_total / collected_prior / collected_current: cash collected in [from_date, to_date]
      - closing_pending: balance unpaid as of to_date carried forward to next FY
    """
    zero = {
        'active_income': 0.0,
        'opening_pending': 0.0,
        'new_dues': 0.0,
        'collected_total': 0.0,
        'collected_prior': 0.0,
        'collected_current': 0.0,
        'closing_pending': 0.0,
    }
    try:
        # 1) Opening balance carried forward from before from_date
        opening_pending = 0.0
        if from_date:
            cur.execute("SELECT COALESCE(SUM(total_due_amount), 0) FROM farmer_dues WHERE report_date < %s", (from_date,))
            prior_billed = float((cur.fetchone() or (0,))[0] or 0)
            cur.execute("""SELECT COALESCE(SUM(p.amount), 0)
                           FROM farmer_due_payments p
                           JOIN farmer_dues d ON d.id = p.due_id
                           WHERE d.report_date < %s AND p.payment_date < %s""", (from_date, from_date))
            prior_paid = float((cur.fetchone() or (0,))[0] or 0)
            opening_pending = max(0.0, round(prior_billed - prior_paid, 2))

        # 2) New dues billed within [from_date, to_date]
        sql_new = "SELECT COALESCE(SUM(total_due_amount), 0) FROM farmer_dues WHERE 1=1"
        new_params = []
        if from_date:
            sql_new += " AND report_date >= %s"; new_params.append(from_date)
        if to_date:
            sql_new += " AND report_date <= %s"; new_params.append(to_date)
        cur.execute(sql_new, new_params)
        new_dues = float((cur.fetchone() or (0,))[0] or 0)

        # 3) Payments actually received within [from_date, to_date] (split between prior FY vs current FY)
        sql_col = (
            "SELECT COALESCE(SUM(p.amount), 0), "
            + ("COALESCE(SUM(CASE WHEN d.report_date < %s THEN p.amount ELSE 0 END), 0) "
               if from_date else "0 ")
            + "FROM farmer_due_payments p "
            "JOIN farmer_dues d ON d.id = p.due_id WHERE 1=1"
        )
        col_params = [from_date] if from_date else []
        if from_date:
            sql_col += " AND p.payment_date >= %s"; col_params.append(from_date)
        if to_date:
            sql_col += " AND p.payment_date <= %s"; col_params.append(to_date)
        cur.execute(sql_col, col_params)
        c_row = cur.fetchone() or (0, 0)
        collected_total = float(c_row[0] or 0)
        collected_prior = float(c_row[1] or 0)
        collected_current = max(0.0, round(collected_total - collected_prior, 2))

        # 4) Closing balance carried forward to next Financial Year
        closing_pending = max(0.0, round(opening_pending + new_dues - collected_total, 2))

        active_income = collected_total if dues_mode == 'paid' else round(collected_total + closing_pending, 2)
        return {
            'active_income': round(active_income, 2),
            'opening_pending': opening_pending,
            'new_dues': round(new_dues, 2),
            'collected_total': round(collected_total, 2),
            'collected_prior': round(collected_prior, 2),
            'collected_current': collected_current,
            'closing_pending': closing_pending,
        }
    except Exception as e:
        cur.connection.rollback()
        logger.error(f"_farmer_dues_totals error: {e}")
        return zero


def _daily_tractor_dues_totals(cur, from_date, to_date, dues_mode='all'):
    """Compute Daily Tractor Farmer Dues income and carry-forward for [from_date, to_date].
    Mirrors _farmer_dues_totals:
      - opening_pending: unpaid daily_tractor balance carried forward before from_date
      - new_dues: total tractor amount billed in [from_date, to_date]
      - collected_total: advances on s_date + payment_transactions received in [from_date, to_date]
      - collected_prior / collected_current: collections applied to prior-FY vs current-FY jobs
      - closing_pending: remaining unpaid tractor dues as of to_date carried forward to next FY
    """
    zero = {
        'active_income': 0.0,
        'opening_pending': 0.0,
        'new_dues': 0.0,
        'collected_total': 0.0,
        'collected_prior': 0.0,
        'collected_current': 0.0,
        'closing_pending': 0.0,
    }
    try:
        has_pt = True
        try:
            cur.execute("SELECT 1 FROM payment_transactions LIMIT 1")
        except Exception:
            cur.connection.rollback()
            has_pt = False

        not_exists_pt = " AND NOT EXISTS (SELECT 1 FROM payment_transactions pt WHERE pt.sl_no = dt.sl_no)" if has_pt else ""
        legacy_bal_expr = (
            "COALESCE(dt.balance_amount, "
            "CASE WHEN COALESCE(dt.amount, 0) > COALESCE(dt.advance_amount, 0) "
            "THEN COALESCE(dt.amount, 0) - COALESCE(dt.advance_amount, 0) ELSE 0 END)"
        )

        # 1) Opening balance carried forward from before from_date
        opening_pending = 0.0
        if from_date:
            cur.execute(
                "SELECT COALESCE(SUM(amount), 0), COALESCE(SUM(advance_amount), 0) "
                "FROM daily_tractor WHERE s_date < %s",
                (from_date,),
            )
            p_row = cur.fetchone() or (0, 0)
            prior_billed = float(p_row[0] or 0)
            prior_advances = float(p_row[1] or 0)

            prior_tx_paid = 0.0
            if has_pt:
                cur.execute(
                    """SELECT COALESCE(SUM(pt.amount), 0)
                       FROM payment_transactions pt
                       JOIN daily_tractor dt ON dt.sl_no = pt.sl_no
                       WHERE dt.s_date < %s AND pt.payment_date::date < %s""",
                    (from_date, from_date),
                )
                prior_tx_paid = float((cur.fetchone() or (0,))[0] or 0)

            prior_legacy_paid = 0.0
            try:
                cur.execute(
                    f"""SELECT COALESCE(SUM({legacy_bal_expr}), 0)
                        FROM daily_tractor dt
                        WHERE dt.s_date < %s
                          AND COALESCE(dt.paid, FALSE) = TRUE
                          AND COALESCE(dt.payment_verified_at::date, dt.s_date) < %s{not_exists_pt}""",
                    (from_date, from_date),
                )
                prior_legacy_paid = float((cur.fetchone() or (0,))[0] or 0)
            except Exception:
                cur.connection.rollback()
                cur.execute(
                    f"""SELECT COALESCE(SUM({legacy_bal_expr}), 0)
                        FROM daily_tractor dt
                        WHERE dt.s_date < %s
                          AND COALESCE(dt.paid, FALSE) = TRUE{not_exists_pt}""",
                    (from_date,),
                )
                prior_legacy_paid = float((cur.fetchone() or (0,))[0] or 0)

            opening_pending = max(0.0, round(prior_billed - prior_advances - prior_tx_paid - prior_legacy_paid, 2))

        # 2) New tractor jobs billed & upfront advances within [from_date, to_date]
        sql_new = "SELECT COALESCE(SUM(amount), 0), COALESCE(SUM(advance_amount), 0) FROM daily_tractor WHERE 1=1"
        new_params = []
        if from_date:
            sql_new += " AND s_date >= %s"; new_params.append(from_date)
        if to_date:
            sql_new += " AND s_date <= %s"; new_params.append(to_date)
        cur.execute(sql_new, new_params)
        n_row = cur.fetchone() or (0, 0)
        new_billed = float(n_row[0] or 0)
        new_advances = float(n_row[1] or 0)

        # 3) Payments received within [from_date, to_date]
        tx_total = 0.0
        tx_prior = 0.0
        if has_pt:
            sql_tx = (
                "SELECT COALESCE(SUM(pt.amount), 0), "
                + ("COALESCE(SUM(CASE WHEN dt.s_date < %s THEN pt.amount ELSE 0 END), 0) " if from_date else "0 ")
                + "FROM payment_transactions pt JOIN daily_tractor dt ON dt.sl_no = pt.sl_no WHERE 1=1"
            )
            tx_params = [from_date] if from_date else []
            if from_date:
                sql_tx += " AND pt.payment_date::date >= %s"; tx_params.append(from_date)
            if to_date:
                sql_tx += " AND pt.payment_date::date <= %s"; tx_params.append(to_date)
            cur.execute(sql_tx, tx_params)
            t_row = cur.fetchone() or (0, 0)
            tx_total = float(t_row[0] or 0)
            tx_prior = float(t_row[1] or 0)

        legacy_total = 0.0
        legacy_prior = 0.0
        try:
            sql_leg = (
                f"SELECT COALESCE(SUM({legacy_bal_expr}), 0), "
                + (f"COALESCE(SUM(CASE WHEN dt.s_date < %s THEN {legacy_bal_expr} ELSE 0 END), 0) " if from_date else "0 ")
                + f"FROM daily_tractor dt WHERE COALESCE(dt.paid, FALSE) = TRUE{not_exists_pt}"
            )
            leg_params = [from_date] if from_date else []
            if from_date:
                sql_leg += " AND COALESCE(dt.payment_verified_at::date, dt.s_date) >= %s"; leg_params.append(from_date)
            if to_date:
                sql_leg += " AND COALESCE(dt.payment_verified_at::date, dt.s_date) <= %s"; leg_params.append(to_date)
            cur.execute(sql_leg, leg_params)
            l_row = cur.fetchone() or (0, 0)
            legacy_total = float(l_row[0] or 0)
            legacy_prior = float(l_row[1] or 0)
        except Exception:
            cur.connection.rollback()
            sql_leg = (
                f"SELECT COALESCE(SUM({legacy_bal_expr}), 0), "
                + (f"COALESCE(SUM(CASE WHEN dt.s_date < %s THEN {legacy_bal_expr} ELSE 0 END), 0) " if from_date else "0 ")
                + f"FROM daily_tractor dt WHERE COALESCE(dt.paid, FALSE) = TRUE{not_exists_pt}"
            )
            leg_params = [from_date] if from_date else []
            if from_date:
                sql_leg += " AND dt.s_date >= %s"; leg_params.append(from_date)
            if to_date:
                sql_leg += " AND dt.s_date <= %s"; leg_params.append(to_date)
            cur.execute(sql_leg, leg_params)
            l_row = cur.fetchone() or (0, 0)
            legacy_total = float(l_row[0] or 0)
            legacy_prior = float(l_row[1] or 0)

        collected_total = round(new_advances + tx_total + legacy_total, 2)
        collected_prior = round(tx_prior + legacy_prior, 2)
        collected_current = max(0.0, round(collected_total - collected_prior, 2))

        # 4) Closing pending tractor balance carried forward to next Financial Year
        closing_pending = max(0.0, round(opening_pending + new_billed - collected_total, 2))
        active_income = collected_total if dues_mode == 'paid' else round(collected_total + closing_pending, 2)
        return {
            'active_income': round(active_income, 2),
            'opening_pending': opening_pending,
            'new_dues': round(new_billed, 2),
            'collected_total': collected_total,
            'collected_prior': collected_prior,
            'collected_current': collected_current,
            'closing_pending': closing_pending,
        }
    except Exception as e:
        cur.connection.rollback()
        logger.error(f"_daily_tractor_dues_totals error: {e}")
        return zero


def calc_profit_loss(from_date='', to_date='', dues_mode='all'):
    conn = get_db_connection()
    if not conn:
        return None
    try:
        try:
            ensure_farmer_dues_table(conn)
        except Exception:
            conn.rollback()
        cur = conn.cursor()
        S = lambda t, d, a: _sum(cur, t, d, a, from_date, to_date)
        dues_info = _farmer_dues_totals(cur, from_date, to_date, dues_mode=dues_mode)
        tractor_info = _daily_tractor_dues_totals(cur, from_date, to_date, dues_mode=dues_mode)

        income = [
            ("Crop sales",                                  S('sold_crop', 'idate', 'amount')),
            ("Daily tractor dues collected (Paid)",         tractor_info['collected_total']),
        ]
        if dues_mode != 'paid':
            income.append(("Daily tractor dues pending (Receivable c/f)", tractor_info['closing_pending']))
        income.extend([
            ("Sugarcane sales",                             S('sugarcane_n', 's_date', 'amount')),
            ("Sugarcane transport amount",                  S('sugarcane_transport', 'i_date', 'COALESCE(amount, wet * transport_charge)')),
            ("Farmer dues collected (Paid)",                dues_info['collected_total']),
        ])
        if dues_mode != 'paid':
            income.append(("Farmer dues pending (Receivable c/f)", dues_info['closing_pending']))
        expenses = [
            ("Fertilizer purchase",          S('fertilizer_purchase', 'i_date', 'amount')),
            ("Medicine purchase",            S('medicine_purchase', 'p_date', 'amount')),
            ("Weedicide purchase",           S('weedicide_purchase', 'p_date', 'amount')),
            ("Diesel",                       S('diesel_purchase', 'purchase_date', 'amount')),
            ("Labour payments",              S('labour_payment', 'i_date', 'amount')),
            ("Other expenses",               S('expenses', 'idate', 'amount')),
            ("Sugarcane transport (t_amount)",  S('sugarcane_n', 's_date', 't_amount')),
            ("Sugarcane harvesting (h_amount)", S('sugarcane_n', 's_date', 'h_amount')),
        ]
        cur.close()

        total_income = sum(v for _, v in income)
        total_expense = sum(v for _, v in expenses)
        profit = total_income - total_expense
        total_dues_pending = round(dues_info['closing_pending'] + tractor_info['closing_pending'], 2)
        return {
            'income': income, 'expenses': expenses,
            'total_income': total_income, 'total_expense': total_expense,
            'profit': profit,
            'margin': (profit / total_income * 100) if total_income else 0.0,
            'farmer_dues_total': dues_info['new_dues'],
            'farmer_dues_paid': dues_info['collected_total'],
            'farmer_dues_pending': dues_info['closing_pending'],
            'farmer_dues_opening': dues_info['opening_pending'],
            'farmer_dues_collected_prior': dues_info['collected_prior'],
            'farmer_dues_collected_current': dues_info['collected_current'],
            'tractor_dues_total': tractor_info['new_dues'],
            'tractor_dues_paid': tractor_info['collected_total'],
            'tractor_dues_pending': tractor_info['closing_pending'],
            'tractor_dues_opening': tractor_info['opening_pending'],
            'tractor_dues_collected_prior': tractor_info['collected_prior'],
            'tractor_dues_collected_current': tractor_info['collected_current'],
            'total_dues_pending': total_dues_pending,
        }
    finally:
        conn.close()


def _fmt_dmy(iso_str):
    d = _parse_iso_date(iso_str)
    return d.strftime('%d-%m-%Y') if d else (iso_str or '')


def _build_ca_statement_meta(from_date, to_date, selected_fy, fy_type, data):
    total_income = float(data.get('total_income') or 0)
    total_expense = float(data.get('total_expense') or 0)
    profit = float(data.get('profit') or 0)
    grand_total = max(total_income, total_expense)

    fy_short = ''
    ay_short = ''
    as_on_label = ''
    if str(selected_fy or '').isdigit():
        sy = int(selected_fy)
        fy_short = f"{sy}-{str(sy + 1)[-2:]}"
        ay_short = f"{sy + 1}-{str(sy + 2)[-2:]}"
    elif from_date and to_date:
        fd = _parse_iso_date(from_date)
        td = _parse_iso_date(to_date)
        if fd and td and fd.year < td.year:
            fy_short = f"{fd.year}-{str(td.year)[-2:]}"
            ay_short = f"{fd.year + 1}-{str(td.year + 1)[-2:]}"

    td_parsed = _parse_iso_date(to_date)
    if td_parsed:
        as_on_label = td_parsed.strftime('%d %B %Y')
    elif from_date:
        as_on_label = f"From {_fmt_dmy(from_date)}"
    else:
        as_on_label = "All Records"

    if from_date and to_date:
        period_display = f"{_fmt_dmy(from_date)} to {_fmt_dmy(to_date)}"
    elif from_date:
        period_display = f"From {_fmt_dmy(from_date)}"
    elif to_date:
        period_display = f"Up to {_fmt_dmy(to_date)}"
    else:
        period_display = "All Time (All Records)"

    dr_rows = [{'label': f"To {name}", 'raw_name': name, 'amount': float(val or 0), 'is_net': False}
               for name, val in data.get('expenses', [])]
    cr_rows = [{'label': f"By {name}", 'raw_name': name, 'amount': float(val or 0), 'is_net': False}
               for name, val in data.get('income', [])]

    if profit >= 0:
        dr_rows.append({'label': 'To Net Profit transferred to Capital A/c', 'raw_name': 'Net Profit', 'amount': profit, 'is_net': True, 'net_kind': 'profit'})
    else:
        cr_rows.append({'label': 'By Net Loss transferred to Capital A/c', 'raw_name': 'Net Loss', 'amount': abs(profit), 'is_net': True, 'net_kind': 'loss'})

    return {
        'fy_short': fy_short,
        'ay_short': ay_short if fy_type == 'standard' else '',
        'as_on_label': as_on_label,
        'period_display': period_display,
        'grand_total': grand_total,
        'dr_rows': dr_rows,
        'cr_rows': cr_rows,
    }


def _resolve_profit_loss_context(args):
    from_date = args.get('from_date', '').strip()
    to_date = args.get('to_date', '').strip()
    selected_fy = args.get('fy', '').strip()
    fy_type = (args.get('fy_type') or 'agri').strip().lower()
    if fy_type not in ('agri', 'standard'):
        fy_type = 'agri'
    dues_mode = (args.get('dues_mode') or 'all').strip().lower()
    if dues_mode not in ('all', 'paid'):
        dues_mode = 'all'

    raw_view = (args.get('view') or '').strip().lower()
    if raw_view in ('ca', 'simple'):
        report_view = raw_view
    else:
        report_view = 'ca' if fy_type == 'standard' else 'simple'

    base_cfg = get_fy_settings()
    agri_cfg = dict(
        base_cfg,
        agri_start_month=6,
        agri_start_day=1,
        agri_end_month=5,
        agri_end_day=31,
        agri_end_next_year=True,
    )
    _format_fy_rule_labels(agri_cfg)
    standard_cfg = dict(
        base_cfg,
        agri_start_month=4,
        agri_start_day=1,
        agri_end_month=3,
        agri_end_day=31,
        agri_end_next_year=True,
    )
    _format_fy_rule_labels(standard_cfg)

    active_cfg = standard_cfg if fy_type == 'standard' else agri_cfg
    allow_auto = ('fy' not in args and 'from_date' not in args and 'to_date' not in args)
    from_date, to_date, selected_fy = resolve_fy_state(
        'agri', from_date, to_date, selected_fy, allow_auto=allow_auto, settings=active_cfg
    )

    pl_fy_options_agri = fy_options('agri', settings=agri_cfg)
    pl_fy_options_standard = fy_options('agri', settings=standard_cfg)
    pl_current_agri = fy_summary('agri', settings=agri_cfg)
    pl_current_standard = fy_summary('agri', settings=standard_cfg)

    data = calc_profit_loss(from_date, to_date, dues_mode=dues_mode)
    if data is None:
        return None

    ca_meta = _build_ca_statement_meta(from_date, to_date, selected_fy, fy_type, data)
    return {
        **data,
        'from_date': from_date,
        'to_date': to_date,
        'selected_fy': selected_fy,
        'fy_type': fy_type,
        'dues_mode': dues_mode,
        'report_view': report_view,
        'ca_meta': ca_meta,
        'pl_fy_options': pl_fy_options_standard if fy_type == 'standard' else pl_fy_options_agri,
        'pl_fy_label': active_cfg.get('agri_label', '1 Jun - 31 May'),
        'pl_fy_options_agri': pl_fy_options_agri,
        'pl_fy_options_standard': pl_fy_options_standard,
        'pl_current_agri': pl_current_agri,
        'pl_current_standard': pl_current_standard,
    }


@app.route("/profit_loss")
def profit_loss():
    ctx = _resolve_profit_loss_context(request.args)
    if ctx is None:
        flash("Database connection failed", "error")
        return redirect(url_for('home'))
    return render_template("profit_loss.html", **ctx)


def _build_profit_loss_pdf_reportlab(ctx, ca, basis_txt, print_dt):
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        topMargin=10*mm, bottomMargin=10*mm, leftMargin=10*mm, rightMargin=10*mm
    )
    styles = getSampleStyleSheet()
    base_font = HINDI_FONT
    bold_font = HINDI_BOLD_FONT

    def _esc(v):
        s = str(v) if v is not None else ''
        return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    def _amt(v):
        return f"{float(v or 0):,.2f}"

    c_title = ParagraphStyle('PLFirm', parent=styles['Normal'], fontName=bold_font, fontSize=14, alignment=1, leading=17, textColor=colors.HexColor('#111827'))
    c_sub = ParagraphStyle('PLSub', parent=styles['Normal'], fontName=bold_font, fontSize=11, alignment=1, leading=14, textColor=colors.HexColor('#111827'))
    c_per = ParagraphStyle('PLPer', parent=styles['Normal'], fontName=base_font, fontSize=9.5, alignment=1, leading=12, textColor=colors.HexColor('#374151'))
    cell_st = ParagraphStyle('PLCell', parent=styles['Normal'], fontName=base_font, fontSize=8.5, leading=10.5, textColor=colors.HexColor('#111827'))
    cell_b = ParagraphStyle('PLCellB', parent=styles['Normal'], fontName=bold_font, fontSize=8.5, leading=10.5, textColor=colors.HexColor('#111827'))
    sched_st = ParagraphStyle('PLSched', parent=styles['Normal'], fontName=base_font, fontSize=8, leading=10.5, textColor=colors.HexColor('#1f2937'))

    elems = [
        Paragraph("AGRILEDGER - AGRICULTURE OPERATIONS", c_title),
        Paragraph("<u>PROFIT &amp; LOSS ACCOUNT</u>", c_sub),
        Paragraph(f"For the Period Ended {_esc(ca['as_on_label'])} ({_esc(ca['period_display'])})", c_per),
        Spacer(1, 3*mm),
    ]

    fy_txt = f"Financial Year: <b>{_esc(ca['fy_short'])}</b>" if ca['fy_short'] else "Period Statement"
    if ca.get('ay_short'):
        fy_txt += f" &nbsp;|&nbsp; Assessment Year: <b>{_esc(ca['ay_short'])}</b>"
    meta_tbl = Table(
        [[Paragraph(fy_txt, cell_st), Paragraph(f"Farmer Dues Basis: <b>{_esc(basis_txt)}</b>", ParagraphStyle('PLMetaR', parent=cell_st, alignment=2))]],
        colWidths=[doc.width * 0.48, doc.width * 0.52]
    )
    meta_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#cbd5e1')),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elems.append(meta_tbl)
    elems.append(Spacer(1, 2.5*mm))

    dr_rows = ca['dr_rows']
    cr_rows = ca['cr_rows']
    max_rows = max(len(dr_rows), len(cr_rows))
    t_data = [["Dr. Particulars (Expenditure)", "Amount (Rs.)", "Cr. Particulars (Income / Receipts)", "Amount (Rs.)"]]
    t_styles = [
        ('FONTNAME', (0, 0), (-1, 0), bold_font),
        ('FONTNAME', (0, 1), (-1, -2), base_font),
        ('FONTNAME', (0, -1), (-1, -1), bold_font),
        ('FONTSIZE', (0, 0), (-1, -1), 8.5),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e5e7eb')),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f3f4f6')),
        ('BOX', (0, 0), (-1, -1), 1.2, colors.HexColor('#111827')),
        ('LINEAFTER', (1, 0), (1, -1), 1.5, colors.HexColor('#111827')),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, colors.HexColor('#374151')),
        ('LINEABOVE', (0, -1), (-1, -1), 1.2, colors.HexColor('#111827')),
        ('INNERGRID', (0, 1), (-1, -2), 0.4, colors.HexColor('#d1d5db')),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('ALIGN', (3, 0), (3, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]
    for idx in range(max_rows):
        dr = dr_rows[idx] if idx < len(dr_rows) else None
        cr = cr_rows[idx] if idx < len(cr_rows) else None
        r_idx = idx + 1
        d_lbl = Paragraph(_esc(dr['label']), cell_b if (dr and dr.get('is_net')) else cell_st) if dr else ""
        d_amt = _amt(dr['amount']) if dr else ""
        c_lbl = Paragraph(_esc(cr['label']), cell_b if (cr and cr.get('is_net')) else cell_st) if cr else ""
        c_amt = _amt(cr['amount']) if cr else ""
        t_data.append([d_lbl, d_amt, c_lbl, c_amt])
        if dr and dr.get('is_net'):
            t_styles.extend([
                ('BACKGROUND', (0, r_idx), (1, r_idx), colors.HexColor('#f0fdf4')),
                ('TEXTCOLOR', (1, r_idx), (1, r_idx), colors.HexColor('#14532d')),
                ('FONTNAME', (1, r_idx), (1, r_idx), bold_font),
            ])
        if cr and cr.get('is_net'):
            t_styles.extend([
                ('BACKGROUND', (2, r_idx), (3, r_idx), colors.HexColor('#fef2f2')),
                ('TEXTCOLOR', (3, r_idx), (3, r_idx), colors.HexColor('#991b1b')),
                ('FONTNAME', (3, r_idx), (3, r_idx), bold_font),
            ])
    t_data.append(["Total (Dr.)", f"Rs. {_amt(ca['grand_total'])}", "Total (Cr.)", f"Rs. {_amt(ca['grand_total'])}"])
    t_tbl = Table(t_data, colWidths=[doc.width*0.33, doc.width*0.17, doc.width*0.33, doc.width*0.17], repeatRows=1)
    t_tbl.setStyle(TableStyle(t_styles))
    elems.append(t_tbl)
    elems.append(Spacer(1, 3.5*mm))

    profit_val = float(ctx['profit'] or 0)
    net_label = "NET PROFIT" if profit_val >= 0 else "NET LOSS"
    strip_tbl = Table(
        [[
            Paragraph(f"<b>TOTAL RECEIPTS (CR.)</b><br/>Rs. {_amt(ctx['total_income'])}", cell_st),
            Paragraph(f"<b>TOTAL EXPENDITURE (DR.)</b><br/>Rs. {_amt(ctx['total_expense'])}", cell_st),
            Paragraph(f"<b>{net_label}</b><br/><b>Rs. {_amt(abs(profit_val))}</b>", cell_b),
            Paragraph(f"<b>NET MARGIN</b><br/>{float(ctx['margin'] or 0):,.1f}%", cell_st),
        ]],
        colWidths=[doc.width * 0.25] * 4
    )
    strip_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f9fafb')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#cbd5e1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cbd5e1')),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    elems.append(strip_tbl)
    elems.append(Spacer(1, 3.5*mm))

    sched_text = (
        f"<b>Schedule - Farmer Dues &amp; Daily Tractor Dues (Sundry Debtors Roll-Forward)</b><br/>"
        f"<b>Farmer Dues (Crop):</b> Opening: Rs. {_amt(ctx.get('farmer_dues_opening', 0))} | "
        f"+ New Billed: Rs. {_amt(ctx['farmer_dues_total'])} | "
        f"- Collected: Rs. {_amt(ctx['farmer_dues_paid'])} | "
        f"= Closing Pending (c/f): <b>Rs. {_amt(ctx['farmer_dues_pending'])}</b><br/>"
        f"<b>Daily Tractor Dues:</b> Opening: Rs. {_amt(ctx.get('tractor_dues_opening', 0))} | "
        f"+ New Billed: Rs. {_amt(ctx.get('tractor_dues_total', 0))} | "
        f"- Collected: Rs. {_amt(ctx.get('tractor_dues_paid', 0))} | "
        f"= Closing Pending (c/f): <b>Rs. {_amt(ctx.get('tractor_dues_pending', 0))}</b>"
    )
    sched_tbl = Table([[Paragraph(sched_text, sched_st)]], colWidths=[doc.width])
    sched_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#fcfcfd')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#cbd5e1')),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    elems.append(sched_tbl)
    elems.append(Spacer(1, 8*mm))

    sign_tbl = Table(
        [[
            Paragraph(f"Generated: {_esc(print_dt)}<br/><br/><b>Prepared By (Books of Account)</b>", ParagraphStyle('PLSigL', parent=sched_st, alignment=1)),
            Paragraph("For AgriLedger Operations<br/><br/><b>Proprietor / Authorised Signatory</b>", ParagraphStyle('PLSigR', parent=sched_st, alignment=1)),
        ]],
        colWidths=[doc.width * 0.5, doc.width * 0.5]
    )
    elems.append(sign_tbl)

    doc.build(elems)
    buf.seek(0)
    return buf.getvalue()


@app.route("/download-profit-loss-pdf")
def download_profit_loss_pdf():
    open_inline = request.args.get('inline', '').strip() == '1'
    try:
        ctx = _resolve_profit_loss_context(request.args)
        if ctx is None:
            flash("Database connection failed", "error")
            return redirect(url_for('profit_loss'))

        ca = ctx['ca_meta']
        dr_rows = ca['dr_rows']
        cr_rows = ca['cr_rows']
        max_rows = max(len(dr_rows), len(cr_rows))

        def _esc(v):
            s = str(v) if v is not None else ''
            return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        def _amt(v):
            return f"{float(v or 0):,.2f}"

        basis_txt = "Collected + Pending Receivable c/f" if ctx['dues_mode'] != 'paid' else "Receipt / Cash Basis (Paid Dues Only)"
        print_dt = datetime.now().strftime('%d-%m-%Y %I:%M %p')

        pdf_bytes = None
        if PLAYWRIGHT_AVAILABLE:
            t_rows_html = []
            for idx in range(max_rows):
                dr = dr_rows[idx] if idx < len(dr_rows) else None
                cr = cr_rows[idx] if idx < len(cr_rows) else None

                if dr:
                    dr_cls = ' class="net-profit"' if dr.get('is_net') else ''
                    dr_sub = ''
                    if not dr.get('is_net'):
                        rn = dr.get('raw_name', '').lower()
                        if 't_amount' in rn:
                            dr_sub = '<div class="sub">sugarcane_n.t_amount</div>'
                        elif 'h_amount' in rn:
                            dr_sub = '<div class="sub">sugarcane_n.h_amount</div>'
                    dr_cells = f'<td{dr_cls}>{_esc(dr["label"])}{dr_sub}</td><td class="num{" net-profit" if dr.get("is_net") else ""}">{_amt(dr["amount"])}</td>'
                else:
                    dr_cells = '<td>&nbsp;</td><td class="num">&nbsp;</td>'

                if cr:
                    cr_cls = ' class="net-loss"' if cr.get('is_net') else ''
                    cr_sub = ''
                    if not cr.get('is_net'):
                        rn = cr.get('raw_name', '').lower()
                        if 'daily tractor dues collected' in rn:
                            cr_sub = (f'<div class="sub">Advances + payments received (Prior FY: Rs. {_amt(ctx.get("tractor_dues_collected_prior", 0))} '
                                      f'&middot; Current FY: Rs. {_amt(ctx.get("tractor_dues_collected_current", 0))})</div>')
                        elif 'daily tractor dues pending' in rn:
                            cr_sub = (f'<div class="sub">Opening Rs. {_amt(ctx.get("tractor_dues_opening", 0))} '
                                      f'+ New Rs. {_amt(ctx.get("tractor_dues_total", 0))} '
                                      f'&minus; Collected Rs. {_amt(ctx.get("tractor_dues_paid", 0))} '
                                      f'= Unpaid balance carried forward</div>')
                        elif 'farmer dues collected' in rn:
                            cr_sub = (f'<div class="sub">Payments received in period (Prior FY: Rs. {_amt(ctx.get("farmer_dues_collected_prior", 0))} '
                                      f'&middot; Current FY: Rs. {_amt(ctx.get("farmer_dues_collected_current", 0))})</div>')
                        elif 'farmer dues pending' in rn or 'farmer dues' in rn:
                            cr_sub = (f'<div class="sub">Opening Rs. {_amt(ctx.get("farmer_dues_opening", 0))} '
                                      f'+ New Rs. {_amt(ctx["farmer_dues_total"])} '
                                      f'&minus; Collected Rs. {_amt(ctx["farmer_dues_paid"])} '
                                      f'= Unpaid balance carried forward</div>')
                        elif 'sugarcane sales' in rn:
                            cr_sub = '<div class="sub">sugarcane_n.amount</div>'
                        elif 'transport' in rn:
                            cr_sub = '<div class="sub">sugarcane_transport.amount</div>'
                    cr_cells = f'<td{cr_cls}>{_esc(cr["label"])}{cr_sub}</td><td class="num{" net-loss" if cr.get("is_net") else ""}">{_amt(cr["amount"])}</td>'
                else:
                    cr_cells = '<td>&nbsp;</td><td class="num">&nbsp;</td>'

                t_rows_html.append(f"<tr>{dr_cells}{cr_cells}</tr>")

            fy_badge = f"Financial Year: <b>{_esc(ca['fy_short'])}</b>" if ca['fy_short'] else "Period Statement"
            ay_badge = f" &nbsp;|&nbsp; Assessment Year: <b>{_esc(ca['ay_short'])}</b>" if ca['ay_short'] else ""
            profit_val = float(ctx['profit'] or 0)
            net_label = "NET PROFIT" if profit_val >= 0 else "NET LOSS"
            net_color = "#14532d" if profit_val >= 0 else "#991b1b"

            html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
@page {{ size: A4 portrait; margin: 12mm; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: "Times New Roman", "Liberation Serif", Georgia, serif; color: #111827; font-size: 10.5pt; line-height: 1.45; }}
.ca-header {{ text-align: center; border-bottom: 2px solid #111827; padding-bottom: 10px; margin-bottom: 12px; }}
.ca-firm {{ font-size: 15pt; font-weight: 700; letter-spacing: 0.6px; text-transform: uppercase; }}
.ca-title {{ font-size: 12.5pt; font-weight: 700; margin-top: 3px; text-decoration: underline; text-underline-offset: 3px; }}
.ca-period {{ font-size: 10pt; margin-top: 4px; color: #374151; }}
.ca-meta {{ display: flex; justify-content: space-between; font-size: 9.5pt; margin-bottom: 10px; padding: 6px 10px; background: #f8fafc; border: 1px solid #cbd5e1; font-family: Arial, sans-serif; }}
.dr-cr-head {{ display: flex; justify-content: space-between; font-size: 9.5pt; font-weight: 700; margin-bottom: 4px; padding: 0 4px; }}
table.t-account {{ width: 100%; border-collapse: collapse; border: 1.5px solid #111827; font-family: Arial, sans-serif; font-size: 9.5pt; }}
table.t-account thead th {{ background: #e5e7eb; border: 1px solid #374151; padding: 7px 8px; text-align: left; font-size: 9pt; text-transform: uppercase; }}
table.t-account thead th.num {{ text-align: right; width: 112px; }}
table.t-account tbody td {{ border-left: 1px solid #9ca3af; border-right: 1px solid #9ca3af; border-bottom: 1px dotted #d1d5db; padding: 6px 8px; vertical-align: top; }}
table.t-account tbody td:nth-child(2) {{ border-right: 2px solid #111827; }}
table.t-account thead th:nth-child(2) {{ border-right: 2px solid #111827; }}
table.t-account tfoot td {{ border-top: 1.5px solid #111827; border-bottom: 3px double #111827; border-left: 1px solid #9ca3af; border-right: 1px solid #9ca3af; padding: 7px 8px; font-weight: 700; background: #f3f4f6; }}
table.t-account tfoot td:nth-child(2) {{ border-right: 2px solid #111827; }}
.num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.sub {{ font-size: 7.5pt; color: #6b7280; margin-top: 1px; }}
.net-profit {{ font-weight: 700; color: #14532d; background: #f0fdf4; }}
.net-loss {{ font-weight: 700; color: #991b1b; background: #fef2f2; }}
.summary-strip {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 14px; font-family: Arial, sans-serif; }}
.s-box {{ border: 1px solid #cbd5e1; padding: 7px 9px; background: #f9fafb; }}
.s-box .lbl {{ font-size: 7.5pt; text-transform: uppercase; color: #4b5563; font-weight: 700; }}
.s-box .val {{ font-size: 10.5pt; font-weight: 700; margin-top: 2px; }}
.schedule {{ margin-top: 14px; border: 1px solid #cbd5e1; padding: 8px 10px; font-family: Arial, sans-serif; font-size: 8.8pt; background: #fcfcfd; }}
.schedule h4 {{ font-size: 9.2pt; text-transform: uppercase; margin-bottom: 4px; border-bottom: 1px solid #e5e7eb; padding-bottom: 3px; }}
.sign-row {{ display: flex; justify-content: space-between; margin-top: 34px; padding-top: 8px; font-family: Arial, sans-serif; font-size: 9pt; }}
.sign-box {{ text-align: center; min-width: 190px; }}
.sign-line {{ border-top: 1px solid #111827; padding-top: 4px; font-weight: 700; }}
</style></head><body>
<div class="ca-header">
    <div class="ca-firm">AgriLedger &mdash; Agriculture Operations</div>
    <div class="ca-title">PROFIT &amp; LOSS ACCOUNT</div>
    <div class="ca-period">For the Period Ended {_esc(ca['as_on_label'])} ({_esc(ca['period_display'])})</div>
</div>
<div class="ca-meta">
    <span>{fy_badge}{ay_badge}</span>
    <span>Farmer Dues Basis: <b>{_esc(basis_txt)}</b></span>
</div>
<div class="dr-cr-head"><span>Dr. (Expenditure)</span><span>Cr. (Income / Receipts)</span></div>
<table class="t-account">
    <thead>
        <tr>
            <th>Particulars</th><th class="num">Amount (Rs.)</th>
            <th>Particulars</th><th class="num">Amount (Rs.)</th>
        </tr>
    </thead>
    <tbody>
        {''.join(t_rows_html)}
    </tbody>
    <tfoot>
        <tr>
            <td>Total (Dr.)</td><td class="num">Rs. {_amt(ca['grand_total'])}</td>
            <td>Total (Cr.)</td><td class="num">Rs. {_amt(ca['grand_total'])}</td>
        </tr>
    </tfoot>
</table>
<div class="summary-strip">
    <div class="s-box"><div class="lbl">Total Receipts (Cr.)</div><div class="val">Rs. {_amt(ctx['total_income'])}</div></div>
    <div class="s-box"><div class="lbl">Total Expenditure (Dr.)</div><div class="val">Rs. {_amt(ctx['total_expense'])}</div></div>
    <div class="s-box"><div class="lbl">{net_label}</div><div class="val" style="color:{net_color}">Rs. {_amt(abs(profit_val))}</div></div>
    <div class="s-box"><div class="lbl">Net Margin</div><div class="val">{float(ctx['margin'] or 0):,.1f}%</div></div>
</div>
<div class="schedule">
    <h4>Schedule &mdash; Farmer Dues &amp; Daily Tractor Dues (Sundry Debtors Roll-Forward)</h4>
    <div><b>Farmer Dues (Crop):</b> Opening (b/f): <b>Rs. {_amt(ctx.get('farmer_dues_opening', 0))}</b> &nbsp;|&nbsp; + New Billed: <b>Rs. {_amt(ctx['farmer_dues_total'])}</b> &nbsp;|&nbsp; &minus; Collected: <b>Rs. {_amt(ctx['farmer_dues_paid'])}</b> (Prior FY: Rs. {_amt(ctx.get('farmer_dues_collected_prior', 0))}, Current: Rs. {_amt(ctx.get('farmer_dues_collected_current', 0))}) &nbsp;|&nbsp; = Closing Pending (c/f): <b>Rs. {_amt(ctx['farmer_dues_pending'])}</b></div>
    <div style="margin-top:3px;"><b>Daily Tractor Dues:</b> Opening (b/f): <b>Rs. {_amt(ctx.get('tractor_dues_opening', 0))}</b> &nbsp;|&nbsp; + New Billed: <b>Rs. {_amt(ctx.get('tractor_dues_total', 0))}</b> &nbsp;|&nbsp; &minus; Collected: <b>Rs. {_amt(ctx.get('tractor_dues_paid', 0))}</b> (Prior FY: Rs. {_amt(ctx.get('tractor_dues_collected_prior', 0))}, Current: Rs. {_amt(ctx.get('tractor_dues_collected_current', 0))}) &nbsp;|&nbsp; = Closing Pending (c/f): <b>Rs. {_amt(ctx.get('tractor_dues_pending', 0))}</b></div>
    <div style="margin-top:4px;color:#4b5563;">Note: Unpaid or partially paid Crop Farmer Dues and Daily Tractor Farmer Dues remain listed under Pending (Receivable c/f) across Financial Years until the farmer clears them. Uncheck Include Pending Farmer Dues to view Cash/Paid-only Income.</div>
</div>
<div class="sign-row">
    <div class="sign-box">
        <div style="margin-bottom:26px;color:#4b5563;">Generated: {print_dt}</div>
        <div class="sign-line">Prepared By (Books of Account)</div>
    </div>
    <div class="sign-box">
        <div style="margin-bottom:26px;color:#4b5563;">For AgriLedger Operations</div>
        <div class="sign-line">Proprietor / Authorised Signatory</div>
    </div>
</div>
</body></html>"""

            pdf_bytes = _render_html_to_pdf_via_playwright(
                html, format='A4', landscape=False,
                margin={'top': '10mm', 'bottom': '10mm', 'left': '10mm', 'right': '10mm'}
            )

        if not pdf_bytes:
            pdf_bytes = _build_profit_loss_pdf_reportlab(ctx, ca, basis_txt, print_dt)

        slug = sanitize_filename(ca['fy_short'] or 'statement')
        fname = f"CA_Profit_Loss_{slug}_{datetime.now().strftime('%Y%m%d')}.pdf"
        return send_file(
            BytesIO(pdf_bytes),
            as_attachment=not open_inline,
            download_name=fname,
            mimetype='application/pdf',
        )
    except Exception as e:
        flash(f'Error generating CA PDF: {str(e)}', 'error')
        traceback.print_exc()
        return redirect(url_for('profit_loss'))

# ================================================
# MOBILE PWA (MANIFEST, SERVICE WORKER & ICONS)
# ================================================
_PWA_ICON_CACHE = {}

def _build_pwa_png(width, height, maskable=False):
    key = (width, height, maskable)
    if key in _PWA_ICON_CACHE:
        return _PWA_ICON_CACHE[key]

    bg = (0x3F, 0x6B, 0x33, 255)
    dark_green = (0x29, 0x4A, 0x20, 255)
    cream = (0xFB, 0xF8, 0xEE, 255)
    paper = (0xEB, 0xE3, 0xCC, 255)
    rule = (0xC7, 0xBC, 0x94, 255)
    gold = (0xB9, 0x86, 0x0F, 255)

    pad = 0.19 if maskable else 0.13
    rows = []
    for y in range(height):
        ny = y / float(height)
        row = bytearray([0])
        for x in range(width):
            nx = x / float(width)
            px = bg
            lx0, lx1 = pad, 1.0 - pad
            ly0, ly1 = pad * 0.92, 1.0 - pad * 0.92
            if lx0 <= nx <= lx1 and ly0 <= ny <= ly1:
                px = cream
                cx = (nx - lx0) / (lx1 - lx0)
                cy = (ny - ly0) / (ly1 - ly0)
                if cx < 0.13:
                    px = dark_green
                elif 0.22 <= cx <= 0.88 and (
                    0.22 <= cy <= 0.255 or
                    0.37 <= cy <= 0.405 or
                    0.52 <= cy <= 0.555
                ):
                    px = rule
                sx, sy, sr = 0.62, 0.74, 0.17
                dist = ((cx - sx) ** 2 + (cy - sy) ** 2) ** 0.5
                if dist <= sr:
                    px = gold if dist >= sr - 0.032 else paper
                    if abs(cx - sx) <= 0.018 and sy - 0.09 <= cy <= sy + 0.09:
                        px = dark_green
                    elif (cx - (sx - 0.045)) ** 2 + (cy - (sy - 0.01)) ** 2 <= 0.0022:
                        px = bg
                    elif (cx - (sx + 0.045)) ** 2 + (cy - (sy - 0.035)) ** 2 <= 0.0022:
                        px = bg
                if cx < 0.025 or cx > 0.975 or cy < 0.025 or cy > 0.975:
                    px = rule
            row.extend(px)
        rows.append(bytes(row))

    raw = b"".join(rows)
    def _chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b"")
    _PWA_ICON_CACHE[key] = png
    return png


@app.route("/manifest.webmanifest")
def pwa_manifest():
    manifest = {
        "id": "/",
        "name": "Agriculture Management",
        "short_name": "AgriLedger",
        "description": "Agriculture Management portal for farm entries, bills with camera OCR, reports, and Profit & Loss.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "theme_color": "#3F6B33",
        "background_color": "#EBE3CC",
        "icons": [
            {"src": "/pwa-icon/192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/pwa-icon/512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/pwa-icon/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
        ]
    }
    resp = jsonify(manifest)
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.route("/sw.js")
def pwa_sw():
    sw_js = """const CACHE_NAME = 'agri-ledger-v2';
const STATIC_ASSETS = ['/manifest.webmanifest', '/pwa-icon/192.png', '/pwa-icon/512.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  if (event.request.mode === 'navigate') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/send_whatsapp') || url.pathname.startsWith('/tractor_whatsapp')) return;
  if (url.pathname.startsWith('/pwa-icon/') || url.pathname === '/manifest.webmanifest') {
    event.respondWith(
      caches.match(event.request).then((cached) => cached || fetch(event.request))
    );
    return;
  }
  event.respondWith(
    fetch(event.request).catch(() => caches.match(event.request))
  );
});
"""
    resp = Response(sw_js, mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/pwa-icon/<icon_name>")
def pwa_icon(icon_name):
    mapping = {
        "180.png": (180, False),
        "192.png": (192, False),
        "512.png": (512, False),
        "maskable-512.png": (512, True),
    }
    if icon_name not in mapping:
        return Response("Not found", status=404)
    size, maskable = mapping[icon_name]
    png = _build_pwa_png(size, size, maskable=maskable)
    resp = Response(png, mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


# ================================================
# HEALTH CHECK
# ================================================
@app.route("/health")
def health_check():
    payload = {
        'status': 'healthy',
        'database_connected': check_db_connection(),
        'timestamp': datetime.now().isoformat()
    }
    if session.get('user_id'):
        payload.update({
            'hindi_font': HINDI_FONT,
            'rupee_font': RUPEE_FONT,
            'playwright_available': PLAYWRIGHT_AVAILABLE,
            'qrcode_available': QRCODE_AVAILABLE,
        })
    return jsonify(payload)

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