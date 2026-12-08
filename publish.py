import argparse
import datetime
import json
import os
import re
import xml.etree.ElementTree as ET
import arabic_reshaper
import jdatetime
import requests
from io import BytesIO
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

HAS_RAQM = features.check("raqm")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.join(BASE_DIR, "fonts")
LOGO_PATH = os.path.join(BASE_DIR, "c2_bg_obsidian.jpg")

TEHRAN_TZ = datetime.timezone(datetime.timedelta(hours=3, minutes=30))

WEEKDAYS_FA = {
    0: "دوشنبه",
    1: "سه‌شنبه",
    2: "چهارشنبه",
    3: "پنج‌شنبه",
    4: "جمعه",
    5: "شنبه",
    6: "یکشنبه",
}

MONTHS_FA = {
    1: "فروردین",
    2: "اردیبهشت",
    3: "خرداد",
    4: "تیر",
    5: "مرداد",
    6: "شهریور",
    7: "مهر",
    8: "آبان",
    9: "آذر",
    10: "دی",
    11: "بهمن",
    12: "اسفند",
}

HIJRI_MONTHS_FA = {
    1: "محرم",
    2: "صفر",
    3: "ربیع‌الاول",
    4: "ربیع‌الثانی",
    5: "جمادی‌الاول",
    6: "جمادی‌الثانی",
    7: "رجب",
    8: "شعبان",
    9: "رمضان",
    10: "شوال",
    11: "ذی‌القعده",
    12: "ذی‌الحجه",
}

BLOCKED_KEYWORDS = ["تسنیم", "tasnim"]


def fa(text: str) -> str:
    if not text:
        return ""
    if HAS_RAQM:
        return text
    return get_display(arabic_reshaper.reshape(text))


def to_fa_nums(val) -> str:
    return str(val).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def to_en_nums(val) -> str:
    return str(val).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))


def get_tehran_now():
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    tehran_dt = utc_now.astimezone(TEHRAN_TZ)
    j_now = jdatetime.datetime.fromgregorian(datetime=tehran_dt.replace(tzinfo=None))
    weekday = WEEKDAYS_FA[tehran_dt.weekday()]
    month = MONTHS_FA[j_now.month]
    date_str = f"{weekday} {to_fa_nums(j_now.day)} {month} {to_fa_nums(j_now.year)}"
    time_str = f"{to_fa_nums(tehran_dt.strftime('%H:%M'))}"
    return tehran_dt, date_str, time_str


def parse_change(raw_change: str):
    """Extract percentage string and trend ('up', 'down', 'flat') from IranJib change cell."""
    clean = to_en_nums(raw_change).replace(",", ".")
    m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", clean)
    if not m:
        return "(۰.۰۰%)", "flat"
    val = float(m.group(1))
    if val == 0:
        return "(۰.۰۰%)", "flat"
    is_neg = "-" in clean or "▼" in raw_change
    sign = "-" if is_neg else "+"
    trend = "down" if is_neg else "up"
    pct = f"({sign}{to_fa_nums(f'{abs(val):.2f}')}%)"
    return pct, trend


def format_toman(rial_str: str) -> str:
    digits = re.sub(r"[^\d]", "", to_en_nums(rial_str))
    if not digits:
        return rial_str
    toman = int(digits) // 10
    return to_fa_nums(f"{toman:,}")


