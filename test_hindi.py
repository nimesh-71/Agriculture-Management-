import os
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

print("=" * 60)
print("PART 1: Environment check")
print("=" * 60)

try:
    from reportlab.pdfbase.ttfonts import uharfbuzz
    print(f"uharfbuzz available: {uharfbuzz is not None}")
    if uharfbuzz:
        print(f"uharfbuzz version: {uharfbuzz.__version__}")
except Exception as e:
    print(f"uharfbuzz import failed: {e}")

import reportlab
print(f"ReportLab version: {getattr(reportlab, 'Version', 'unknown')}")

try:
    import fontTools
    print(f"fontTools version: {fontTools.version}")
except Exception as e:
    print(f"fontTools import failed: {e}")

print()
print("=" * 60)
print("PART 2: Font files on disk")
print("=" * 60)

fonts = {
    'NirmalaUI': 'C:/Windows/Fonts/Nirmala.ttf',
    'NirmalaUI_alt': 'C:/Windows/Fonts/NirmalaUI.ttf',
    'Mangal': 'C:/Windows/Fonts/mangal.ttf',
    'ArialUni': 'C:/Windows/Fonts/arialuni.ttf',
}

for name, path in fonts.items():
    if os.path.exists(path):
        print(f"OK  {name}: {path} ({os.path.getsize(path):,} bytes)")
    else:
        print(f"MISSING {name}: {path}")

print()
print("=" * 60)
print("PART 3: Render test PDFs (Nirmala UI, both shaped modes)")
print("=" * 60)

test_text = "बीज उत्पादन ट्रैक्टर खाद दवाई कचरा मार थ्रेशर कुल खर्च"

test_path = 'C:/Windows/Fonts/Nirmala.ttf'
if not os.path.exists(test_path):
    test_path = 'C:/Windows/Fonts/NirmalaUI.ttf'
if not os.path.exists(test_path):
    test_path = 'C:/Windows/Fonts/mangal.ttf'

if os.path.exists(test_path):
    print(f"Using: {test_path}")

    # shaped=False
    try:
        pdfmetrics.registerFont(TTFont('TestN', test_path, shaped=False))
        c = canvas.Canvas('test_normal.pdf')
        c.setFont('TestN', 20)
        c.drawString(50, 750, test_text)
        c.save()
        print("SAVED: test_normal.pdf (shaped=False)")
    except Exception as e:
        print(f"FAILED shaped=False: {e}")

    # shaped=True
    try:
        pdfmetrics.registerFont(TTFont('TestS', test_path, shaped=True))
        c = canvas.Canvas('test_shaped.pdf')
        c.setFont('TestS', 20)
        c.drawString(50, 750, test_text)
        c.save()
        print("SAVED: test_shaped.pdf (shaped=True)")
    except Exception as e:
        print(f"FAILED shaped=True: {e}")
else:
    print("No Hindi font found at expected paths")

print()
print("=" * 60)
print("PART 4: Manual HarfBuzz shaping test (ट्रैक्टर)")
print("=" * 60)

try:
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont as FTFont

    with open(test_path, 'rb') as f:
        font_data = f.read()

    face = hb.Face(font_data)
    hb_font = hb.Font(face)

    # Build reverse cmap
    ft = FTFont(test_path, fontNumber=0, lazy=True)
    reverse = {}
    for table in ft['cmap'].tables:
        for cp, gname in table.cmap.items():
            try:
                gid = ft.getGlyphID(gname)
                reverse.setdefault(gid, cp)
            except Exception:
                pass

    short_test = "ट्रैक्टर"
    buf = hb.Buffer()
    buf.add_str(short_test)
    buf.guess_segment_properties()
    hb.shape(hb_font, buf)

    print(f"Input string : {short_test}")
    print(f"Codepoints   : {[hex(ord(c)) for c in short_test]}")
    print(f"Glyph IDs    : {[i.codepoint for i in buf.glyph_infos]}")
    print(f"Clusters     : {[i.cluster for i in buf.glyph_infos]}")

    mapped = [reverse.get(i.codepoint, 0x20) for i in buf.glyph_infos]
    print(f"Reverse cmap : {[hex(c) for c in mapped]}")
    output = ''.join(chr(c) for c in mapped)
    print(f"Output string: {output}")

    # Now write this output to a PDF and check
    pdfmetrics.registerFont(TTFont('TestM', test_path, shaped=False))
    c = canvas.Canvas('test_manual.pdf')
    c.setFont('TestM', 20)
    c.drawString(50, 750, output)
    c.save()
    print("SAVED: test_manual.pdf (pre-shaped by HarfBuzz)")

except Exception as e:
    import traceback
    print(f"Manual shaping test failed: {e}")
    traceback.print_exc()

print()
print("=" * 60)
print("DONE - now open: test_normal.pdf, test_shaped.pdf, test_manual.pdf")
print("=" * 60)