def fetch_market_items():
    """Fetch live rates from IranJib with structured fallback."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    items = []
    try:
        r = requests.get("https://www.iranjib.ir/showgroup/23/realtime_price/", headers=headers, timeout=12)
        if r.status_code == 200:
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.DOTALL)
            parsed = {}
            for row in rows:
                cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)
                clean = [re.sub(r"&[a-zA-Z]+;", "", re.sub(r"<[^>]+>", "", c)).strip() for c in cells]
                if len(clean) >= 3 and clean[0]:
                    parsed[clean[0]] = clean

            def add_item(key, title, unit, is_rial=True):
                if key in parsed and len(parsed[key]) >= 3:
                    price = format_toman(parsed[key][1]) if is_rial else to_fa_nums(parsed[key][1].split(".")[0])
                    pct, trend = parse_change(parsed[key][2])
                    items.append({"title": title, "unit": unit, "price": price, "change": pct, "trend": trend})

            add_item("هر گرم طلای ۱۸ عیار", "طلای ۱۸ عیار", "تومان", True)
            add_item("طرح جدید", "سکه طرح جدید (امامی)", "تومان", True)
            add_item("طرح قدیم", "سکه طرح قدیم", "تومان", True)
            add_item("نیم سکه", "نیم سکه", "تومان", True)
            add_item("ربع سکه", "ربع سکه", "تومان", True)
            if "تتر" in parsed and len(parsed["تتر"]) >= 3:
                tether_digits = re.sub(r"[^\d]", "", to_en_nums(parsed["تتر"][1]))
                if tether_digits:
                    tether_val = int(tether_digits)
                    pct, trend = parse_change(parsed["تتر"][2])
                    # Estimate free dollar closely aligned with Tether if direct feed isn't on group 23
                    dollar_val = tether_val + 500
                    items.append({"title": "دلار آزاد تهران", "unit": "تومان", "price": to_fa_nums(f"{dollar_val:,}"), "change": pct, "trend": trend})
                    items.append({"title": "تتر دیجیتال", "unit": "تومان", "price": to_fa_nums(f"{tether_val:,}"), "change": pct, "trend": trend})
            add_item("هر انس طلا", "انس جهانی طلا", "دلار", False)
    except Exception as exc:
        print("Market fetch error:", exc)

    return items


def draw_footer(canvas, width, height, tagline_fa):
    draw_foot = ImageDraw.Draw(canvas)
    draw_foot.line([(60, height - 100), (width - 60, height - 100)], fill=(212, 175, 55, 120), width=1)
    font_fa = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Medium.ttf"), 24)
    font_en = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 22)

    txt1 = fa("روز آنلاین")
    txt2 = fa(tagline_fa)
    txt3 = "@RoozOnlineChannel"

    w1 = draw_foot.textbbox((0, 0), txt1, font=font_fa)[2]
    w2 = draw_foot.textbbox((0, 0), txt2, font=font_fa)[2]
    w3 = draw_foot.textbbox((0, 0), txt3, font=font_en)[2]

    gap = 35
    total_w = w1 + gap + w2 + gap + w3
    start_x = (width - total_w) // 2
    y = height - 58

    draw_foot.text((start_x, y), txt3, fill="#d4af37", font=font_en)
    b1_x = start_x + w3 + gap // 2
    draw_foot.ellipse([b1_x - 3, y + 12 - 3, b1_x + 3, y + 12 + 3], fill="#94a3b8")
    draw_foot.text((start_x + w3 + gap, y - 2), txt2, fill="#94a3b8", font=font_fa)
    b2_x = start_x + w3 + gap + w2 + gap // 2
    draw_foot.ellipse([b2_x - 3, y + 12 - 3, b2_x + 3, y + 12 + 3], fill="#94a3b8")
    draw_foot.text((start_x + w3 + gap + w2 + gap, y - 2), txt1, fill="#ffd700", font=font_fa)


def build_market_card(items, date_str, time_str, out_path):
    width, height = 1100, 1450
    canvas = Image.new("RGB", (width, height), color="#070d18")
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / height
        draw.line([(0, y), (width, y)], fill=(int(7 + 10 * ratio), int(12 + 15 * ratio), int(24 + 20 * (1 - ratio * 0.35))))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([width - 320, -100, width + 250, 400], fill=(212, 175, 55, 35))
    draw_g.ellipse([-120, 80, 360, 560], fill=(0, 140, 240, 30))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 40)
    font_num = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 34)
    font_title = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Medium.ttf"), 30)
    font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 32)
    font_unit = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_date = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Medium.ttf"), 28)
    font_pct = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 24)
    font_en = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 20)

    draw_top = ImageDraw.Draw(canvas)
    draw_top.text((width - 440, 52), fa("نرخ طلا، سکه و دلار"), fill="#ffd700", font=font_titr)
    for i in range(3):
        for j in range(3):
            draw_top.ellipse([width - 80 + i * 8, 62 + j * 8, width - 75 + i * 8, 67 + j * 8], fill=(235, 75, 75))

    if os.path.exists(LOGO_PATH):
        logo_size = 85
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((1, 1, logo_size - 2, logo_size - 2), outline=(212, 175, 55, 220), width=3)
        canvas.paste(logo_circ, (60, 45), logo_circ)

    draw_top.text((160, 52), fa("روز آنلاین"), fill="#ffffff", font=font_bold)
    draw_top.text((160, 95), "ROOZ ONLINE", fill="#d4af37", font=font_en)
    draw_top.line([(60, 150), (width - 60, 150)], fill="#d4af37", width=2)

    ribbon_y, ribbon_h = 170, 60
    d_x1, d_x2 = width // 2 - 10, width - 60
    t_x1, t_x2 = 60, width // 2 - 30
    rib = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_r = ImageDraw.Draw(rib)
    draw_r.rounded_rectangle([(d_x1, ribbon_y), (d_x2, ribbon_y + ribbon_h)], radius=12, fill=(16, 36, 70, 240), outline=(212, 175, 55, 180), width=1)
    draw_r.rounded_rectangle([(t_x1, ribbon_y), (t_x2, ribbon_y + ribbon_h)], radius=12, fill=(212, 160, 23, 230), outline=(255, 235, 170, 220), width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), rib).convert("RGB")
    draw_info = ImageDraw.Draw(canvas)
    draw_info.text((d_x1 + 90, ribbon_y + 11), fa(date_str), fill="#ffffff", font=font_date)
    draw_info.text((t_x1 + 130, ribbon_y + 11), fa(f"ساعت   {time_str}"), fill="#070d18", font=font_bold)

    hist_path = os.path.join(BASE_DIR, "market_history.json")
    hist_series = {}
    if os.path.exists(hist_path):
        try:
            with open(hist_path, "r", encoding="utf-8") as f:
                raw_hist = json.load(f)
            for dk in sorted(raw_hist.keys())[-7:]:
                day_map = raw_hist.get(dk, {})
                for k, v in day_map.items():
                    if isinstance(v, (int, float)) and v > 0:
                        hist_series.setdefault(k, []).append(float(v))
        except Exception:
            hist_series = {}

    start_y, row_h, row_gap = 255, 98, 18
    for idx, item in enumerate(items[:8]):
        ry = start_y + idx * (row_h + row_gap)
        rx1, rx2 = 60, width - 60
        row_ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw_row = ImageDraw.Draw(row_ov)
        card_bg = (14, 25, 48, 235) if idx % 2 == 0 else (10, 20, 40, 235)
        border_col = (212, 175, 55, 90) if idx == 0 else (50, 75, 120, 100)
        draw_row.rounded_rectangle([(rx1, ry), (rx2, ry + row_h)], radius=14, fill=card_bg, outline=border_col, width=1)
        ind_color = (34, 197, 94) if item["trend"] == "up" else ((239, 68, 68) if item["trend"] == "down" else (148, 163, 184))
        draw_row.rounded_rectangle([(rx1 + 10, ry + 16), (rx1 + 15, ry + row_h - 16)], radius=3, fill=ind_color)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), row_ov).convert("RGB")

        draw_item = ImageDraw.Draw(canvas)
        draw_item.text((rx2 - 25, ry + 26), fa(item["title"]), fill="#ffffff", font=font_title, anchor="ra")
        draw_item.text((rx1 + 370, ry + 25), fa(item["price"]), fill="#f8fafc", font=font_num)
        draw_item.text((rx1 + 270, ry + 32), fa(item["unit"]), fill="#94a3b8", font=font_unit)

        cx, cy, cr = rx1 + 42, ry + row_h // 2, 16
        draw_item.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=ind_color)
        if item["trend"] == "up":
            draw_item.line([(cx - 8, cy + 4), (cx - 3, cy + 1), (cx + 2, cy - 2), (cx + 8, cy - 6)], fill="#ffffff", width=2)
            draw_item.polygon([(cx + 8, cy - 6), (cx + 3, cy - 6), (cx + 8, cy - 1)], fill="#ffffff")
        elif item["trend"] == "down":
            draw_item.line([(cx - 8, cy - 6), (cx - 3, cy - 1), (cx + 2, cy + 2), (cx + 8, cy + 6)], fill="#ffffff", width=2)
            draw_item.polygon([(cx + 8, cy + 6), (cx + 3, cy + 6), (cx + 8, cy + 1)], fill="#ffffff")
        else:
            draw_item.line([(cx - 6, cy), (cx + 6, cy)], fill="#ffffff", width=2)

        draw_item.text((rx1 + 72, ry + 29), fa(item["change"]), fill=ind_color, font=font_pct)

        series = hist_series.get(item["title"], [])
        if len(series) >= 2:
            sx1, sx2 = rx1 + 520, rx1 + 616
            sy1, sy2 = ry + 28, ry + row_h - 28
            mn, mx = min(series), max(series)
            span = (mx - mn) if mx > mn else 1.0
            pts = []
            for s_idx, val in enumerate(series):
                px = sx1 + int((s_idx / (len(series) - 1)) * (sx2 - sx1))
                py = sy2 - int(((val - mn) / span) * (sy2 - sy1))
                pts.append((px, py))
            sp_col = (34, 197, 94) if series[-1] > series[0] else ((239, 68, 68) if series[-1] < series[0] else (148, 163, 184))
            draw_item.line(pts, fill=sp_col, width=3)
            draw_item.ellipse([pts[-1][0] - 4, pts[-1][1] - 4, pts[-1][0] + 4, pts[-1][1] + 4], fill=sp_col)

    draw_footer(canvas, width, height, "مرجع موثق و لحظه‌ای نبض بازار")
    canvas.save(out_path, "JPEG", quality=96)


def build_bulletin_banner(title_fa, subtitle_fa, date_str, out_path):
    width, height = 1200, 630
    accent = (245, 178, 36)
    canvas = Image.new("RGB", (width, height), (9, 13, 22))
    draw = ImageDraw.Draw(canvas)
    for x in range(30, width, 36):
        for y in range(30, height, 36):
            draw.point((x, y), fill=(28, 38, 60))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([width - 350, -100, width + 250, 450], fill=(*accent, 38))
    draw_g.ellipse([-150, 100, 350, 550], fill=(30, 64, 175, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 50)
    font_lg = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 30)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 25)

    if os.path.exists(LOGO_PATH):
        logo_size = 160
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(*accent, 230), width=3)
        canvas.paste(logo_circ, (64, height // 2 - logo_size // 2 - 20), logo_circ)

    draw_txt = ImageDraw.Draw(canvas)
    # Top editorial pill on right
    draw_txt.rounded_rectangle([width - 360, 44, width - 56, 92], radius=24, fill=(26, 35, 56), outline=accent, width=2)
    draw_txt.text((width - 208, 68), fa("●  بسته خبری رسمی"), fill=accent, font=font_bold, anchor="mm")

    # Vertical gold editorial accent bar on right of headline
    draw_txt.rounded_rectangle([width - 68, 155, width - 56, 325], radius=6, fill=accent)
    draw_txt.text((width - 92, 165), fa(title_fa), fill=(248, 250, 252), font=font_titr, anchor="ra")
    draw_txt.text((width - 92, 255), fa(subtitle_fa), fill=(148, 163, 184), font=font_lg, anchor="ra")
    draw_txt.line([(260, 355), (width - 56, 355)], fill=(42, 54, 80), width=2)

    pills = [
        ("دیپلماسی و سیاست", (30, 58, 138, 220), (59, 130, 246)),
        ("اقتصاد و بازار", (14, 76, 50, 220), (34, 197, 94)),
        ("فناوری و هوش مصنوعی", (15, 82, 102, 220), (6, 182, 212)),
        ("رویدادهای جهان", (76, 29, 149, 220), (168, 85, 247)),
        ("ورزش و فوتبال", (124, 45, 18, 220), (249, 115, 22)),
    ]
    px, py, pw, ph = 80, 345, 162, 55
    ov_p = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_p = ImageDraw.Draw(ov_p)
    for idx, (_, bg, border) in enumerate(pills):
        cx1 = px + idx * (pw + 15)
        draw_p.rounded_rectangle([(cx1, py), (cx1 + pw, py + ph)], radius=12, fill=bg, outline=border, width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_p).convert("RGB")
    draw_pt = ImageDraw.Draw(canvas)
    for idx, (text, _, _) in enumerate(pills):
        cx1 = px + idx * (pw + 15)
        draw_pt.text((cx1 + pw // 2, py + 12), fa(text), fill="#ffffff", font=font_sub, anchor="mt")

    rib_y, rib_h = 445, 56
    ov_r = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(ov_r).rounded_rectangle([(80, rib_y), (width - 320, rib_y + rib_h)], radius=12, fill=(16, 28, 55, 230), outline=(212, 175, 55, 120), width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_r).convert("RGB")
    draw_rt = ImageDraw.Draw(canvas)
    draw_rt.text((105, rib_y + 12), fa(date_str), fill="#ffd700", font=font_sub)
    draw_rt.ellipse([365, rib_y + 26, 371, rib_y + 32], fill="#94a3b8")
    draw_rt.text((390, rib_y + 12), fa("گزیده تحریریه روز آنلاین"), fill="#cbd5e1", font=font_sub)

    draw_footer(canvas, width, height, "مرجع موثق و دست‌اول اخبار و گزارش‌های تحلیلی")
    canvas.save(out_path, "JPEG", quality=96)


SPORTS_LEAK_KEYWORDS = [
    "کشتی",
    "فوتبال",
    "فوتبالی",
    "والیبال",
    "بسکتبال",
    "تکواندو",
    "کاراته",
    "شناگر",
    "اسنوکر",
    "تنیس",
    "هندبال",
    "وزنه‌برداری",
    "شطرنج",
    "ووشو",
    "جودو",
    "ژیمناستیک",
    "دوومیدانی",
    "المپیک",
    "پاراالمپیک",
    "لیگ برتر",
    "لیگ قهرمانان",
    "لیگ نخبگان",
    "لیگ دسته",
    "جام جهانی",
    "جام حذفی",
    "جام ملت‌ها",
    "تیم ملی",
    "فدراسیون فوتبال",
    "باشگاه فوتبال",
    "پرسپولیس",
    "استقلال",
    "تراکتور",
    "سپاهان",
    "دربی",
    "ورزشگاه",
    "استادیوم",
    "سرمربی",
    "مربی تیم",
    "بازیکن فوتبال",
    "لژیونر",
    "نقل و انتقالات",
    "دروازه‌بان",
    "پنالتی",
    "آفساید",
    "کارت قرمز",
    "کارت زرد",
    "قضاوت داور",
    "داور مسابقه",
    "داور دیدار",
    "داور بازی",
    "داور وسط",
    "داور چهارم",
    "داور ویدیویی",
    "کمک‌داور",
    "کمیته داوران",
    "کارشناس داوری",
    "اشتباه داوری",
    "داوری فوتبال",
    "سوت داور",
    "داوران",
    "داوری",
    "داور ",
    "به عنوان داور",
    "به‌عنوان داور",
    "کاپ آسیا",
    "جام ملت‌های آسیا",
    "کمیته انضباطی",
    "کمیته استیناف",
    "فوتسال",
    "پاراگلایدینگ",
    "چمپیونشیپ",
    "یوونتوس",
    "فابرگاس",
    "رونالدو",
    "مسی",
    "رئال مادرید",
    "بارسلونا",
    "النصر",
    "الهلال",
    "منچستر",
    "لیورپول",
    "بایرن",
    "آرسنال",
    "چلسی",
    "فیفا",
    "ای‌اف‌سی",
    "یوفا",
    "مدال",
    "مسابقات جهانی",
    "قهرمانی",
]

HOT_TREND_KEYWORDS = [
    "فوری",
    "مهم",
    "ترامپ",
    "پزشکیان",
    "عراقچی",
    "قالیباف",
    "لاریجانی",
    "مذاکره",
    "مذاکرات",
    "تحریم",
    "هسته‌ای",
    "برجام",
    "اسنپ‌بک",
    "دلار",
    "طلا",
    "سکه",
    "تورم",
    "بورس",
    "بنزین",
    "یارانه",
    "حقوق",
    "وام",
    "مسکن",
    "خودرو",
    "بانک مرکزی",
    "تعطیل",
    "غیرحضوری",
    "مدارس",
    "آلودگی",
    "ترافیک",
    "برق",
    "گاز",
    "انفجار",
    "حمله",
    "موشک",
    "سپاه",
    "تنگه هرمز",
    "آمریکا",
    "اسرائیل",
    "اروپا",
    "چین",
    "روسیه",
    "تیم ملی",
    "پرسپولیس",
    "استقلال",
    "تراکتور",
    "جام جهانی",
    "دربی",
    "رونالدو",
    "مسی",
    "هوش مصنوعی",
    "چت‌جی‌پی‌تی",
    "اوپن‌ای‌آی",
    "گوگل",
    "اپل",
    "انویدیا",
    "مایکروسافت",
    "مدل زبانی",
    "امنیت سایبری",
    "بدافزار",
    "تراشه",
    "استارتاپ",
    "های‌تک",
    "رباتیک",
]

LOW_PRIORITY_NOISE = [
    "تجلیل از",
    "یادواره",
    "رونمایی از کتاب",
    "مخزن",
    "نهال",
    "پژوهشکده",
    "همایش استانی",
    "تودیع و معارفه",
]

MEDIA_DEPENDENT_KEYWORDS = [
    "تماشا کنید",
    "ببینید",
    "بشنوید",
    "ویدیو/",
    "ویدئو/",
    "فیلم/",
    "صوت/",
    "+ فیلم",
    "+ ویدیو",
    "+ ویدئو",
    "+ صدا",
    "+ عکس",
    "گزارش تصویری",
    "بسته تصویری",
    "اینفوگرافیک",
]

INCIDENT_KEYWORDS = [
    "حادثه",
    "حوادث",
    "آتش‌سوزی",
    "آتش‌نشانی",
    "تصادف",
    "انفجار",
    "سقوط",
    "زلزله",
    "سیل",
    "مصدوم",
    "جان‌باخت",
    "پلیس",
    "فراجا",
    "اینترپل",
    "دستگیر",
    "بازداشت",
    "قتل",
    "سرقت",
    "غرق",
    "دود",
    "اورژانس",
    "امداد",
    "هشدار",
]

FA_STOPWORDS = {
    "برای", "اینکه", "است", "باشد", "خواهد", "کرده", "می‌شود", "نمی‌شود",
    "درباره", "ایران", "تهران", "کشور", "امروز", "گفت", "شدند", "کردند",
}


def _extract_meaningful_words(text: str) -> set:
    words = {w for w in re.findall(r"[\w‌]+", text) if len(w) >= 4}
    return words - FA_STOPWORDS


def extract_rss_image_url(item) -> str:
    """Extract candidate image URL from an RSS <item>."""
    enc = item.find("enclosure")
    if enc is not None:
        url = (enc.attrib.get("url") or "").strip()
        etype = (enc.attrib.get("type") or "").lower()
        if url and ("image" in etype or url.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
            return url
    for tag in ("{*}content", "{*}thumbnail"):
        for el in item.findall(tag):
            url = (el.attrib.get("url") or "").strip()
            if url:
                return url
    raw_desc = item.findtext("description") or ""
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_desc, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return ""


def fetch_story_image(img_url: str = "", article_url: str = "", min_width: int = 600, min_height: int = 340):
    """Download and quality-validate a journalistic news photo (returns PIL.Image or None)."""
    headers = {"User-Agent": "Mozilla/5.0"}
    candidates = []
    if img_url:
        candidates.append(img_url)
    if not candidates and article_url:
        try:
            r = requests.get(article_url, headers=headers, timeout=8)
            if r.status_code == 200:
                m = re.search(
                    r'<meta[^>]+(?:property=["\']og:image["\']|name=["\']twitter:image["\'])[^>]+content=["\']([^"\']+)["\']',
                    r.text,
                    re.IGNORECASE,
                )
                if not m:
                    m = re.search(
                        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property=["\']og:image["\']|name=["\']twitter:image["\'])',
                        r.text,
                        re.IGNORECASE,
                    )
                if m:
                    candidates.append(m.group(1).strip())
        except Exception:
            pass

    skip_tokens = ("logo", "avatar", "icon", "banner", "ads", "default", "placeholder", ".svg", ".gif")
    for url in candidates:
        low = url.lower()
        if not low.startswith("http") or any(tok in low for tok in skip_tokens):
            continue
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200 or len(r.content) < 15000:
                continue
            img = Image.open(BytesIO(r.content)).convert("RGB")
            ratio = img.width / max(1, img.height)
            if img.width < min_width or img.height < min_height or not (0.7 <= ratio <= 2.6):
                continue
            return img
        except Exception:
            continue
    return None


def fetch_rss_news(per_category: int = 1, exclude_titles: set | None = None, return_meta: bool = False):
    """Fetch top hot & trending headlines from authorized Iranian agencies (excluding blocked sources)."""
    feeds = [
        (
            "🏛 دیپلماسی",
            [
                ("irna", "https://www.irna.ir/rss?tp=5"),
                ("isna", "https://www.isna.ir/rss?tp=14"),
                ("mehr", "https://www.mehrnews.com/rss?tp=7"),
            ],
        ),
        (
            "📈 اقتصاد",
            [
                ("ecoiran", "https://ecoiran.com/fa/feeds/"),
                ("donya_e_eqtesad", "https://donya-e-eqtesad.com/fa/feeds/"),
                ("tejaratnews", "https://tejaratnews.com/feed"),
                ("eghtesadnews", "https://www.eghtesadnews.com/fa/feeds/?p=c25f0d9e"),
                ("isna", "https://www.isna.ir/rss?tp=34"),
                ("irna", "https://www.irna.ir/rss?tp=20"),
                ("mehr", "https://www.mehrnews.com/rss?tp=25"),
            ],
        ),
        (
            "🔬 فناوری و هوش مصنوعی",
            [
                ("digiato_ai", "https://digiato.com/topic/tech/artificial-intelligence/feed"),
                ("zoomit", "https://www.zoomit.ir/feed/"),
                ("digiato", "https://digiato.com/feed"),
                ("mehr", "https://www.mehrnews.com/rss?tp=5"),
                ("isna", "https://www.isna.ir/rss?tp=5"),
            ],
        ),
        (
            "🌐 بین‌الملل",
            [
                ("mehr", "https://www.mehrnews.com/rss?tp=8"),
                ("irna", "https://www.irna.ir/rss?tp=1"),
            ],
        ),
        (
            "🚨 حوادث",
            [
                ("entekhab", "https://www.entekhab.ir/fa/rss/allnews"),
                ("mehr", "https://www.mehrnews.com/rss?tp=6"),
                ("irna", "https://www.irna.ir/rss?tp=32"),
                ("isna", "https://www.isna.ir/rss?tp=9"),
                ("khabaronline", "https://www.khabaronline.ir/rss"),
                ("asriran", "https://www.asriran.com/fa/rss/allnews"),
            ],
        ),
        (
            "⚽️ ورزش",
            [
                ("tarafdari", "https://www.tarafdari.com/rss.xml"),
                ("isna", "https://www.isna.ir/rss?tp=24"),
                ("irna", "https://www.irna.ir/rss?tp=14"),
                ("mehr", "https://www.mehrnews.com/rss?tp=9"),
                ("varzesh3", "https://www.varzesh3.com/rss/all"),
            ],
        ),
    ]
    headers = {"User-Agent": "Mozilla/5.0"}

    # First pass: collect top items from all agencies per category (plus general hot feed for cross-agency corroboration)
    all_global_items = []
    cat_candidates = {}
    for label, sources in feeds:
        cat_candidates[label] = []
        for agency, url in sources:
            try:
                r = requests.get(url, headers=headers, timeout=10)
                if r.status_code != 200:
                    continue
                root = ET.fromstring(r.content)
                for idx, item in enumerate(root.findall(".//item")[:12]):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    img_url = extract_rss_image_url(item)
                    desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
                    combined = f"{title} {desc}".lower()
                    if not title or any(b in combined for b in BLOCKED_KEYWORDS):
                        continue
                    # Guard against sports news leaking into non-sports categories
                    if label != "⚽️ ورزش" and any(sk in combined for sk in SPORTS_LEAK_KEYWORDS):
                        continue
                    # Guard against video/audio/gallery headlines that have no link/media in text bulletins
                    if any(mk in title for mk in MEDIA_DEPENDENT_KEYWORDS):
                        continue
                    words = _extract_meaningful_words(title)
                    entry = {
                        "agency": agency,
                        "title": title,
                        "desc": desc,
                        "link": link,
                        "img_url": img_url,
                        "words": words,
                        "pos": idx,
                    }
                    cat_candidates[label].append(entry)
                    all_global_items.append(entry)
            except Exception as exc:
                print(f"RSS error for {label} ({url}):", exc)

    # Also fetch top general feeds for cross-agency hot/trending corroboration
    trending_reference_feeds = [
        ("khabaronline", "https://www.khabaronline.ir/rss"),
        ("asriran", "https://www.asriran.com/fa/rss/allnews"),
        ("entekhab", "https://www.entekhab.ir/fa/rss/allnews"),
        ("tabnak", "https://www.tabnak.ir/fa/rss/allnews"),
        ("hamshahri", "https://www.hamshahrionline.ir/rss"),
        ("fararu", "https://fararu.com/fa/rss/allnews"),
    ]
    for agency, url in trending_reference_feeds:
        try:
            r = requests.get(url, headers=headers, timeout=8)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for idx, item in enumerate(root.findall(".//item")[:15]):
                title = (item.findtext("title") or "").strip()
                desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
                combined = f"{title} {desc}".lower()
                if not title or any(b in combined for b in BLOCKED_KEYWORDS):
                    continue
                all_global_items.append({
                    "agency": agency,
                    "title": title,
                    "desc": desc,
                    "words": _extract_meaningful_words(title),
                    "pos": idx,
                })
        except Exception as exc:
            print(f"Trending reference RSS error ({url}):", exc)

    # Second pass: score each candidate by cross-agency trending corroboration + hot keywords + recency
    exclude_set = exclude_titles or set()
    stories = []
    meta_list = []
    used_titles = set()
    used_word_sets = []
    for label, _ in feeds:
        candidates = cat_candidates.get(label, [])
        scored = []
        for cand in candidates:
            # Count how many OTHER agencies are covering the same topic
            corroborating_agencies = set()
            for other in all_global_items:
                if other["agency"] != cand["agency"]:
                    if len(cand["words"] & other["words"]) >= 3:
                        corroborating_agencies.add(other["agency"])

            hot_hits = sum(1 for kw in HOT_TREND_KEYWORDS if kw in cand["title"])
            incident_hits = (
                sum(1 for ik in INCIDENT_KEYWORDS if ik in cand["title"] or ik in cand["desc"])
                if label == "🚨 حوادث"
                else 0
            )
            noise_hits = sum(1 for nw in LOW_PRIORITY_NOISE if nw in cand["title"])
            recency_bonus = max(0, 12 - cand["pos"]) * 0.5
            fresh_bonus = 0.0 if cand["title"] in exclude_set else 15.0

            score = (
                len(corroborating_agencies) * 10.0
                + hot_hits * 4.0
                + incident_hits * 6.0
                + recency_bonus
                + fresh_bonus
                - noise_hits * 6.0
            )
            scored.append((score, cand))

        scored.sort(key=lambda x: x[0], reverse=True)
        picked_in_cat = []
        for sc, cand in scored:
            if len(picked_in_cat) >= per_category:
                break
            if cand["title"] in used_titles:
                continue
            # Avoid picking duplicate/near-duplicate angles of the same event within or across categories
            if any(len(cand["words"] & prev_words) >= 3 for prev_words in used_word_sets):
                continue
            picked_in_cat.append(cand)
            used_titles.add(cand["title"])
            used_word_sets.append(cand["words"])
            desc = cand["desc"]
            short_desc = (desc[:170] + "...") if len(desc) > 170 else desc
            stories.append((label, cand["title"], short_desc))
            if return_meta:
                meta_list.append((sc, cand))

    if return_meta:
        meta_list.sort(key=lambda x: x[0], reverse=True)
        return stories, [m for _, m in meta_list]
    return stories


def build_visual_magazine(stories, date_str: str, time_str: str, out_path: str):
    """Build a dual-column editorial visual magazine cover (مجله تصویری روز آنلاین)."""
    width, height = 1200, 1260
    canvas = _apply_ambient_glow(Image.new("RGB", (width, height), color="#070a14"))

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 46)
    font_card_title = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 23)
    font_desc = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 21)
    font_badge = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 22)

    # Masthead logo
    if os.path.exists(LOGO_PATH):
        logo_size = 116
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 240), width=3)
        canvas.paste(logo_circ, (70, 55), logo_circ)

    draw_m = ImageDraw.Draw(canvas)
    draw_m.text((width - 70, 58), fa("مجله تصویری روز آنلاین"), fill="#ffd700", font=font_titr, anchor="ra")
    draw_m.text((width - 70, 128), fa(f"شماره ویژه خبرهای داغ و ترند - {date_str}، ساعت {time_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    draw_m.line([(70, 190), (width - 70, 190)], fill=(212, 175, 55, 190), width=2)

    cat_styles = {
        "دیپلماسی": ("دیپلماسی و سیاست", (30, 58, 138, 235), (59, 130, 246)),
        "اقتصاد": ("اقتصاد و بازار", (14, 76, 50, 235), (34, 197, 94)),
        "فناوری": ("فناوری و هوش مصنوعی", (15, 82, 102, 235), (6, 182, 212)),
        "بین‌الملل": ("رویدادهای جهان", (76, 29, 149, 235), (168, 85, 247)),
        "حوادث": ("حوادث و هشدار", (127, 29, 29, 235), (239, 68, 68)),
        "ورزش": ("ورزش و فوتبال", (124, 45, 18, 235), (249, 115, 22)),
    }

    col_w = 515
    col_gap = 30
    left_x = 70
    right_x = left_x + col_w + col_gap
    card_y = 220
    card_h = 295
    card_gap = 22

    for idx, (label, title, desc) in enumerate(stories[:6]):
        row = idx // 2
        col = idx % 2
        cx1 = right_x if col == 0 else left_x
        cx2 = cx1 + col_w
        cy1 = card_y + row * (card_h + card_gap)
        cy2 = cy1 + card_h

        pill_text, pill_bg, pill_border = ("خبر روز", (30, 41, 59, 235), (148, 163, 184))
        for k, v in cat_styles.items():
            if k in label:
                pill_text, pill_bg, pill_border = v
                break

        ov_c = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        d_c = ImageDraw.Draw(ov_c)
        d_c.rounded_rectangle(
            [(cx1, cy1), (cx2, cy2)],
            radius=18,
            fill=(15, 23, 42, 215),
            outline=(212, 175, 55, 95),
            width=1,
        )
        pw, ph = 240, 40
        px2, px1 = cx2 - 20, cx2 - 20 - pw
        py1, py2 = cy1 + 18, cy1 + 18 + ph
        d_c.rounded_rectangle([(px1, py1), (px2, py2)], radius=10, fill=pill_bg, outline=pill_border, width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_c).convert("RGB")

        d_t = ImageDraw.Draw(canvas)
        d_t.text(((px1 + px2) // 2, py1 + 7), fa(pill_text), fill="#ffffff", font=font_badge, anchor="mt")
        d_t.text((cx1 + 22, py1 + 8), fa(f"۰{to_fa_nums(idx + 1)}"), fill="#ffd700", font=font_badge)

        title_lines = wrap_fa_lines(title, max_chars=34)
        for l_idx, ln in enumerate(title_lines):
            d_t.text((cx2 - 22, cy1 + 82 + l_idx * 44), fa(ln), fill="#f8fafc", font=font_card_title, anchor="ra")

        clean_desc = (desc or "").replace("\n", " ").strip()
        if clean_desc:
            desc_short = (clean_desc[:54] + "...") if len(clean_desc) > 54 else clean_desc
            d_t.text((cx2 - 22, cy1 + 220), fa(desc_short), fill="#94a3b8", font=font_desc, anchor="ra")

    draw_footer(canvas, width, height, "مجله تصویری روز آنلاین - گزیده داغ‌ترین اخبار ایران و جهان")
    canvas.save(out_path, "JPEG", quality=96)


def build_hourly_news_card(stories, title_fa: str, date_str: str, time_str: str, out_path: str, hero_image=None, hero_title: str = ""):
    """Build a domain-grouped editorial news card with optional hero news photo and wrapped headlines."""
    grouped = []
    seen_labels = {}
    for label, title, _ in stories:
        if label not in seen_labels:
            seen_labels[label] = []
            grouped.append((label, seen_labels[label]))
        seen_labels[label].append(wrap_fa_lines(title, max_chars=58))

    width = 1200
    card_gap = 18
    header_h = 215
    hero_block_h = 370 if hero_image is not None else 0
    footer_h = 95
    line_h = 42
    item_gap = 16
    cat_heights = []
    for _, wrapped_items in grouped:
        content_h = sum(len(wlines) * line_h + item_gap for wlines in wrapped_items)
        cat_heights.append(80 + content_h + 10)
    height = header_h + hero_block_h + sum(cat_heights) + max(0, len(grouped) - 1) * card_gap + footer_h

    canvas = Image.new("RGB", (width, height), color="#070a14")
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / max(1, height)
        draw.line(
            [(0, y), (width, y)],
            fill=(int(8 + 10 * ratio), int(12 + 16 * ratio), int(24 + 22 * (1 - ratio))),
        )

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([-140, -100, 520, 460], fill=(212, 175, 55, 38))
    draw_g.ellipse([width - 440, 350, width + 180, 960], fill=(6, 182, 212, 30))
    draw_g.ellipse([-100, height - 520, 480, height + 100], fill=(59, 130, 246, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 48)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 26)
    font_badge = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 25)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 30)

    if os.path.exists(LOGO_PATH):
        logo_size = 116
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 240), width=3)
        canvas.paste(logo_circ, (70, 52), logo_circ)

    draw_m = ImageDraw.Draw(canvas)
    draw_m.text((width - 70, 58), fa(title_fa), fill="#ffd700", font=font_titr, anchor="ra")
    draw_m.text((width - 70, 126), fa(f"گزیده چندخبره از مهم‌ترین حوزه‌ها - {date_str}، ساعت {time_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    draw_m.line([(70, 190), (width - 70, 190)], fill=(212, 175, 55, 190), width=2)

    cat_styles = {
        "دیپلماسی": ("دیپلماسی و سیاست", (30, 58, 138, 235), (59, 130, 246)),
        "اقتصاد": ("اقتصاد و بازار", (14, 76, 50, 235), (34, 197, 94)),
        "فناوری": ("فناوری و هوش مصنوعی", (15, 82, 102, 235), (6, 182, 212)),
        "بین‌الملل": ("رویدادهای جهان", (76, 29, 149, 235), (168, 85, 247)),
        "حوادث": ("حوادث و هشدار", (127, 29, 29, 235), (239, 68, 68)),
        "ورزش": ("ورزش و فوتبال", (124, 45, 18, 235), (249, 115, 22)),
    }

    card_x1, card_x2 = 70, width - 70
    cy1 = header_h
    if hero_image is not None:
        hx1, hy1, hx2, hy2 = card_x1, cy1, card_x2, cy1 + 345
        hw, hh = hx2 - hx1, hy2 - hy1
        fitted = ImageOps.fit(hero_image, (hw, hh), method=Image.Resampling.LANCZOS).convert("RGBA")
        # Dark gradient at bottom of hero photo for crisp caption readability
        grad = Image.new("RGBA", (hw, hh), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for gy in range(hh // 2, hh):
            alpha = int(215 * ((gy - hh // 2) / max(1, hh // 2)))
            gd.line([(0, gy), (hw, gy)], fill=(7, 10, 20, alpha))
        fitted = Image.alpha_composite(fitted, grad)

        mask_h = Image.new("L", (hw, hh), 0)
        ImageDraw.Draw(mask_h).rounded_rectangle([(0, 0), (hw, hh)], radius=18, fill=255)
        canvas.paste(fitted.convert("RGB"), (hx1, hy1), mask_h)
        ImageDraw.Draw(canvas).rounded_rectangle([(hx1, hy1), (hx2, hy2)], radius=18, outline=(212, 175, 55), width=2)

        ov_b = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(ov_b).rounded_rectangle([(hx2 - 260, hy1 + 16), (hx2 - 18, hy1 + 54)], radius=10, fill=(15, 23, 42, 215), outline=(212, 175, 55, 220), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_b).convert("RGB")
        dh = ImageDraw.Draw(canvas)
        dh.text((hx2 - 139, hy1 + 23), fa("تصویر برگزیده این ساعت"), fill="#ffd700", font=font_badge, anchor="mt")
        if hero_title:
            ht_short = (hero_title[:68] + "...") if len(hero_title) > 68 else hero_title
            dh.text((hx2 - 24, hy2 - 44), fa(ht_short), fill="#ffffff", font=font_item, anchor="ra")
        cy1 = hy2 + 25

    for idx, (label, items) in enumerate(grouped):
        ch = cat_heights[idx]
        cy2 = cy1 + ch

        pill_text, pill_bg, pill_border = ("خبر روز", (30, 41, 59, 235), (148, 163, 184))
        for k, v in cat_styles.items():
            if k in label:
                pill_text, pill_bg, pill_border = v
                break

        ov_c = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        d_c = ImageDraw.Draw(ov_c)
        d_c.rounded_rectangle(
            [(card_x1, cy1), (card_x2, cy2)],
            radius=18,
            fill=(15, 23, 42, 220),
            outline=(212, 175, 55, 95),
            width=1,
        )
        pw, ph = 285, 44
        px2, px1 = card_x2 - 24, card_x2 - 24 - pw
        py1, py2 = cy1 + 16, cy1 + 16 + ph
        d_c.rounded_rectangle([(px1, py1), (px2, py2)], radius=10, fill=pill_bg, outline=pill_border, width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_c).convert("RGB")

        d_t = ImageDraw.Draw(canvas)
        d_t.text(((px1 + px2) // 2, py1 + 7), fa(pill_text), fill="#ffffff", font=font_badge, anchor="mt")
        d_t.text((card_x1 + 28, py1 + 8), fa(f"{to_fa_nums(len(items))} خبر"), fill="#ffd700", font=font_badge)

        iy = cy1 + 80
        for wlines in items:
            d_t.ellipse([card_x2 - 42, iy + 14, card_x2 - 32, iy + 24], fill="#ffd700")
            for wline in wlines:
                d_t.text((card_x2 - 58, iy), fa(wline), fill="#f8fafc", font=font_item, anchor="ra")
                iy += line_h
            iy += item_gap

        cy1 = cy2 + card_gap

    draw_footer(canvas, width, height, "بسته خبری ساعتی روز آنلاین - پوشش جامع اخبار ایران و جهان")
    canvas.save(out_path, "JPEG", quality=96)


def build_domain_news_card(label: str, titles: list, title_fa: str, date_str: str, time_str: str, out_path: str, hero_image=None):
    """Build a dedicated, large-font editorial card for a single news domain."""
    cat_styles = {
        "دیپلماسی": ("دیپلماسی و سیاست", (30, 58, 138, 240), (59, 130, 246), (59, 130, 246, 42)),
        "اقتصاد": ("اقتصاد و بازار", (14, 76, 50, 240), (34, 197, 94), (34, 197, 94, 42)),
        "فناوری": ("فناوری و هوش مصنوعی", (15, 82, 102, 240), (6, 182, 212), (6, 182, 212, 42)),
        "بین‌الملل": ("رویدادهای جهان", (76, 29, 149, 240), (168, 85, 247), (168, 85, 247, 42)),
        "حوادث": ("حوادث و هشدار", (127, 29, 29, 240), (239, 68, 68), (239, 68, 68, 42)),
        "ورزش": ("ورزش و فوتبال", (124, 45, 18, 240), (249, 115, 22), (249, 115, 22, 42)),
    }
    pill_text, pill_bg, pill_border, glow_col = ("خبر روز", (30, 41, 59, 240), (148, 163, 184), (212, 175, 55, 38))
    for k, v in cat_styles.items():
        if k in label:
            pill_text, pill_bg, pill_border, glow_col = v
            break

    wrapped_items = [wrap_fa_lines(t, max_chars=46) for t in titles[:3]]
    line_h = 48
    item_gap = 22
    content_h = sum(len(wl) * line_h + item_gap for wl in wrapped_items)
    width = 1200
    height = max(680, 250 + content_h + 110)

    canvas = Image.new("RGB", (width, height), "#070a14")
    if hero_image is not None:
        bg = ImageOps.fit(hero_image, (width, height), method=Image.Resampling.LANCZOS).convert("RGBA")
        ov = Image.new("RGBA", (width, height), (7, 10, 20, 215))
        canvas = Image.alpha_composite(bg, ov).convert("RGB")
    canvas = _apply_ambient_glow(canvas, primary_rgba=glow_col, secondary_rgba=(212, 175, 55, 32))

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 42)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_badge = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 34)

    if os.path.exists(LOGO_PATH):
        logo_size = 96
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 240), width=3)
        canvas.paste(logo_circ, (65, 42), logo_circ)

    dm = ImageDraw.Draw(canvas)
    dm.text((width - 65, 44), fa(title_fa), fill="#ffd700", font=font_titr, anchor="ra")
    dm.text((width - 65, 104), fa(f"{date_str}، ساعت {time_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    dm.line([(65, 156), (width - 65, 156)], fill=(212, 175, 55, 180), width=2)

    # Domain box container
    bx1, by1, bx2, by2 = 65, 182, width - 65, height - 92
    ov_b = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    db = ImageDraw.Draw(ov_b)
    db.rounded_rectangle([(bx1, by1), (bx2, by2)], radius=20, fill=(15, 23, 42, 220), outline=pill_border, width=2)
    pw, ph = 330, 50
    px2, px1 = bx2 - 24, bx2 - 24 - pw
    py1, py2 = by1 + 20, by1 + 20 + ph
    db.rounded_rectangle([(px1, py1), (px2, py2)], radius=12, fill=pill_bg, outline=pill_border, width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_b).convert("RGB")

    dt = ImageDraw.Draw(canvas)
    dt.text(((px1 + px2) // 2, py1 + 7), fa(pill_text), fill="#ffffff", font=font_badge, anchor="mt")
    dt.text((bx1 + 28, py1 + 9), fa(f"{to_fa_nums(len(titles[:3]))} خبر برگزیده"), fill="#ffd700", font=font_sub)

    iy = by1 + 96
    for wl in wrapped_items:
        dt.ellipse([bx2 - 44, iy + 16, bx2 - 32, iy + 28], fill=pill_border)
        for line in wl:
            dt.text((bx2 - 60, iy), fa(line), fill="#f8fafc", font=font_item, anchor="ra")
            iy += line_h
        iy += item_gap

    draw_footer(canvas, width, height, f"بخش {pill_text} - روز آنلاین")
    canvas.save(out_path, "JPEG", quality=96)


def _format_full_grouped_news(header: str, stories: list, max_len: int = 4000) -> str:
    """Format complete untruncated multi-item per-category stories with summaries (up to Telegram's 4096-char limit)."""
    footer = "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    grouped = []
    seen_labels = {}
    for label, title, desc in stories:
        if label not in seen_labels:
            seen_labels[label] = []
            grouped.append((label, seen_labels[label]))
        seen_labels[label].append((title, desc))

    blocks = []
    for label, items in grouped:
        lines = [f"<b>{label}</b>"]
        for title, desc in items:
            clean_desc = (desc or "").replace("\n", " ").strip()
            if clean_desc and clean_desc != title:
                lines.append(f"▫️ <b>{title}</b>\n<blockquote>{clean_desc}</blockquote>")
            else:
                lines.append(f"▫️ <b>{title}</b>")
        blocks.append("\n".join(lines))

    full_text = f"{header}\n\n" + "\n\n".join(blocks) + footer
    if len(full_text) <= max_len:
        return full_text

    # If with descriptions exceeds 4096 chars, send full untruncated headlines without descriptions
    blocks_titles = []
    for label, items in grouped:
        lines = [f"<b>{label}</b>"]
        for title, _ in items:
            lines.append(f"▫️ {title}")
        blocks_titles.append("\n".join(lines))
    return safe_caption(f"{header}\n\n" + "\n\n".join(blocks_titles) + footer, max_len=max_len)


def build_daily_timeline_card(stories, date_str: str, time_str: str, out_path: str, hero_image=None):
    """Build a nightly 'Top 5 Events of Today' timeline card."""
    top5 = stories[:5]
    width = 1200
    header_h = 215
    hero_h = 320 if hero_image is not None else 0
    row_h = 135
    footer_h = 95
    height = header_h + hero_h + len(top5) * row_h + footer_h

    canvas = Image.new("RGB", (width, height), color="#070a14")
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / max(1, height)
        draw.line([(0, y), (width, y)], fill=(int(8 + 10 * ratio), int(12 + 16 * ratio), int(24 + 22 * (1 - ratio))))

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 44)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 23)
    font_badge = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 22)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 25)

    if os.path.exists(LOGO_PATH):
        logo_size = 110
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 240), width=3)
        canvas.paste(logo_circ, (70, 52), logo_circ)

    dm = ImageDraw.Draw(canvas)
    dm.text((width - 70, 58), fa("۵ رویداد مهم امروز"), fill="#ffd700", font=font_titr, anchor="ra")
    dm.text((width - 70, 126), fa(f"جمع‌بندی ویژه شبانه روز آنلاین - {date_str}، ساعت {time_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    dm.line([(70, 190), (width - 70, 190)], fill=(212, 175, 55, 190), width=2)

    cur_y = header_h
    if hero_image is not None:
        hx1, hy1, hx2, hy2 = 70, cur_y, width - 70, cur_y + 295
        hw, hh = hx2 - hx1, hy2 - hy1
        fitted = ImageOps.fit(hero_image, (hw, hh), method=Image.Resampling.LANCZOS).convert("RGB")
        mask_h = Image.new("L", (hw, hh), 0)
        ImageDraw.Draw(mask_h).rounded_rectangle([(0, 0), (hw, hh)], radius=18, fill=255)
        canvas.paste(fitted, (hx1, hy1), mask_h)
        ImageDraw.Draw(canvas).rounded_rectangle([(hx1, hy1), (hx2, hy2)], radius=18, outline=(212, 175, 55), width=2)
        cur_y = hy2 + 25

    line_x = width - 105
    if len(top5) > 1:
        ImageDraw.Draw(canvas).line([(line_x, cur_y + 35), (line_x, cur_y + (len(top5) - 1) * row_h + 35)], fill=(212, 175, 55, 160), width=3)

    for idx, (label, title, _) in enumerate(top5):
        ry = cur_y + idx * row_h
        ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(ov).rounded_rectangle([(70, ry), (width - 140, ry + row_h - 18)], radius=16, fill=(15, 23, 42, 220), outline=(212, 175, 55, 90), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
        dt = ImageDraw.Draw(canvas)
        dt.ellipse([line_x - 16, ry + 24, line_x + 16, ry + 56], fill="#ffd700", outline="#070a14", width=3)
        dt.text((line_x, ry + 40), fa(to_fa_nums(idx + 1)), fill="#070a14", font=font_badge, anchor="mm")
        dt.text((width - 165, ry + 16), fa(label), fill="#ffd700", font=font_badge, anchor="ra")
        for l_idx, wline in enumerate(wrap_fa_lines(title, max_chars=66)):
            dt.text((width - 165, ry + 48 + l_idx * 34), fa(wline), fill="#f8fafc", font=font_item, anchor="ra")

    draw_footer(canvas, width, height, "جمع‌بندی شبانه روز آنلاین - مرور سریع مهم‌ترین خبرهای روز")
    canvas.save(out_path, "JPEG", quality=96)


def send_telegram_media_group(token: str, chat_id: str, photo_paths: list, caption: str):
    """Send up to 10 separate visual cards together as a single Telegram album."""
    import time
    media = []
    files = {}
    for idx, p in enumerate(photo_paths[:10]):
        key = f"photo{idx}"
        entry = {"type": "photo", "media": f"attach://{key}"}
        if idx == 0 and caption:
            entry["caption"] = caption
            entry["parse_mode"] = "HTML"
        media.append(entry)
    for attempt in range(3):
        opened = []
        try:
            for idx, p in enumerate(photo_paths[:10]):
                f = open(p, "rb")
                opened.append(f)
                files[f"photo{idx}"] = f
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMediaGroup",
                data={"chat_id": chat_id, "media": json.dumps(media, ensure_ascii=False)},
                files=files,
                timeout=45,
            )
            res = r.json()
            print("Telegram sendMediaGroup:", res.get("ok"), res.get("description", ""))
            return res
        except Exception as exc:
            print(f"Telegram sendMediaGroup retry {attempt + 1}/3:", exc)
            if attempt < 2:
                time.sleep(3)
            else:
                raise
        finally:
            for f in opened:
                try:
                    f.close()
                except Exception:
                    pass


def send_telegram_message(token: str, chat_id: str, text: str):
    """Send an HTML text message (up to 4096 chars) to Telegram."""
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        },
        timeout=20,
    )
    print("Telegram sendMessage:", r.json().get("ok"))
    return r.json()


def safe_caption(caption: str, max_len: int = 1020) -> str:
    """Truncate caption body if needed while preserving the channel footer."""
    if len(caption) <= max_len:
        return caption
    footer_marker = "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    if footer_marker in caption:
        body = caption.split(footer_marker, 1)[0]
        avail = max_len - len(footer_marker) - 3
        if avail > 0:
            return body[:avail].rstrip() + "..." + footer_marker
    return caption[:max_len]


def send_telegram_photo(token, chat_id, photo_path, caption, emoji="🔥", reply_markup=None):
    import time
    data = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if reply_markup:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    res = {}
    for attempt in range(3):
        try:
            with open(photo_path, "rb") as f:
                r = requests.post(
                    f"https://api.telegram.org/bot{token}/sendPhoto",
                    data=data,
                    files={"photo": f},
                    timeout=30,
                )
            res = r.json()
            break
        except Exception as exc:
            print(f"Telegram sendPhoto retry {attempt + 1}/3:", exc)
            if attempt < 2:
                time.sleep(3)
            else:
                raise
    print("Telegram sendPhoto:", res.get("ok"), res.get("description", ""))
    if res.get("ok"):
        try:
            msg_id = res["result"]["message_id"]
            requests.post(
                f"https://api.telegram.org/bot{token}/setMessageReaction",
                json={"chat_id": chat_id, "message_id": msg_id, "reaction": [{"type": "emoji", "emoji": emoji}]},
                timeout=10,
            )
        except Exception:
            pass
    return res


def fetch_morning_data():
    """Fetch Tehran prayer times (Method 7 - University of Tehran) and Hijri date."""
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    tehran_dt = utc_now.astimezone(TEHRAN_TZ)
    gregorian_str = tehran_dt.strftime("%d %B %Y")
    hijri_str = ""
    timings = {
        "Fajr": "05:25",
        "Sunrise": "06:53",
        "Dhuhr": "11:53",
        "Sunset": "16:51",
        "Maghrib": "17:11",
        "Midnight": "23:52",
    }
    try:
        r = requests.get(
            "https://api.aladhan.com/v1/timingsByCity?city=Tehran&country=Iran&method=7",
            timeout=10,
        )
        if r.status_code == 200:
            data = r.json()["data"]
            raw_t = data["timings"]
            for k in timings:
                if k in raw_t:
                    timings[k] = raw_t[k].split(" ")[0]
            h = data["date"]["hijri"]
            h_month_num = int(h["month"]["number"])
            h_month_fa = HIJRI_MONTHS_FA.get(h_month_num, h["month"]["ar"])
            hijri_str = f"{to_fa_nums(h['day'])} {h_month_fa} {to_fa_nums(h['year'])}"
    except Exception as exc:
        print("Aladhan fetch error:", exc)
    return gregorian_str, hijri_str, timings


def fetch_tehran_weather():
    """Fetch Tehran min/max temp and precipitation from Open-Meteo (runs cleanly on GitHub Actions)."""
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast?latitude=35.6892&longitude=51.3890"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,weathercode"
            "&timezone=Asia%2FTehran&forecast_days=1",
            timeout=8,
        )
        if r.status_code == 200:
            d = r.json().get("daily", {})
            tmax = round(d["temperature_2m_max"][0])
            tmin = round(d["temperature_2m_min"][0])
            precip = float(d["precipitation_sum"][0])
            wcode = int(d["weathercode"][0])
            if wcode in (71, 73, 75, 77, 85, 86):
                cond = "برفی ❄️"
            elif wcode in (51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99):
                cond = "بارانی 🌧"
            elif wcode in (1, 2, 3, 45, 48):
                cond = "نیمه‌ابری تا ابری ⛅️"
            else:
                cond = "صاف تا آفتابی ☀️"
            return {"tmin": tmin, "tmax": tmax, "precip": precip, "cond": cond}
    except Exception as exc:
        print("Weather fetch error:", exc)
    return None


def build_morning_card(date_str, hijri_str, gregorian_str, timings, out_path):
    width, height = 1200, 740
    canvas = Image.new("RGB", (width, height), color="#060c18")
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / height
        draw.line([(0, y), (width, y)], fill=(int(6 + 14 * ratio), int(12 + 16 * ratio), int(24 + 26 * (1 - ratio * 0.3))))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([width - 360, -120, width + 220, 420], fill=(245, 158, 11, 45))
    draw_g.ellipse([-140, 120, 340, 560], fill=(14, 165, 233, 30))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 46)
    font_lg = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 32)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    font_en = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 24)

    if os.path.exists(LOGO_PATH):
        logo_size = 110
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 230), width=3)
        canvas.paste(logo_circ, (70, 45), logo_circ)

    draw_top = ImageDraw.Draw(canvas)
    draw_top.text((200, 55), fa("روز آنلاین"), fill="#ffffff", font=font_bold)
    draw_top.text((200, 102), "ROOZ ONLINE", fill="#d4af37", font=font_en)
    draw_top.text((width - 70, 52), fa("سلام صبح بخیر، تقویم روز"), fill="#ffd700", font=font_titr, anchor="ra")
    draw_top.line([(70, 175), (width - 70, 175)], fill="#d4af37", width=2)

    # 3 Date Cards (Shamsi, Hijri, Gregorian)
    card_y, card_h = 205, 130
    cw = 330
    gap = 35
    sx = (width - (3 * cw + 2 * gap)) // 2
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(ov)
    for idx in range(3):
        cx1 = sx + idx * (cw + gap)
        border = (212, 175, 55, 190) if idx == 2 else (56, 82, 130, 130)
        bg = (18, 36, 68, 235) if idx == 2 else (12, 24, 46, 235)
        draw_ov.rounded_rectangle([(cx1, card_y), (cx1 + cw, card_y + card_h)], radius=14, fill=bg, outline=border, width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")

    draw_d = ImageDraw.Draw(canvas)
    # Left: Gregorian
    draw_d.text((sx + cw // 2, card_y + 24), fa("تاریخ میلادی"), fill="#94a3b8", font=font_sub, anchor="ma")
    draw_d.text((sx + cw // 2, card_y + 72), gregorian_str, fill="#f8fafc", font=font_en, anchor="ma")
    # Center: Hijri
    cx_mid = sx + cw + gap
    draw_d.text((cx_mid + cw // 2, card_y + 24), fa("تاریخ قمری"), fill="#94a3b8", font=font_sub, anchor="ma")
    draw_d.text((cx_mid + cw // 2, card_y + 70), fa(hijri_str or "—"), fill="#f8fafc", font=font_sub, anchor="ma")
    # Right: Shamsi
    cx_right = sx + 2 * (cw + gap)
    draw_d.text((cx_right + cw // 2, card_y + 24), fa("تقویم رسمی خورشیدی"), fill="#ffd700", font=font_sub, anchor="ma")
    draw_d.text((cx_right + cw // 2, card_y + 68), fa(date_str), fill="#ffffff", font=font_bold, anchor="ma")

    # Prayer times section header
    draw_d.text((width - 70, 370), fa("اوقات شرعی به افق تهران"), fill="#e2e8f0", font=font_lg, anchor="ra")

    prayer_items = [
        ("نیمه‌شب شرعی", timings["Midnight"]),
        ("اذان مغرب", timings["Maghrib"]),
        ("غروب آفتاب", timings["Sunset"]),
        ("اذان ظهر", timings["Dhuhr"]),
        ("طلوع آفتاب", timings["Sunrise"]),
        ("اذان صبح", timings["Fajr"]),
    ]
    py, ph = 430, 145
    pw = 160
    pgap = 20
    psx = (width - (6 * pw + 5 * pgap)) // 2
    ov_p = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_p = ImageDraw.Draw(ov_p)
    for idx in range(6):
        px1 = psx + idx * (pw + pgap)
        draw_p.rounded_rectangle([(px1, py), (px1 + pw, py + ph)], radius=12, fill=(14, 26, 48, 235), outline=(212, 175, 55, 100), width=1)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_p).convert("RGB")
    draw_pt = ImageDraw.Draw(canvas)
    for idx, (label, tm) in enumerate(prayer_items):
        px1 = psx + idx * (pw + pgap)
        draw_pt.text((px1 + pw // 2, py + 28), fa(label), fill="#94a3b8", font=font_sub, anchor="ma")
        draw_pt.text((px1 + pw // 2, py + 82), fa(to_fa_nums(tm)), fill="#ffd700", font=font_lg, anchor="ma")

    draw_footer(canvas, width, height, "آغاز روز با تقویم رسمی و اوقات شرعی")
    canvas.save(out_path, "JPEG", quality=96)


def parse_price_int(price_str: str) -> int:
    digits = re.sub(r"[^\d]", "", to_en_nums(price_str))
    return int(digits) if digits else 0


def run_price_alert(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool, threshold_pct: float = 3.0, cooldown_minutes: int = 180):
    """Compare live rates against market_state.json and alert only on major swings (>= threshold_pct) with cooldown."""
    state_path = os.path.join(BASE_DIR, "market_state.json")
    items = fetch_market_items()
    if not items:
        print("No live market items fetched; skipping alert check.")
        return

    tracked_keys = ["طلای ۱۸ عیار", "سکه طرح جدید (امامی)", "دلار آزاد تهران", "تتر دیجیتال"]
    current_prices = {it["title"]: parse_price_int(it["price"]) for it in items if it["title"] in tracked_keys}

    prev_prices = {}
    last_alert_ts = 0.0
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                state_data = json.load(f)
                prev_prices = state_data.get("prices", {})
                last_alert_ts = float(state_data.get("last_alert_ts", 0.0) or 0.0)
        except Exception:
            prev_prices = {}

    now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    if last_alert_ts and (now_ts - last_alert_ts) < cooldown_minutes * 60:
        mins_left = int((cooldown_minutes * 60 - (now_ts - last_alert_ts)) // 60)
        print(f"Price alert in cooldown ({mins_left}m remaining). Skipping.")
        return

    if not prev_prices:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"updated_at": f"{date_str} {time_str}", "last_alert_ts": last_alert_ts, "prices": current_prices}, f, ensure_ascii=False, indent=2)
        print("Initialized market_state.json baseline:", current_prices)
        return

    alerts = []
    for title, cur_val in current_prices.items():
        prev_val = prev_prices.get(title, 0)
        if cur_val > 0 and prev_val > 0:
            diff_pct = ((cur_val - prev_val) / prev_val) * 100.0
            if abs(diff_pct) >= threshold_pct:
                alerts.append((title, prev_val, cur_val, diff_pct))

    if not alerts:
        print(f"Market calm (all changes < {threshold_pct}%). No alert sent.")
        return

    # Save new baseline and cooldown timestamp when alert triggers
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"updated_at": f"{date_str} {time_str}", "last_alert_ts": now_ts, "prices": current_prices}, f, ensure_ascii=False, indent=2)

    out_img = os.path.join(BASE_DIR, "output_alert.jpg")
    build_market_card(items, date_str, time_str, out_img)

    lines = [f"🚨 <b>هشدار فوری نوسان بازار | تغییر ناگهانی نرخ‌ها</b>\n\n▫️ {date_str} | ساعت {time_str}\n"]
    for title, prev_val, cur_val, diff_pct in alerts:
        direction = "جهش" if diff_pct > 0 else "ریزش"
        icon = "📈" if diff_pct > 0 else "📉"
        sign = "+" if diff_pct > 0 else "-"
        lines.append(
            f"{icon} <b>{title}:</b> {direction} {sign}{to_fa_nums(f'{abs(diff_pct):.2f}')}% "
            f"(از {to_fa_nums(f'{prev_val:,}')} به <b>{to_fa_nums(f'{cur_val:,}')} تومان</b>)"
        )
    lines.append("\n───────\nروز آنلاین 🆔 @RoozOnlineChannel")
    caption = "\n".join(lines)

    if not dry_run:
        send_telegram_photo(token, chat_id, out_img, caption, "🔥")
    else:
        print("Dry-run price alert triggered:", alerts)


BREAKING_KEYWORDS = [
    "فوری",
    "تعطیل",
    "تعطیلی",
    "زلزله",
    "یارانه",
    "بنزین",
    "مدارس",
    "آلودگی هوا",
    "ابلاغ شد",
    "تصویب شد",
    "استیضاح",
    "توافق",
    "هواشناسی",
    "سامانه بارشی",
    "برف",
    "کاهش دما",
    "هشدار نارنجی",
    "هشدار قرمز",
    "موشک",
    "شلیک",
    "پدافند",
    "سپاه",
    "تنگه هرمز",
    "رویارویی",
    "رزمایش",
]

BREAKING_PROTECT_TOPICS = ["ایران", "تهران", "موشک", "سپاه", "آمریکا", "تنگه هرمز", "پدافند"]

BREAKING_EXCLUDE_TOPICS = [
    "غزه",
    "نتانیاهو",
    "صهیونیست",
    "بایدن",
    "اوکراین",
    "حزب‌الله",
    "یمن",
    "سوریه",
    "طرز تهیه",
    "آشپزی",
    "شام",
    "ناهار",
    "صبحانه",
    "غذا",
    "دسر",
    "کیک",
    "خورشت",
    "خوشمزه",
    "بادمجان",
    "سبزیجات",
    "تعبیر خواب",
    "فال",
    "رژیم",
    "لاغری",
    "آرایش",
    "مدل لباس",
]


def wrap_fa_lines(text: str, max_chars: int = 38):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 <= max_chars:
            cur = f"{cur} {w}".strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:2]


def build_breaking_banner(category_fa: str, headline_fa: str, date_str: str, out_path: str, hero_image=None):
    width, height = 1200, 630
    if hero_image is not None:
        base_rgba = ImageOps.fit(hero_image, (width, height), method=Image.Resampling.LANCZOS).convert("RGBA")
        # Editorial dark obsidian gradient overlay so text on the right remains crisp
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        for x in range(width):
            ratio = x / width
            alpha = int(150 + 95 * ratio)
            od.line([(x, 0), (x, height)], fill=(9, 13, 22, alpha))
        canvas = Image.alpha_composite(base_rgba, overlay).convert("RGB")
    else:
        canvas = Image.new("RGB", (width, height), (9, 13, 22))
        draw = ImageDraw.Draw(canvas)
        for x in range(30, width, 36):
            for y in range(30, height, 36):
                draw.point((x, y), fill=(28, 38, 60))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([-120, -120, 420, 380], fill=(220, 38, 38, 48))
    draw_g.ellipse([width - 350, 80, width + 220, 560], fill=(245, 178, 36, 38))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 42)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 25)
    font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 30)

    if os.path.exists(LOGO_PATH):
        logo_size = 150
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((2, 2, logo_size - 4, logo_size - 4), outline=(212, 175, 55, 240), width=4)
        canvas.paste(logo_circ, (80, 120), logo_circ)

    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(ov)
    rx1, ry1, rx2, ry2 = width - 310, 75, width - 80, 130
    draw_ov.rounded_rectangle([(rx1, ry1), (rx2, ry2)], radius=12, fill=(220, 38, 38, 240), outline=(255, 200, 200, 180), width=1)
    draw_ov.ellipse([rx2 - 32, ry1 + 20, rx2 - 18, ry1 + 34], fill=(255, 255, 255, 255))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")

    draw_t = ImageDraw.Draw(canvas)
    draw_t.text((rx1 + 32, ry1 + 10), fa("خبر فوری"), fill="#ffffff", font=font_bold)
    draw_t.text((rx1 - 25, ry1 + 12), fa(category_fa), fill="#cbd5e1", font=font_sub, anchor="ra")

    lines = wrap_fa_lines(headline_fa, max_chars=36)
    for idx, ln in enumerate(lines):
        draw_t.text((width - 80, 175 + idx * 82), fa(ln), fill="#ffd700", font=font_titr, anchor="ra")

    draw_t.text((width - 80, 390), fa(date_str), fill="#94a3b8", font=font_sub, anchor="ra")
    draw_footer(canvas, width, height, "پوشش لحظه‌ای اخبار فوری")
    canvas.save(out_path, "JPEG", quality=96)


def run_breaking_watcher(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Watch authorized Iranian political/economic/social RSS feeds with multi-source/strict urgency filter."""
    seen_path = os.path.join(BASE_DIR, "seen_news.json")
    feeds = [
        ("دیپلماسی و سیاست", "irna", ["https://www.irna.ir/rss?tp=5"]),
        ("دیپلماسی و سیاست", "isna", ["https://www.isna.ir/rss?tp=14"]),
        ("دیپلماسی و سیاست", "mehr", ["https://www.mehrnews.com/rss?tp=7"]),
        ("اقتصاد و معیشت", "isna", ["https://www.isna.ir/rss?tp=34"]),
        ("اقتصاد و معیشت", "irna", ["https://www.irna.ir/rss?tp=20"]),
        ("اقتصاد و معیشت", "ecoiran", ["https://ecoiran.com/fa/feeds/"]),
        ("اقتصاد و معیشت", "tejaratnews", ["https://tejaratnews.com/feed"]),
        ("فناوری و هوش مصنوعی", "digiato", ["https://digiato.com/topic/tech/artificial-intelligence/feed"]),
        ("فناوری و هوش مصنوعی", "zoomit", ["https://www.zoomit.ir/feed/"]),
        ("اجتماعی و شهری", "isna", ["https://www.isna.ir/rss?tp=9"]),
        ("اجتماعی و شهری", "entekhab", ["https://www.entekhab.ir/fa/rss/allnews"]),
        ("اجتماعی و شهری", "khabaronline", ["https://www.khabaronline.ir/rss"]),
        ("اجتماعی و شهری", "asriran", ["https://www.asriran.com/fa/rss/allnews"]),
    ]
    headers = {"User-Agent": "Mozilla/5.0"}

    seen_list = []
    last_breaking_ts = 0.0
    is_first_init = not os.path.exists(seen_path)
    if not is_first_init:
        try:
            with open(seen_path, "r", encoding="utf-8") as f:
                sdata = json.load(f)
                seen_list = sdata.get("seen", [])
                last_breaking_ts = float(sdata.get("last_breaking_ts", 0.0) or 0.0)
        except Exception:
            seen_list = []

    now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    if last_breaking_ts and (now_ts - last_breaking_ts) < 90 * 60:
        mins_left = int((90 * 60 - (now_ts - last_breaking_ts)) // 60)
        print(f"Breaking news in cooldown ({mins_left}m remaining). Skipping.")
        return

    seen_set = set(seen_list)
    collected = []
    for cat, agency, urls in feeds:
        for url in urls:
            try:
                r = requests.get(url, headers=headers, timeout=10)
                if r.status_code != 200:
                    continue
                root = ET.fromstring(r.content)
                for item in root.findall(".//item")[:5]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or title).strip()
                    img_url = extract_rss_image_url(item)
                    desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
                    combined = f"{title} {desc}".lower()
                    if any(b in combined for b in BLOCKED_KEYWORDS) or not title:
                        continue
                    collected.append((cat, agency, title, desc, link, img_url))
                break
            except Exception as exc:
                print(f"Breaking RSS error ({url}):", exc)

    if is_first_init:
        init_seen = [c[4] for c in collected][-100:]
        with open(seen_path, "w", encoding="utf-8") as f:
            json.dump({"seen": init_seen}, f, ensure_ascii=False, indent=2)
        print(f"Initialized seen_news.json with {len(init_seen)} items.")
        return

    def count_agency_corroboration(target_title: str, target_agency: str) -> int:
        words = {w for w in re.findall(r"[\w‌]+", target_title) if len(w) >= 4}
        other_agencies = set()
        for _, ag, t, _, _, _ in collected:
            if ag != target_agency:
                t_words = {w for w in re.findall(r"[\w‌]+", t) if len(w) >= 4}
                if len(words & t_words) >= 3:
                    other_agencies.add(ag)
        return len(other_agencies)

    recent_seen_word_sets = [
        {w for w in re.findall(r"[\w‌]+", t) if len(w) >= 4}
        for t in seen_list[-40:]
        if not str(t).startswith("http")
    ]

    chosen = None
    for cat, agency, title, desc, link, img_url in collected:
        if link in seen_set or title in seen_set:
            continue
        t_words = {w for w in re.findall(r"[\w‌]+", title) if len(w) >= 4}
        if any(len(t_words & sw) >= 3 for sw in recent_seen_word_sets):
            continue
        if any(sk in f"{title} {desc}".lower() for sk in SPORTS_LEAK_KEYWORDS):
            continue
        is_protected = any(pr in title for pr in BREAKING_PROTECT_TOPICS)
        if not is_protected and any(ex in title for ex in BREAKING_EXCLUDE_TOPICS):
            continue
        has_urgent_kw = any(k in title for k in BREAKING_KEYWORDS)
        is_explicit_fouri = title.startswith(("فوری", "خبر فوری")) or "فوری |" in title or "فوری:" in title or "فوری/" in title
        is_public_emergency = any(k in title for k in ("تعطیل", "تعطیلی", "زلزله", "آلودگی هوا"))
        corroborated = count_agency_corroboration(title, agency) >= 1
        if is_explicit_fouri or is_public_emergency or (has_urgent_kw and corroborated):
            chosen = (cat, title, desc, link, img_url)
            break

    for _, _, title, _, link, _ in collected:
        if link not in seen_set:
            seen_list.append(link)
        if title not in seen_set:
            seen_list.append(title)
    seen_list = seen_list[-150:]

    with open(seen_path, "w", encoding="utf-8") as f:
        json.dump({"seen": seen_list, "last_breaking_ts": now_ts if chosen else last_breaking_ts}, f, ensure_ascii=False, indent=2)

    if not chosen:
        print("No new breaking headlines found.")
        return

    cat, title, desc, link, img_url = chosen
    short_desc = (desc[:260] + "...") if len(desc) > 260 else desc
    out_img = os.path.join(BASE_DIR, "output_breaking.jpg")
    hero_img = fetch_story_image(img_url=img_url, article_url=link)
    build_breaking_banner(cat, title, f"{date_str}، ساعت {time_str}", out_img, hero_image=hero_img)
    caption = (
        f"🚨 <b>فوری | {title}</b>\n\n"
        f"▫️ {cat} | {date_str}، ساعت {time_str}\n\n"
        f"{short_desc}\n\n"
        f"───────\n"
        f"روز آنلاین 🆔 @RoozOnlineChannel"
    )
    if not dry_run:
        send_telegram_photo(token, chat_id, out_img, safe_caption(caption), "🔥")
    else:
        print("Dry-run breaking news matched:", title)


AGENCY_FA_NAMES = {
    "irna": "ایرنا",
    "isna": "ایسنا",
    "mehr": "مهر",
    "asriran": "عصر ایران",
    "fararu": "فرارو",
    "khabaronline": "خبرآنلاین",
    "entekhab": "انتخاب",
    "digiato": "دیجیاتو",
    "zoomit": "زومیت",
    "euronews": "یورونیوز",
    "ecoiran": "اکوایران",
    "tejaratnews": "تجارت‌نیوز",
    "varzesh3": "ورزش سه",
}


def _load_pending_viral() -> dict:
    p = os.path.join(BASE_DIR, "pending_viral.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_pending_viral(data: dict):
    p = os.path.join(BASE_DIR, "pending_viral.json")
    # Keep at most 20 most recent pending items
    if len(data) > 20:
        keys = list(data.keys())[-20:]
        data = {k: data[k] for k in keys}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run_viral_hunter(token: str, admin_chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Find an engaging/viral story with a real quality photo and send to admin for approval."""
    if not dry_run and not admin_chat_id:
        print("ADMIN_CHAT_ID is required for viral approval workflow.")
        return

    seen_path = os.path.join(BASE_DIR, "seen_viral.json")
    seen_list = []
    if os.path.exists(seen_path):
        try:
            with open(seen_path, "r", encoding="utf-8") as f:
                seen_list = json.load(f).get("seen", [])
        except Exception:
            seen_list = []
    seen_set = set(seen_list)

    viral_feeds = [
        ("asriran", "https://www.asriran.com/fa/rss/allnews"),
        ("fararu", "https://fararu.com/fa/rss/allnews"),
        ("khabaronline", "https://www.khabaronline.ir/rss"),
        ("isna", "https://www.isna.ir/rss?tp=14"),
        ("digiato", "https://digiato.com/feed"),
        ("euronews", "https://parsi.euronews.com/rss"),
    ]
    viral_keywords = [
        "ویدئو", "ویدیو", "کلیپ", "حاشیه", "عجیب", "جالب", "پربازدید",
        "ماجرا", "واکنش", "رکورد", "کلنگ", "شوخی", "تصویر", "لحظه",
        "ترامپ", "ایلان ماسک", "باورنکردنی", "خبرساز",
    ]
    headers = {"User-Agent": "Mozilla/5.0"}
    candidates = []
    for agency, url in viral_feeds:
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for idx, item in enumerate(root.findall(".//item")[:15]):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                img_url = extract_rss_image_url(item)
                desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
                combined = f"{title} {desc}".lower()
                if not title or title in seen_set or link in seen_set:
                    continue
                if any(b in combined for b in BLOCKED_KEYWORDS):
                    continue
                kw_hits = sum(1 for k in viral_keywords if k in title or k in desc)
                score = kw_hits * 10 + max(0, 15 - idx) * 0.5 + (5 if img_url else 0)
                candidates.append((score, agency, title, desc, link, img_url))
        except Exception as exc:
            print(f"Viral RSS error ({url}):", exc)

    candidates.sort(key=lambda x: x[0], reverse=True)
    chosen = None
    hero_img = None
    for _, agency, title, desc, link, img_url in candidates[:12]:
        img = fetch_story_image(img_url=img_url, article_url=link)
        if img is not None:
            chosen = (agency, title, desc, link, img_url)
            hero_img = img
            break

    if not chosen or hero_img is None:
        print("No viral photo story found.")
        return

    agency, title, desc, link, img_url = chosen
    agency_fa = AGENCY_FA_NAMES.get(agency, agency)
    short_desc = (desc[:320] + "...") if len(desc) > 320 else desc
    caption = (
        f"🎬 <b>{title}</b>\n\n"
        f"{short_desc}\n\n"
        f"▫️ منبع: {agency_fa}\n\n"
        f"───────\n"
        f"روز آنلاین 🆔 @RoozOnlineChannel"
    )
    if dry_run:
        out_img = os.path.join(BASE_DIR, "output_viral.jpg")
        hero_img.save(out_img, "JPEG", quality=95)
        print("Dry-run viral story matched:", title, "| source:", agency_fa)
        return

    item_id = f"v{int(datetime.datetime.now().timestamp())}"
    pending = _load_pending_viral()
    pending[item_id] = {
        "type": "photo_url",
        "img_url": img_url,
        "link": link,
        "caption": safe_caption(caption),
    }
    _save_pending_viral(pending)

    seen_list.append(title)
    if link:
        seen_list.append(link)
    with open(seen_path, "w", encoding="utf-8") as f:
        json.dump({"seen": seen_list[-120:]}, f, ensure_ascii=False, indent=2)

    out_img = os.path.join(BASE_DIR, "output_viral.jpg")
    hero_img.save(out_img, "JPEG", quality=95)
    approval_kb = {
        "inline_keyboard": [[
            {"text": "✅ تأیید و انتشار در کانال", "callback_data": f"approve_viral:{item_id}"},
            {"text": "❌ رد کردن", "callback_data": f"reject_viral:{item_id}"},
        ]]
    }
    preview_cap = safe_caption(f"📩 <b>پیشنهاد انتشار (نیازمند تأیید شما):</b>\n\n{caption}")
    send_telegram_photo(token, admin_chat_id, out_img, preview_cap, reply_markup=approval_kb)


def run_photo_of_the_day(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Automatically pick one high-resolution journalistic photo story and publish it as Photo of the Day."""
    seen_path = os.path.join(BASE_DIR, "seen_photo_day.json")
    seen_list = []
    if os.path.exists(seen_path):
        try:
            with open(seen_path, "r", encoding="utf-8") as f:
                seen_list = json.load(f).get("seen", [])
        except Exception:
            seen_list = []
    seen_set = set(seen_list)

    photo_feeds = [
        ("irna", "https://www.irna.ir/rss?tp=1"),
        ("isna", "https://www.isna.ir/rss?tp=14"),
        ("mehr", "https://www.mehrnews.com/rss?tp=7"),
        ("asriran", "https://www.asriran.com/fa/rss/allnews"),
        ("fararu", "https://fararu.com/fa/rss/allnews"),
        ("khabaronline", "https://www.khabaronline.ir/rss"),
        ("digiato", "https://digiato.com/feed"),
    ]
    headers = {"User-Agent": "Mozilla/5.0"}
    candidates = []
    for agency, url in photo_feeds:
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:10]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                img_url = extract_rss_image_url(item)
                desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
                combined = f"{title} {desc}".lower()
                if not title or title in seen_set or link in seen_set:
                    continue
                if any(b in combined for b in BLOCKED_KEYWORDS):
                    continue
                candidates.append((agency, title, desc, link, img_url))
        except Exception as exc:
            print(f"Photo-day RSS error ({url}):", exc)

    chosen = None
    hero_img = None
    for agency, title, desc, link, img_url in candidates[:20]:
        img = fetch_story_image(img_url=img_url, article_url=link, min_width=800, min_height=450)
        if img is not None:
            chosen = (agency, title, desc, link)
            hero_img = img
            break

    if not chosen or hero_img is None:
        print("No high-res photo story found for Photo of the Day.")
        return

    agency, title, desc, link = chosen
    agency_fa = AGENCY_FA_NAMES.get(agency, agency)
    short_desc = (desc[:280] + "...") if len(desc) > 280 else desc
    caption = (
        f"📸 <b>قاب خبری روز | {title}</b>\n\n"
        f"<blockquote>{short_desc}</blockquote>\n\n"
        f"▫️ منبع: {agency_fa} | {date_str}\n\n"
        f"───────\n"
        f"روز آنلاین 🆔 @RoozOnlineChannel"
    )
    out_img = os.path.join(BASE_DIR, "output_photo_day.jpg")
    hero_img.save(out_img, "JPEG", quality=95)
    if dry_run:
        print("Dry-run photo_day matched:", title, "| source:", agency_fa)
        return

    send_telegram_photo(token, chat_id, out_img, safe_caption(caption), "❤️")
    seen_list.append(title)
    if link:
        seen_list.append(link)
    with open(seen_path, "w", encoding="utf-8") as f:
        json.dump({"seen": seen_list[-80:]}, f, ensure_ascii=False, indent=2)


def run_quote_of_the_day(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Build and publish a Quote of the Day visual card from today's top quoted news."""
    headers = {"User-Agent": "Mozilla/5.0"}
    feeds = [
        ("irna", "https://www.irna.ir/rss?tp=5"),
        ("isna", "https://www.isna.ir/rss?tp=14"),
        ("mehr", "https://www.mehrnews.com/rss?tp=7"),
        ("asriran", "https://www.asriran.com/fa/rss/allnews"),
    ]
    chosen = None
    for agency, url in feeds:
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:10]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                img_url = extract_rss_image_url(item)
                if not title or (":" not in title and "«" not in title):
                    continue
                if any(b in title.lower() for b in BLOCKED_KEYWORDS):
                    continue
                chosen = (agency, title, link, img_url)
                break
            if chosen:
                break
        except Exception:
            continue

    if not chosen:
        print("No quote headline found.")
        return

    agency, title, link, img_url = chosen
    hero_img = fetch_story_image(img_url=img_url, article_url=link, min_width=600, min_height=340)
    width, height = 1200, 680
    canvas = Image.new("RGB", (width, height), "#070a14")
    if hero_img is not None:
        bg = ImageOps.fit(hero_img, (width, height), method=Image.Resampling.LANCZOS).convert("RGBA")
        ov = Image.new("RGBA", (width, height), (7, 10, 20, 205))
        canvas = Image.alpha_composite(bg, ov).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 40)
    font_quote = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 34)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([(50, 45), (width - 50, height - 85)], radius=22, outline=(212, 175, 55), width=2)
    d.text((width - 85, 75), fa("💬 نقل‌قول روز"), fill="#ffd700", font=font_titr, anchor="ra")
    d.text((85, 85), fa(date_str), fill="#94a3b8", font=font_sub)
    d.line([(85, 145), (width - 85, 145)], fill=(212, 175, 55, 160), width=2)

    lines = wrap_fa_lines(title, max_chars=48)
    qy = 220
    for ln in lines:
        d.text((width - 90, qy), fa(ln), fill="#ffffff", font=font_quote, anchor="ra")
        qy += 64

    agency_fa = AGENCY_FA_NAMES.get(agency, agency)
    d.text((width - 90, height - 135), fa(f"منبع: {agency_fa}"), fill="#ffd700", font=font_sub, anchor="ra")
    draw_footer(canvas, width, height, "نقل‌قول برگزیده روز آنلاین")
    out_img = os.path.join(BASE_DIR, "output_quote.jpg")
    canvas.save(out_img, "JPEG", quality=95)
    if dry_run:
        print("Dry-run quote card generated:", out_img)
        return
    cap = f"💬 <b>نقل‌قول روز | {date_str}</b>\n\n«{title}»\n\n▫️ منبع: {agency_fa}\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    send_telegram_photo(token, chat_id, out_img, safe_caption(cap), "🔥")


def _apply_ambient_glow(canvas, primary_rgba=(212, 175, 55, 38), secondary_rgba=(59, 130, 246, 28)):
    """Apply soft obsidian ambient glow lighting to any card canvas."""
    w, h = canvas.size
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow)
    dg.ellipse([-120, -100, 480, 420], fill=primary_rgba)
    dg.ellipse([w - 420, h - 420, w + 140, h + 120], fill=secondary_rgba)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    return Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")


def run_stat_of_the_day(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Build and publish a market comparison infographic card from market_history.json."""
    hist_path = os.path.join(BASE_DIR, "market_history.json")
    if not os.path.exists(hist_path):
        print("No market_history.json for stat card.")
        return
    with open(hist_path, "r", encoding="utf-8") as f:
        hist = json.load(f)
    keys = sorted(hist.keys())
    if len(keys) < 2:
        print("Not enough history days for stat card.")
        return
    first_k, last_k = keys[0], keys[-1]
    first_d, last_d = hist[first_k], hist[last_k]
    rows = []
    for k, cur_v in last_d.items():
        old_v = first_d.get(k, 0)
        if old_v > 0 and cur_v > 0:
            pct = ((cur_v - old_v) / old_v) * 100.0
            rows.append((k, old_v, cur_v, pct))
    if not rows:
        return

    width, height = 1100, 760
    canvas = _apply_ambient_glow(Image.new("RGB", (width, height), "#070a14"))
    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 42)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    d = ImageDraw.Draw(canvas)
    d.text((width - 60, 50), fa("📊 آمار و مقایسه بازار"), fill="#ffd700", font=font_titr, anchor="ra")
    d.text((width - 60, 112), fa(f"تغییرات از {to_fa_nums(first_k)} تا {to_fa_nums(last_k)}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    d.line([(60, 165), (width - 60, 165)], fill="#d4af37", width=2)

    ry = 200
    for title, old_v, cur_v, pct in rows[:4]:
        col = (34, 197, 94) if pct > 0 else ((239, 68, 68) if pct < 0 else (148, 163, 184))
        d.rounded_rectangle([(60, ry), (width - 60, ry + 102)], radius=16, fill=(15, 23, 42), outline=(212, 175, 55, 100), width=1)
        d.text((width - 85, ry + 26), fa(title), fill="#ffffff", font=font_item, anchor="ra")
        d.text((85, ry + 26), fa(f"{'+' if pct > 0 else ''}{to_fa_nums(f'{pct:.1f}')}%"), fill=col, font=font_item)
        d.text((300, ry + 28), fa(f"{to_fa_nums(f'{cur_v:,}')} تومان"), fill="#ffd700", font=font_item)
        ry += 120

    draw_footer(canvas, width, height, "اینفوگرافیک آماری روز آنلاین")
    out_img = os.path.join(BASE_DIR, "output_stat.jpg")
    canvas.save(out_img, "JPEG", quality=95)
    if dry_run:
        print("Dry-run stat card generated:", out_img)
        return
    cap = f"📊 <b>آمار و مقایسه بازار | {date_str}</b>\n\n▫️ بازه: {to_fa_nums(first_k)} تا {to_fa_nums(last_k)}\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    send_telegram_photo(token, chat_id, out_img, safe_caption(cap), "🔥")


def run_sports_card(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Build and publish a dedicated Sports & Football digest card."""
    headers = {"User-Agent": "Mozilla/5.0"}
    feeds = [
        ("isna", "https://www.isna.ir/rss?tp=24"),
        ("irna", "https://www.irna.ir/rss?tp=14"),
        ("mehr", "https://www.mehrnews.com/rss?tp=9"),
        ("varzesh3", "https://www.varzesh3.com/rss/all"),
    ]
    headlines = []
    for _, url in feeds:
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:6]:
                t = (item.findtext("title") or "").strip()
                if t and t not in headlines and not any(b in t.lower() for b in BLOCKED_KEYWORDS):
                    headlines.append(t)
                if len(headlines) >= 5:
                    break
        except Exception:
            continue
        if len(headlines) >= 5:
            break

    if not headlines:
        print("No sports headlines found.")
        return

    width, height = 1200, 780
    canvas = _apply_ambient_glow(Image.new("RGB", (width, height), "#070a14"), primary_rgba=(249, 115, 22, 42), secondary_rgba=(212, 175, 55, 28))
    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 44)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    d = ImageDraw.Draw(canvas)
    d.text((width - 65, 50), fa("⚽️ بسته ویژه ورزش و فوتبال"), fill="#f97316", font=font_titr, anchor="ra")
    d.text((width - 65, 114), fa(f"{date_str}، ساعت {time_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    d.line([(65, 165), (width - 65, 165)], fill="#f97316", width=2)

    ry = 200
    for hl in headlines[:5]:
        d.rounded_rectangle([(65, ry), (width - 65, ry + 86)], radius=14, fill=(15, 23, 42), outline=(249, 115, 22, 110), width=1)
        d.ellipse([width - 102, ry + 36, width - 90, ry + 48], fill="#f97316")
        short_hl = (hl[:62] + "...") if len(hl) > 62 else hl
        d.text((width - 118, ry + 25), fa(short_hl), fill="#f8fafc", font=font_item, anchor="ra")
        ry += 100

    draw_footer(canvas, width, height, "پوشش ویژه ورزش و فوتبال روز آنلاین")
    out_img = os.path.join(BASE_DIR, "output_sports.jpg")
    canvas.save(out_img, "JPEG", quality=95)
    if dry_run:
        print("Dry-run sports card generated:", out_img)
        return
    cap = f"⚽️ <b>بسته ویژه ورزش و فوتبال | {date_str}</b>\n\n" + "\n".join(f"▫️ {h}" for h in headlines[:5]) + "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    send_telegram_photo(token, chat_id, out_img, safe_caption(cap), "🔥")


def run_weekend_weather(token: str, chat_id: str, date_str: str, dry_run: bool):
    """Build and publish a Weekend Weather card for major Iranian cities."""
    cities = [
        ("تهران", 35.6892, 51.3890),
        ("مشهد", 36.2605, 59.6168),
        ("اصفهان", 32.6546, 51.6680),
        ("شیراز", 29.5918, 52.5837),
        ("تبریز", 38.0962, 46.2738),
        ("کیش", 26.5578, 53.9801),
    ]
    rows = []
    for name, lat, lon in cities:
        try:
            r = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lat, "longitude": lon, "daily": "temperature_2m_max,temperature_2m_min", "timezone": "Asia/Tehran", "forecast_days": 2},
                timeout=8,
            ).json()
            daily = r.get("daily", {})
            tmax = round(daily["temperature_2m_max"][1])
            tmin = round(daily["temperature_2m_min"][1])
            rows.append((name, tmin, tmax))
        except Exception:
            continue
    if not rows:
        print("No weekend weather fetched.")
        return

    width, height = 1100, 820
    canvas = _apply_ambient_glow(Image.new("RGB", (width, height), "#070a14"), primary_rgba=(56, 189, 248, 42), secondary_rgba=(212, 175, 55, 26))
    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 42)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 24)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)
    d = ImageDraw.Draw(canvas)
    d.text((width - 60, 50), fa("🌤 هوای آخر هفته کلان‌شهرها"), fill="#38bdf8", font=font_titr, anchor="ra")
    d.text((width - 60, 112), fa(f"پیش‌بینی فردا | {date_str}"), fill="#cbd5e1", font=font_sub, anchor="ra")
    d.line([(60, 165), (width - 60, 165)], fill="#38bdf8", width=2)

    ry = 195
    for name, tmin, tmax in rows:
        d.rounded_rectangle([(60, ry), (width - 60, ry + 82)], radius=14, fill=(15, 23, 42), outline=(56, 189, 248, 100), width=1)
        d.text((width - 85, ry + 22), fa(name), fill="#ffffff", font=font_item, anchor="ra")
        d.text((85, ry + 22), fa(f"کمینه {to_fa_nums(tmin)}°  |  بیشینه {to_fa_nums(tmax)}°"), fill="#38bdf8", font=font_item)
        ry += 94

    draw_footer(canvas, width, height, "پیش‌بینی هوای آخر هفته روز آنلاین")
    out_img = os.path.join(BASE_DIR, "output_weather.jpg")
    canvas.save(out_img, "JPEG", quality=95)
    if dry_run:
        print("Dry-run weekend weather card generated:", out_img)
        return
    cap = f"🌤 <b>هوای آخر هفته کلان‌شهرها | {date_str}</b>\n\n" + "\n".join(f"▫️ {n}: کمینه {to_fa_nums(mn)}° / بیشینه {to_fa_nums(mx)}°" for n, mn, mx in rows) + "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    send_telegram_photo(token, chat_id, out_img, safe_caption(cap), "❤️")


def send_telegram_animation(token: str, chat_id: str, gif_path: str, caption: str):
    """Send an animated GIF (autoplay motion card) to Telegram."""
    with open(gif_path, "rb") as f:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendAnimation",
            data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
            files={"animation": f},
            timeout=30,
        )
    res = r.json()
    print("Telegram sendAnimation:", res.get("ok"))
    return res


def run_motion_reel(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Build and publish a 5-second animated motion-graphic market reel (GIF)."""
    items = fetch_market_items()
    if not items:
        print("No market items for motion reel.")
        return

    tracked = [it for it in items if it["title"] in ("طلای ۱۸ عیار", "سکه طرح جدید (امامی)", "دلار آزاد تهران", "تتر دیجیتال")][:4]
    if not tracked:
        tracked = items[:4]

    width, height = 960, 620
    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 36)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 20)
    font_item = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 26)
    font_num = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 28)

    frames = []
    total_frames = 16
    for f_idx in range(total_frames):
        canvas = Image.new("RGB", (width, height), "#070a14")
        d = ImageDraw.Draw(canvas)
        # Pulsing LIVE dot
        pulse_r = 8 if f_idx % 2 == 0 else 5
        d.ellipse([70 - pulse_r, 56 - pulse_r, 70 + pulse_r, 56 + pulse_r], fill="#ef4444")
        d.text((90, 42), "LIVE", fill="#ef4444", font=font_sub)
        d.text((width - 55, 38), fa("⚡ نبض لحظه‌ای بازار"), fill="#ffd700", font=font_titr, anchor="ra")
        d.text((width - 55, 92), fa(f"{date_str} | ساعت {time_str}"), fill="#94a3b8", font=font_sub, anchor="ra")
        d.line([(55, 136), (width - 55, 136)], fill="#d4af37", width=2)

        visible_count = min(len(tracked), 1 + f_idx // 2)
        ry = 162
        for idx in range(visible_count):
            it = tracked[idx]
            is_new = (idx == visible_count - 1 and f_idx < 8)
            border = (255, 215, 0) if is_new else (50, 75, 120)
            d.rounded_rectangle([(55, ry), (width - 55, ry + 86)], radius=14, fill=(15, 23, 42), outline=border, width=2 if is_new else 1)
            col = (34, 197, 94) if it["trend"] == "up" else ((239, 68, 68) if it["trend"] == "down" else (148, 163, 184))
            d.text((width - 80, ry + 24), fa(it["title"]), fill="#ffffff", font=font_item, anchor="ra")
            d.text((80, ry + 22), fa(f"{it['price']} {it['unit']}"), fill="#ffd700", font=font_num)
            d.text((370, ry + 26), fa(it["change"]), fill=col, font=font_sub)
            ry += 102

        draw_footer(canvas, width, height, "موشن‌گرافیک لحظه‌ای روز آنلاین")
        frames.append(canvas.convert("P", palette=Image.Palette.ADAPTIVE))

    out_gif = os.path.join(BASE_DIR, "output_motion.gif")
    frames[0].save(out_gif, save_all=True, append_images=frames[1:], duration=280, loop=0, optimize=True)
    if dry_run:
        print("Dry-run motion reel generated:", out_gif)
        return

    cap = f"⚡ <b>موشن‌گرافیک نبض بازار | {date_str}</b>\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
    send_telegram_animation(token, chat_id, out_gif, safe_caption(cap))


def run_daily_report(token: str, chat_id: str, admin_chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Send a private nightly growth & status report to the channel admin."""
    if not dry_run and not admin_chat_id:
        raise RuntimeError("ADMIN_CHAT_ID environment variable is required for report mode.")

    stats_path = os.path.join(BASE_DIR, "channel_stats.json")
    cur_count = None
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getChatMemberCount", params={"chat_id": chat_id}, timeout=10)
        if r.json().get("ok"):
            cur_count = int(r.json()["result"])
    except Exception as exc:
        print("getChatMemberCount error:", exc)

    prev_count = None
    if os.path.exists(stats_path):
        try:
            with open(stats_path, "r", encoding="utf-8") as f:
                prev_count = json.load(f).get("subscribers")
        except Exception:
            prev_count = None

    if cur_count is not None:
        with open(stats_path, "w", encoding="utf-8") as f:
            json.dump({"updated_at": f"{date_str} {time_str}", "subscribers": cur_count}, f, ensure_ascii=False, indent=2)

    recent_views = []
    try:
        r_pub = requests.get("https://t.me/s/RoozOnlineChannel", timeout=10)
        parts = r_pub.text.split("tgme_widget_message_views")
        gt, lt = chr(62), chr(60)
        recent_views = [p.split(gt, 1)[1].split(lt, 1)[0].strip() for p in parts[1:] if gt in p and lt in p][-5:]
    except Exception as exc:
        print("Public view check error:", exc)

    growth_str = "ثبت اولیه آمار"
    if cur_count is not None and prev_count is not None:
        diff = cur_count - prev_count
        if diff > 0:
            growth_str = f"+{to_fa_nums(diff)} عضو جدید 📈"
        elif diff < 0:
            growth_str = f"{to_fa_nums(diff)} نفر 📉"
        else:
            growth_str = "بدون تغییر (۰) ⚖️"

    count_display = to_fa_nums(cur_count) if cur_count is not None else "نامشخص"
    views_display = "، ".join(to_fa_nums(v) for v in recent_views) if recent_views else "در حال جمع‌آوری"

    msg = (
        f"📊 <b>گزارش شبانه مدیریت کانال روز آنلاین</b>\n\n"
        f"📅 {date_str} | ساعت {time_str}\n\n"
        f"👥 <b>تعداد کل اعضا:</b> {count_display} نفر\n"
        f"📈 <b>رشد نسبت به گزارش قبل:</b> {growth_str}\n"
        f"👁 <b>بازدید ۵ پست اخیر:</b> {views_display}\n\n"
        f"🤖 <b>وضعیت سیستم‌های خودکار:</b>\n"
        f"▫️ انتشار زمان‌بندی‌شده (۷:۳۰، ۱۱، ۱۷، ۲۱): فعال ✅\n"
        f"▫️ رادار نوسان بازار (هر ۳۰ دقیقه): فعال ✅\n"
        f"▫️ رصدگر خبر فوری (هر ۳۰ دقیقه): فعال ✅\n\n"
        f"───────\n"
        f"ارسال اختصاصی برای ادمین 🆔 @RoozOnline_NewsBot"
    )

    if dry_run:
        print("Dry-run report:\n", msg)
        return

    r_send = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": admin_chat_id, "text": msg, "parse_mode": "HTML"},
        timeout=15,
    )
    print("Admin report sent:", r_send.json().get("ok"))


POLL_BANK = [
    {
        "question": "📊 به نظر شما روند بازار طلا و سکه در هفته جاری چگونه خواهد بود؟",
        "options": ["📈 صعودی و افزایشی", "📉 نزولی و اصلاحی", "⚖️ نوسان محدود و آرام", "🤔 منتظر اخبار سیاسی و اقتصادی"],
    },
    {
        "question": "📰 در کانال‌های خبری، کدام بخش برایتان جذاب‌تر و کاربردی‌تر است؟",
        "options": ["💰 نبض لحظه‌ای طلا، سکه و دلار", "🚨 اخبار فوری و تعطیلی‌ها", "🏛 دیپلماسی و سیاست", "⚽️ ورزش و فوتبال"],
    },
    {
        "question": "🏦 در شرایط فعلی بازار، کدام گزینه را برای حفظ ارزش سرمایه مناسب‌تر می‌دانید؟",
        "options": ["🪙 سکه و طلای آب‌شده", "💵 دلار یا تتر", "📈 بورس و صندوق‌های درآمد ثابت", "🏠 ملک یا خودرو"],
    },
    {
        "question": "⏰ بهترین زمان برای مطالعه جمع‌بندی اخبار روز از نظر شما چه ساعتی است؟",
        "options": ["☀️ صبح زود (۷:۳۰ تا ۹)", "🕛 ظهر (۱۲ تا ۱۴)", "🌆 عصر (۱۷ تا ۱۹)", "🌙 شب (۲۱ تا ۲۳)"],
    },
]


def _build_smart_topic_poll():
    """Generate a topic-aware poll from today's hot news if a strong theme matches."""
    try:
        stories = fetch_rss_news() or []
        all_titles = " ".join(s[1] for s in stories if isinstance(s, (tuple, list)) and len(s) > 1)
    except Exception:
        all_titles = ""

    topic_polls = [
        (["طلا", "سکه", "دلار", "ارز"], {
            "question": "با توجه به نوسانات امروز بازار، پیش‌بینی شما برای روند طلا و دلار در ادامه هفته چیست؟",
            "options": ["📈 ادامه روند صعودی", "📉 اصلاح و کاهش قیمت", "⚖️ نوسان محدود و ثبات", "🔍 منتظر سیگنال جدید"],
        }),
        (["پرسپولیس", "استقلال", "سپاهان", "تراکتور", "فوتبال", "لیگ"], {
            "question": "به نظر شما جذاب‌ترین اتفاق ورزشی امروز و این هفته فوتبال ایران کدام است؟",
            "options": ["⚽️ رقابت مدعیان قهرمانی لیگ", "🏆 عملکرد لژیونرها و تیم ملی", "⚖️ حواشی داوری و VAR", "🔥 نقل‌وانتقالات و مربیان"],
        }),
        (["هوش مصنوعی", "انویدیا", "مایکروسافت", "آنتروپیک", "فناوری"], {
            "question": "با سرعت رشد هوش مصنوعی در خبرهای امروز، بیشترین تأثیر آن را در چه بخشی می‌بینید؟",
            "options": ["💼 بازار کار و مشاغل", "📱 ابزارهای روزمره و آموزش", "🛡 امنیت سایبری و داده", "🚀 اقتصاد و سرمایه‌گذاری"],
        }),
        (["خودرو", "بنزین", "مسکن", "بورس"], {
            "question": "مهم‌ترین دغدغه اقتصادی شما در روزهای اخیر کدام بخش بوده است؟",
            "options": ["🚗 قیمت خودرو", "📈 وضعیت بورس و سهام", "🏠 هزینه مسکن و اجاره", "🛒 قیمت کالاهای اساسی"],
        }),
    ]
    for keywords, poll_obj in topic_polls:
        if any(k in all_titles for k in keywords):
            return poll_obj
    return None


def run_poll(token: str, chat_id: str, dry_run: bool):
    """Send a native interactive Telegram poll and rotate index in poll_state.json."""
    state_path = os.path.join(BASE_DIR, "poll_state.json")
    idx = 0
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                idx = int(json.load(f).get("next_index", 0))
        except Exception:
            idx = 0

    poll = _build_smart_topic_poll() or POLL_BANK[idx % len(POLL_BANK)]
    next_idx = (idx + 1) % len(POLL_BANK)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"next_index": next_idx}, f, ensure_ascii=False, indent=2)

    if dry_run:
        print("Dry-run poll:", poll["question"], poll["options"])
        return

    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendPoll",
        json={
            "chat_id": chat_id,
            "question": poll["question"],
            "options": [{"text": opt} for opt in poll["options"]],
            "is_anonymous": True,
            "allows_multiple_answers": False,
        },
        timeout=15,
    )
    print("SendPoll response:", r.json().get("ok"), r.json().get("description", ""))


def archive_market_snapshot(j_date_key: str):
    """Fetch live rates and store daily snapshot in market_history.json."""
    hist_path = os.path.join(BASE_DIR, "market_history.json")
    items = fetch_market_items()
    if not items:
        return None, None
    tracked = ["طلای ۱۸ عیار", "سکه طرح جدید (امامی)", "دلار آزاد تهران", "تتر دیجیتال"]
    snap = {it["title"]: parse_price_int(it["price"]) for it in items if it["title"] in tracked}

    history = {}
    if os.path.exists(hist_path):
        try:
            with open(hist_path, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = {}

    history[j_date_key] = snap
    # Keep last 30 days
    sorted_keys = sorted(history.keys())[-30:]
    history = {k: history[k] for k in sorted_keys}
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
    return history, items


def build_weekly_chart_card(rows, start_date: str, end_date: str, out_path: str):
    width, height = 1100, 960
    canvas = Image.new("RGB", (width, height), (9, 13, 22))
    draw = ImageDraw.Draw(canvas)
    for x in range(30, width, 36):
        for y in range(30, height, 36):
            draw.point((x, y), fill=(28, 38, 60))

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_g = ImageDraw.Draw(glow)
    draw_g.ellipse([width - 320, -100, width + 250, 400], fill=(245, 178, 36, 38))
    draw_g.ellipse([-120, 80, 360, 560], fill=(30, 64, 175, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    font_titr = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 38)
    font_num = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 30)
    font_title = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Medium.ttf"), 28)
    font_bold = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 30)
    font_sub = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Regular.ttf"), 22)
    font_en = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 20)

    draw_top = ImageDraw.Draw(canvas)
    draw_top.text((width - 60, 52), fa("کارنامه هفتگی طلا، سکه و دلار"), fill="#ffd700", font=font_titr, anchor="ra")
    if os.path.exists(LOGO_PATH):
        logo_size = 85
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (logo_size, logo_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo_size, logo_size), fill=255)
        logo_circ = Image.new("RGBA", (logo_size, logo_size), (0, 0, 0, 0))
        logo_circ.paste(logo, (0, 0), mask)
        ImageDraw.Draw(logo_circ).ellipse((1, 1, logo_size - 2, logo_size - 2), outline=(212, 175, 55, 220), width=3)
        canvas.paste(logo_circ, (60, 45), logo_circ)

    draw_top.text((160, 52), fa("روز آنلاین"), fill="#ffffff", font=font_bold)
    draw_top.text((160, 95), "ROOZ ONLINE", fill="#d4af37", font=font_en)
    draw_top.line([(60, 150), (width - 60, 150)], fill="#d4af37", width=2)

    draw_top.text((width // 2, 180), fa(f"مقایسه بازه {to_fa_nums(start_date)} تا {to_fa_nums(end_date)}"), fill="#cbd5e1", font=font_sub, anchor="ma")

    start_y, row_h, row_gap = 240, 130, 22
    for idx, (title, old_v, new_v, diff_pct) in enumerate(rows):
        ry = start_y + idx * (row_h + row_gap)
        rx1, rx2 = 60, width - 60
        ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ind_col = (34, 197, 94) if diff_pct > 0 else ((239, 68, 68) if diff_pct < 0 else (148, 163, 184))
        ImageDraw.Draw(ov).rounded_rectangle([(rx1, ry), (rx2, ry + row_h)], radius=14, fill=(14, 25, 48, 235), outline=(50, 75, 120, 120), width=1)
        ImageDraw.Draw(ov).rounded_rectangle([(rx1 + 10, ry + 18), (rx1 + 16, ry + row_h - 18)], radius=3, fill=ind_col)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")

        d_item = ImageDraw.Draw(canvas)
        d_item.text((rx2 - 28, ry + 26), fa(title), fill="#ffffff", font=font_title, anchor="ra")
        d_item.text((rx2 - 28, ry + 76), fa(f"ابتدای هفته: {to_fa_nums(f'{old_v:,}')} تومان"), fill="#94a3b8", font=font_sub, anchor="ra")
        d_item.text((rx1 + 290, ry + 42), fa(f"{to_fa_nums(f'{new_v:,}')} تومان"), fill="#f8fafc", font=font_num)

        sign = "+" if diff_pct > 0 else ("-" if diff_pct < 0 else "")
        pct_str = f"({sign}{to_fa_nums(f'{abs(diff_pct):.2f}')}%)"
        d_item.text((rx1 + 45, ry + 46), fa(pct_str), fill=ind_col, font=font_bold)

    draw_footer(canvas, width, height, "گزارش تحلیلی هفتگی بازار")
    canvas.save(out_path, "JPEG", quality=96)


def run_weekly_chart(token: str, chat_id: str, date_str: str, dry_run: bool):
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    tehran_dt = utc_now.astimezone(TEHRAN_TZ)
    j_now = jdatetime.datetime.fromgregorian(datetime=tehran_dt.replace(tzinfo=None))
    today_key = f"{j_now.year:04d}/{j_now.month:02d}/{j_now.day:02d}"

    history, _ = archive_market_snapshot(today_key)
    if not history or len(history) < 2:
        print("Not enough historical days yet (need >= 2 days in market_history.json).")
        return

    keys = sorted(history.keys())
    start_key = keys[max(0, len(keys) - 7)]
    end_key = keys[-1]
    start_snap = history[start_key]
    end_snap = history[end_key]

    rows = []
    for title in ["طلای ۱۸ عیار", "سکه طرح جدید (امامی)", "دلار آزاد تهران", "تتر دیجیتال"]:
        old_v = start_snap.get(title, 0)
        new_v = end_snap.get(title, 0)
        if old_v > 0 and new_v > 0:
            diff_pct = ((new_v - old_v) / old_v) * 100.0
            rows.append((title, old_v, new_v, diff_pct))

    if not rows:
        print("No matching items for weekly chart.")
        return

    out_img = os.path.join(BASE_DIR, "output_weekly_chart.jpg")
    build_weekly_chart_card(rows, start_key, end_key, out_img)
    lines = [f"📊 <b>کارنامه هفتگی بازار | جمع‌بندی نوسانات</b>\n\n▫️ بازه {to_fa_nums(start_key)} تا {to_fa_nums(end_key)}\n"]
    for title, old_v, new_v, diff_pct in rows:
        icon = "📈" if diff_pct > 0 else ("📉" if diff_pct < 0 else "⚖️")
        sign = "+" if diff_pct > 0 else ("-" if diff_pct < 0 else "")
        lines.append(f"{icon} <b>{title}:</b> {to_fa_nums(f'{new_v:,}')} تومان ({sign}{to_fa_nums(f'{abs(diff_pct):.2f}')}%)")
    lines.append("\n───────\nروز آنلاین 🆔 @RoozOnlineChannel")
    caption = "\n".join(lines)

    if not dry_run:
        send_telegram_photo(token, chat_id, out_img, caption, "🔥")
    else:
        print("Dry-run weekly chart generated:", out_img)


def run_admin_commands(token: str, chat_id: str, admin_chat_id: str, date_str: str, time_str: str, dry_run: bool):
    """Poll Telegram getUpdates for commands sent privately by ADMIN_CHAT_ID."""
    if not admin_chat_id:
        return
    offset_path = os.path.join(BASE_DIR, "bot_offset.json")
    offset = 0
    if os.path.exists(offset_path):
        try:
            with open(offset_path, "r", encoding="utf-8") as f:
                offset = int(json.load(f).get("offset", 0))
        except Exception:
            offset = 0

    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"offset": offset, "timeout": 5}, timeout=10)
        updates = r.json().get("result", [])
    except Exception as exc:
        print("getUpdates error:", exc)
        return

    if not updates:
        return

    max_uid = offset
    for upd in updates:
        uid = upd.get("update_id", 0)
        if uid >= max_uid:
            max_uid = uid + 1

        cb = upd.get("callback_query")
        if cb:
            cb_sender = str(cb.get("from", {}).get("id", ""))
            cb_data = cb.get("data", "")
            cb_id = cb.get("id", "")
            cb_msg = cb.get("message") or {}
            cb_msg_id = cb_msg.get("message_id")
            if cb_sender == str(admin_chat_id) and not dry_run:
                if cb_data.startswith("approve_viral:"):
                    item_id = cb_data.split(":", 1)[1]
                    pending = _load_pending_viral()
                    entry = pending.pop(item_id, None)
                    _save_pending_viral(pending)
                    if entry:
                        ok_pub = False
                        if entry.get("type") == "photo" and entry.get("file_id"):
                            r_p = requests.post(
                                f"https://api.telegram.org/bot{token}/sendPhoto",
                                data={"chat_id": chat_id, "photo": entry["file_id"], "caption": entry["caption"], "parse_mode": "HTML"},
                                timeout=20,
                            )
                            ok_pub = bool(r_p.json().get("ok"))
                        elif entry.get("type") == "video" and entry.get("file_id"):
                            r_v = requests.post(
                                f"https://api.telegram.org/bot{token}/sendVideo",
                                data={"chat_id": chat_id, "video": entry["file_id"], "caption": entry["caption"], "parse_mode": "HTML"},
                                timeout=30,
                            )
                            ok_pub = bool(r_v.json().get("ok"))
                        elif entry.get("type") == "photo_url":
                            img = fetch_story_image(img_url=entry.get("img_url", ""), article_url=entry.get("link", ""))
                            if img is not None:
                                tmp_path = os.path.join(BASE_DIR, "output_viral_pub.jpg")
                                img.save(tmp_path, "JPEG", quality=95)
                                res = send_telegram_photo(token, chat_id, tmp_path, entry["caption"], "🔥")
                                ok_pub = bool(res.get("ok"))
                        ans_txt = "✅ در کانال منتشر شد!" if ok_pub else "⚠️ خطا در انتشار!"
                        requests.post(f"https://api.telegram.org/bot{token}/answerCallbackQuery", data={"callback_query_id": cb_id, "text": ans_txt}, timeout=10)
                        if cb_msg_id:
                            requests.post(f"https://api.telegram.org/bot{token}/editMessageReplyMarkup", data={"chat_id": admin_chat_id, "message_id": cb_msg_id, "reply_markup": json.dumps({"inline_keyboard": []})}, timeout=10)
                            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": ans_txt}, timeout=10)
                    else:
                        requests.post(f"https://api.telegram.org/bot{token}/answerCallbackQuery", data={"callback_query_id": cb_id, "text": "این مورد قبلاً پردازش شده است."}, timeout=10)
                elif cb_data.startswith("reject_viral:"):
                    item_id = cb_data.split(":", 1)[1]
                    pending = _load_pending_viral()
                    pending.pop(item_id, None)
                    _save_pending_viral(pending)
                    requests.post(f"https://api.telegram.org/bot{token}/answerCallbackQuery", data={"callback_query_id": cb_id, "text": "❌ رد شد."}, timeout=10)
                    if cb_msg_id:
                        requests.post(f"https://api.telegram.org/bot{token}/editMessageReplyMarkup", data={"chat_id": admin_chat_id, "message_id": cb_msg_id, "reply_markup": json.dumps({"inline_keyboard": []})}, timeout=10)
                        requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": "❌ پیش‌نویس لغو شد."}, timeout=10)
            continue

        msg = upd.get("message") or {}
        sender_id = str(msg.get("chat", {}).get("id", ""))
        if sender_id != str(admin_chat_id):
            continue

        # Handle direct photo or video sent by admin for formatted channel publishing
        if (msg.get("photo") or msg.get("video")) and not dry_run:
            raw_cap = (msg.get("caption") or "").strip()
            footer_sig = "روز آنلاین 🆔 @RoozOnlineChannel"
            formatted_cap = raw_cap if footer_sig in raw_cap else (f"{raw_cap}\n\n───────\n{footer_sig}" if raw_cap else f"───────\n{footer_sig}")
            formatted_cap = safe_caption(formatted_cap)
            item_id = f"m{uid}"
            pending = _load_pending_viral()
            if msg.get("photo"):
                file_id = msg["photo"][-1]["file_id"]
                pending[item_id] = {"type": "photo", "file_id": file_id, "caption": formatted_cap}
                endpoint, field = "sendPhoto", "photo"
            else:
                file_id = msg["video"]["file_id"]
                pending[item_id] = {"type": "video", "file_id": file_id, "caption": formatted_cap}
                endpoint, field = "sendVideo", "video"
            _save_pending_viral(pending)
            approval_kb = {
                "inline_keyboard": [[
                    {"text": "✅ تأیید و انتشار در کانال", "callback_data": f"approve_viral:{item_id}"},
                    {"text": "❌ لغو", "callback_data": f"reject_viral:{item_id}"},
                ]]
            }
            requests.post(
                f"https://api.telegram.org/bot{token}/{endpoint}",
                data={
                    "chat_id": admin_chat_id,
                    field: file_id,
                    "caption": safe_caption(f"📩 <b>پیش‌نمایش پست ارسالی شما:</b>\n\n{formatted_cap}"),
                    "parse_mode": "HTML",
                    "reply_markup": json.dumps(approval_kb, ensure_ascii=False),
                },
                timeout=20,
            )
            continue

        text = (msg.get("text") or "").strip().lower()
        if not text:
            continue

        print(f"Processing admin command: {text}")
        if dry_run:
            continue

        if text.startswith("/help") or text.startswith("/start"):
            help_msg = (
                "🤖 <b>دستورات کنترل از راه دور روز آنلاین:</b>\n\n"
                "▫️ /stats — دریافت آمار لحظه‌ای اعضا و بازدیدها\n"
                "▫️ /market — انتشار فوری کارت جدید قیمت طلا و ارز\n"
                "▫️ /news — انتشار فوری بسته اخبار روز\n"
                "▫️ /poll — ارسال نظرسنجی جدید در کانال\n"
                "▫️ /morning — ارسال کارت تقویم و اوقات شرعی\n"
                "▫️ /viral — پیشنهاد یک خبر وایرال عکس‌دار برای تأیید\n"
                "▫️ ارسال مستقیم عکس یا ویدیو — ساخت پیش‌نمایش رسمی و انتشار با تأیید شما\n\n"
                "<i>(دستورات حداکثر ظرف ۱۵ تا ۳۰ دقیقه پردازش می‌شوند)</i>"
            )
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": help_msg, "parse_mode": "HTML"}, timeout=10)
        elif text.startswith("/stats"):
            run_daily_report(token, chat_id, admin_chat_id, date_str, time_str, False)
        elif text.startswith("/market"):
            items = fetch_market_items()
            if items:
                out_img = os.path.join(BASE_DIR, "output_market.jpg")
                build_market_card(items, date_str, time_str, out_img)
                lines = [f"📈 <b>نبض بازار | قیمت طلا، سکه و ارز</b>\n\n▫️ {date_str} | ساعت {time_str}\n"]
                for it in items:
                    icon = "📈" if it["trend"] == "up" else ("📉" if it["trend"] == "down" else "⚖️")
                    lines.append(f"▫️ {it['title']}: {it['price']} {it['unit']} {it['change']} {icon}")
                lines.append("\n───────\nروز آنلاین 🆔 @RoozOnlineChannel")
                send_telegram_photo(token, chat_id, out_img, "\n".join(lines), "🔥")
                requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": "✅ کارت جدید بازار در کانال منتشر شد."}, timeout=10)
        elif text.startswith("/news"):
            stories = fetch_rss_news()
            if stories:
                out_img = os.path.join(BASE_DIR, "output_news_cmd.jpg")
                build_bulletin_banner("سرخط اخبار روز", "گزیده مهم‌ترین رویدادهای سیاسی، اقتصادی، بین‌الملل و ورزش", date_str, out_img)
                body = [f"{lbl} | <b>{ttl}</b>\n{dsc}" for lbl, ttl, dsc in stories]
                cap = f"⚡️ <b>بسته سرخط اخبار روز | گزیده تحریریه</b>\n\n▫️ {date_str} | ساعت {time_str}\n\n" + "\n\n".join(body) + "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
                send_telegram_photo(token, chat_id, out_img, cap[:1020], "👏")
                requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": "✅ بسته جدید اخبار در کانال منتشر شد."}, timeout=10)
        elif text.startswith("/poll"):
            run_poll(token, chat_id, False)
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": "✅ نظرسنجی جدید در کانال ارسال شد."}, timeout=10)
        elif text.startswith("/viral"):
            run_viral_hunter(token, admin_chat_id, date_str, time_str, False)
        elif text.startswith("/morning"):
            g_str, h_str, tms = fetch_morning_data()
            out_img = os.path.join(BASE_DIR, "output_morning.jpg")
            build_morning_card(date_str, h_str, g_str, tms, out_img)
            cap = f"☀️ <b>تقویم روز و اوقات شرعی</b>\n\n📅 {date_str}\n🌙 {h_str or '—'}\n🌍 {g_str}\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
            send_telegram_photo(token, chat_id, out_img, cap, "❤️")
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": admin_chat_id, "text": "✅ کارت تقویم روز منتشر شد."}, timeout=10)

    with open(offset_path, "w", encoding="utf-8") as f:
        json.dump({"offset": max_uid}, f, indent=2)


def get_today_key(tehran_dt):
    j_now = jdatetime.datetime.fromgregorian(datetime=tehran_dt.replace(tzinfo=None))
    return f"{j_now.year:04d}/{j_now.month:02d}/{j_now.day:02d}"


def load_daily_log(today_key: str):
    log_path = os.path.join(BASE_DIR, "daily_posts_log.json")
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("date") == today_key:
                return set(data.get("posted", []))
        except Exception:
            pass
    return set()


def mark_daily_posted(today_key: str, slot: str):
    log_path = os.path.join(BASE_DIR, "daily_posts_log.json")
    posted = load_daily_log(today_key)
    posted.add(slot)
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump({"date": today_key, "posted": sorted(posted)}, f, ensure_ascii=False, indent=2)


def publish_slot(slot: str, token: str, chat_id: str, today_key: str, date_str: str, time_str: str, dry_run: bool, tehran_dt=None) -> bool:
    """Publish one of the scheduled slots (morning, market, hourly, midday, afternoon, night, magazine)."""
    log_key = f"hourly_{tehran_dt.hour:02d}" if (slot == "hourly" and tehran_dt is not None) else slot
    if not dry_run and log_key in load_daily_log(today_key):
        print(f"Slot '{log_key}' already posted today ({today_key}). Skipping duplicate.")
        return False

    if slot == "morning":
        gregorian_str, hijri_str, timings = fetch_morning_data()
        weather = fetch_tehran_weather()
        out_img = os.path.join(BASE_DIR, "output_morning.jpg")
        build_morning_card(date_str, hijri_str, gregorian_str, timings, out_img)
        weather_line = ""
        if weather:
            weather_line = (
                f"\n🌡 <b>هوای تهران امروز:</b> {weather['cond']} | "
                f"کمینه {to_fa_nums(weather['tmin'])}° / بیشینه {to_fa_nums(weather['tmax'])}°"
            )
            if weather["precip"] >= 1.0 or weather["tmin"] <= 2:
                weather_line += " ⚠️ (احتمال بارش و کاهش دما)"
            weather_line += "\n"
        caption = (
            f"☀️ <b>سلام صبح بخیر | تقویم روز و اوقات شرعی</b>\n\n"
            f"📅 {date_str}\n"
            f"🌙 {hijri_str or '—'}\n"
            f"🌍 {gregorian_str}\n"
            f"{weather_line}\n"
            f"🕌 <b>اوقات شرعی تهران:</b>\n"
            f"▫️ اذان صبح: {to_fa_nums(timings['Fajr'])} | طلوع: {to_fa_nums(timings['Sunrise'])}\n"
            f"▫️ اذان ظهر: {to_fa_nums(timings['Dhuhr'])} | غروب: {to_fa_nums(timings['Sunset'])}\n"
            f"▫️ اذان مغرب: {to_fa_nums(timings['Maghrib'])} | نیمه‌شب: {to_fa_nums(timings['Midnight'])}\n\n"
            f"───────\n"
            f"روز آنلاین 🆔 @RoozOnlineChannel"
        )
        if not dry_run:
            send_telegram_photo(token, chat_id, out_img, caption, "❤️")
            mark_daily_posted(today_key, "morning")
        else:
            print("Dry-run morning card generated:", out_img)
        return True

    if slot == "market":
        items = fetch_market_items()
        if not items:
            print("No live market items fetched; skipping post.")
            return False
        out_img = os.path.join(BASE_DIR, "output_market.jpg")
        build_market_card(items, date_str, time_str, out_img)
        lines = [f"📈 <b>نبض بازار | قیمت طلا، سکه و ارز</b>\n\n▫️ {date_str} | ساعت {time_str}\n"]
        for it in items:
            icon = "📈" if it["trend"] == "up" else ("📉" if it["trend"] == "down" else "⚖️")
            lines.append(f"▫️ {it['title']}: {it['price']} {it['unit']} {it['change']} {icon}")
        lines.append("\n───────\nروز آنلاین 🆔 @RoozOnlineChannel")
        caption = "\n".join(lines)
        if not dry_run:
            send_telegram_photo(token, chat_id, out_img, caption, "🔥")
            mark_daily_posted(today_key, "market")
        else:
            print("Dry-run market card generated:", out_img)
        return True

    if slot == "magazine":
        stories = fetch_rss_news()
        if not stories:
            print("No RSS stories fetched for visual magazine; skipping post.")
            return False
        out_img = os.path.join(BASE_DIR, "output_magazine.jpg")
        build_visual_magazine(stories, date_str, time_str, out_img)
        lines = [f"📰 <b>مجله تصویری روز آنلاین | گزیده داغ‌ترین رویدادها</b>\n\n▫️ {date_str} | ساعت {time_str}\n"]
        for label, title, _ in stories:
            lines.append(f"{label} | {title}")
        lines.append("\n───────\nروز آنلاین 🆔 @RoozOnlineChannel")
        caption = "\n".join(lines)
        if not dry_run:
            send_telegram_photo(token, chat_id, out_img, safe_caption(caption), "🔥")
            mark_daily_posted(today_key, "magazine")
        else:
            print("Dry-run visual magazine generated:", out_img)
        return True

    if slot in ("hourly", "midday", "afternoon", "night"):
        seen_hourly_path = os.path.join(BASE_DIR, "seen_hourly_news.json")
        seen_hourly = []
        if os.path.exists(seen_hourly_path):
            try:
                with open(seen_hourly_path, "r", encoding="utf-8") as f:
                    seen_hourly = json.load(f).get("seen", [])
            except Exception:
                seen_hourly = []

        stories, meta_stories = fetch_rss_news(per_category=3, exclude_titles=set(seen_hourly), return_meta=True)
        if not stories:
            print("No RSS stories fetched; skipping post.")
            return False

        hero_img = None
        hero_title = ""
        for m in meta_stories[:4]:
            candidate_img = fetch_story_image(img_url=m.get("img_url", ""), article_url=m.get("link", ""))
            if candidate_img is not None:
                hero_img = candidate_img
                hero_title = m.get("title", "")
                break

        titles_map = {
            "hourly": f"بسته خبری ساعت {time_str}",
            "midday": "سرخط اخبار نیمروزی",
            "afternoon": "سرخط اخبار عصرگاهی",
            "night": "جمع‌بندی اخبار شبانه",
        }
        title_fa = titles_map[slot]
        out_img = os.path.join(BASE_DIR, f"output_{slot}.jpg")
        is_nightly_timeline = (slot == "night") or (slot == "hourly" and tehran_dt is not None and tehran_dt.hour >= 23)
        if is_nightly_timeline:
            build_daily_timeline_card(stories, date_str, time_str, out_img, hero_image=hero_img)
            header = f"🌙 <b>۵ رویداد مهم امروز | {date_str}</b>"
            stories_for_text = stories[:5]
            full_text = _format_full_grouped_news(header, stories_for_text)
            if not dry_run:
                if len(full_text) <= 1020:
                    send_telegram_photo(token, chat_id, out_img, full_text, "👏")
                else:
                    photo_cap = f"{header}\n\n📌 مشروح کامل خبرهای این ساعت در پیام بعدی 👇\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
                    send_telegram_photo(token, chat_id, out_img, photo_cap, "👏")
                    send_telegram_message(token, chat_id, full_text)
                mark_daily_posted(today_key, log_key)
                updated_seen = (seen_hourly + [t for _, t, _ in stories])[-150:]
                with open(seen_hourly_path, "w", encoding="utf-8") as f:
                    json.dump({"seen": updated_seen}, f, ensure_ascii=False, indent=2)
            else:
                print(f"Dry-run {slot} timeline generated:", out_img)
            return True

        # Build a separate large-font visual card for each news domain
        grouped_domains = []
        seen_lbls = {}
        for lbl, ttl, _ in stories:
            if lbl not in seen_lbls:
                seen_lbls[lbl] = []
                grouped_domains.append((lbl, seen_lbls[lbl]))
            seen_lbls[lbl].append(ttl)

        domain_cards = []
        for d_idx, (lbl, ttls) in enumerate(grouped_domains):
            card_path = os.path.join(BASE_DIR, f"output_{slot}_{d_idx}.jpg")
            card_hero = hero_img if d_idx == 0 else None
            build_domain_news_card(lbl, ttls, title_fa, date_str, time_str, card_path, hero_image=card_hero)
            domain_cards.append(card_path)

        header = f"🗞 <b>{title_fa} | روز آنلاین</b>\n▫️ {date_str}"
        if not dry_run:
            album_cap = f"{header}\n\n📌 مشروح خبرهای هر حوزه به‌صورت مجزا در پیام‌های بعدی 👇\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
            send_telegram_media_group(token, chat_id, domain_cards, safe_caption(album_cap))
            for lbl, _ in grouped_domains:
                dom_stories = [s for s in stories if s[0] == lbl]
                dom_header = f"🗞 <b>{lbl} | {title_fa}</b>\n▫️ {date_str}"
                dom_text = _format_full_grouped_news(dom_header, dom_stories)
                send_telegram_message(token, chat_id, dom_text)
            mark_daily_posted(today_key, log_key)
            updated_seen = (seen_hourly + [t for _, t, _ in stories])[-150:]
            with open(seen_hourly_path, "w", encoding="utf-8") as f:
                json.dump({"seen": updated_seen}, f, ensure_ascii=False, indent=2)
        else:
            print(f"Dry-run {slot} domain cards generated ({len(domain_cards)}):", domain_cards)
        return True

    return False


def run_catchup(token: str, chat_id: str, tehran_dt, today_key: str, date_str: str, time_str: str, dry_run: bool):
    """Catch up any missed scheduled slot for today (at most 1 per run)."""
    posted = load_daily_log(today_key)
    hr = tehran_dt.hour
    schedule_gates = [
        (7, "morning"),
        (11, "market"),
    ]
    for gate_hr, slot in schedule_gates:
        if hr >= gate_hr and slot not in posted:
            print(f"Catch-up triggered for missed slot: {slot}")
            publish_slot(slot, token, chat_id, today_key, date_str, time_str, dry_run)
            break


def build_noon_pulse_card(
    market_items: list,
    headlines: list,
    date_str: str,
    time_str: str,
    out_path: str,
    badge_text: str = "●  نبض بازار و خبر نیمروز",
    footer_note: str = "روز آنلاین  |  نبض لحظه‌ای بازار و خبر",
):
    """Build 1200x675 editorial Market & News Pulse card (Theme 1: Vazirmatn + Gold)."""
    W, H = 1200, 675
    accent = (245, 178, 36)
    img = Image.new("RGB", (W, H), (9, 13, 22))
    draw = ImageDraw.Draw(img)
    for x in range(30, W, 36):
        for y in range(30, H, 36):
            draw.point((x, y), fill=(28, 38, 60))

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow)
    dg.ellipse([W - 350, -100, W + 250, 450], fill=(*accent, 38))
    dg.ellipse([-150, 100, 350, 550], fill=(30, 64, 175, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(img)

    f_pill = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 24)
    f_title = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 40)
    f_card_lbl = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Medium.ttf"), 22)
    f_card_val = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-ExtraBold.ttf"), 30)
    f_news = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 24)
    f_foot = ImageFont.truetype(os.path.join(FONTS_DIR, "Vazirmatn-Bold.ttf"), 24)

    # Top header
    draw.rounded_rectangle([48, 36, 390, 84], radius=24, fill=(22, 30, 48), outline=(51, 65, 85), width=1)
    draw.text((219, 60), fa(f"{date_str} | {time_str}"), font=f_pill, fill=(148, 163, 184), anchor="mm")

    draw.rounded_rectangle([W - 390, 36, W - 48, 84], radius=24, fill=(26, 35, 56), outline=accent, width=2)
    draw.text((W - 219, 60), fa(badge_text), font=f_pill, fill=accent, anchor="mm")

    # Market 4-card row
    cards = market_items[:4]
    cw = 256
    gap = 26
    start_x = 48
    for i, item in enumerate(cards):
        cx1 = start_x + i * (cw + gap)
        cy1, cy2 = 114, 244
        draw.rounded_rectangle([cx1, cy1, cx1 + cw, cy2], radius=20, fill=(18, 25, 40), outline=(42, 54, 80), width=2)
        lbl = item.get("name", item.get("title", ""))[:18]
        val = str(item.get("price", item.get("value", "—")))
        draw.text((cx1 + cw - 18, cy1 + 26), fa(lbl), font=f_card_lbl, fill=(148, 163, 184), anchor="ra")
        draw.text((cx1 + cw - 18, cy1 + 78), fa(val), font=f_card_val, fill=accent, anchor="ra")

    # Top 3 headlines section
    draw.rounded_rectangle([W - 60, 274, W - 48, 535], radius=6, fill=accent)
    draw.text((W - 80, 274), fa("۳ تیتر مهم امروز"), font=f_title, fill=(248, 250, 252), anchor="ra")
    y = 345
    for h in headlines[:3]:
        txt = h[:72] + ("..." if len(h) > 72 else "")
        draw.text((W - 80, y), fa(f"•  {txt}"), font=f_news, fill=(226, 232, 240), anchor="ra")
        y += 62

    # Glassmorphic footer
    draw.rounded_rectangle([48, 565, W - 48, 635], radius=18, fill=(17, 24, 39), outline=(42, 54, 80), width=2)
    draw.text((80, 600), "@RoozOnlineChannel", font=f_foot, fill=accent, anchor="lm")
    draw.text((W - 80, 600), fa(footer_note), font=f_foot, fill=(203, 213, 225), anchor="rm")

    img.save(out_path, quality=95)
    return out_path


def run_pulse(token: str, chat_id: str, date_str: str, time_str: str, dry_run: bool = False, morning: bool = False):
    market_items = fetch_market_items() or []
    news_stories = fetch_rss_news() or []
    headlines = []
    if isinstance(news_stories, dict):
        for items in news_stories.values():
            for it in items:
                t = (it.get("title", "") if isinstance(it, dict) else str(it)).strip()
                if t and t not in headlines:
                    headlines.append(t)
                if len(headlines) >= 3:
                    break
            if len(headlines) >= 3:
                break
    else:
        for story in news_stories:
            t = (story[1] if isinstance(story, (tuple, list)) and len(story) > 1 else str(story)).strip()
            if t and t not in headlines:
                headlines.append(t)
            if len(headlines) >= 3:
                break

    if morning:
        out_img = os.path.join(BASE_DIR, "morning_pulse.jpg")
        build_noon_pulse_card(
            market_items, headlines, date_str, time_str, out_img,
            badge_text="●  نبض صبحگاهی روز آنلاین",
            footer_note="روز آنلاین  |  تیترهای صبح + رمزارز و نرخ بسته شدن دیروز",
        )
        caption = (
            f"☀️ <b>نبض صبحگاهی | {date_str}</b>\n\n"
            + "\n".join(f"▫️ {h}" for h in headlines[:3])
            + "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
        )
    else:
        out_img = os.path.join(BASE_DIR, "noon_pulse.jpg")
        build_noon_pulse_card(market_items, headlines, date_str, time_str, out_img)
        caption = (
            f"⚡️ <b>نبض بازار و خبر نیمروز | {date_str}</b>\n\n"
            + "\n".join(f"▫️ {h}" for h in headlines[:3])
            + "\n\n───────\nروز آنلاین 🆔 @RoozOnlineChannel"
        )
    if not dry_run:
        send_telegram_photo(token, chat_id, out_img, safe_caption(caption), "🔥")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["auto", "morning", "market", "hourly", "midday", "afternoon", "night", "magazine", "alert", "breaking", "viral", "photo_day", "quote", "stat_card", "sports_card", "weekend_weather", "motion_reel", "report", "poll", "weekly_chart", "commands", "noon_pulse", "morning_pulse"], default="auto")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    tehran_dt, date_str, time_str = get_tehran_now()
    today_key = get_today_key(tehran_dt)
    mode = args.mode
    if mode == "auto":
        hr = tehran_dt.hour
        if hr == 7:
            mode = "morning"
        elif hr == 10:
            mode = "market"
        else:
            mode = "hourly"

    token = os.environ.get("BOT_TOKEN", "")
    chat_id = os.environ.get("CHAT_ID", "")
    if not args.dry_run and (not token or not chat_id):
        raise RuntimeError("BOT_TOKEN and CHAT_ID environment variables are required.")

    if mode == "alert":
        run_price_alert(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "breaking":
        admin_chat_id = os.environ.get("ADMIN_CHAT_ID", "")
        run_admin_commands(token, chat_id, admin_chat_id, date_str, time_str, args.dry_run)
        run_catchup(token, chat_id, tehran_dt, today_key, date_str, time_str, args.dry_run)
        run_breaking_watcher(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "photo_day":
        run_photo_of_the_day(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "quote":
        run_quote_of_the_day(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "stat_card":
        run_stat_of_the_day(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "sports_card":
        run_sports_card(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "weekend_weather":
        run_weekend_weather(token, chat_id, date_str, args.dry_run)
        return

    if mode == "motion_reel":
        run_motion_reel(token, chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "viral":
        admin_chat_id = os.environ.get("ADMIN_CHAT_ID", "")
        run_viral_hunter(token, admin_chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "commands":
        admin_chat_id = os.environ.get("ADMIN_CHAT_ID", "")
        run_admin_commands(token, chat_id, admin_chat_id, date_str, time_str, args.dry_run)
        return

    if mode == "noon_pulse":
        run_pulse(token, chat_id, date_str, time_str, args.dry_run, morning=False)
        return

    if mode == "morning_pulse":
        run_pulse(token, chat_id, date_str, time_str, args.dry_run, morning=True)
        return

    if mode == "report":
        admin_chat_id = os.environ.get("ADMIN_CHAT_ID", "")
        run_daily_report(token, chat_id, admin_chat_id, date_str, time_str, args.dry_run)
        archive_market_snapshot(today_key)
        return

    if mode == "poll":
        run_poll(token, chat_id, args.dry_run)
        return

    if mode == "weekly_chart":
        run_weekly_chart(token, chat_id, date_str, args.dry_run)
        return

    if mode in ("morning", "market", "hourly", "midday", "afternoon", "night", "magazine"):
        publish_slot(mode, token, chat_id, today_key, date_str, time_str, args.dry_run, tehran_dt=tehran_dt)


if __name__ == "__main__":
    main()
