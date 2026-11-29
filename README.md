# ربات انتشار خودکار کانال «روز آنلاین» (GitHub Actions)

این پروژه بدون نیاز به سرور پولی (VPS) و بدون نیاز به روشن ماندن کامپیوتر شخصی، به‌صورت کاملاً رایگان روی سرورهای **GitHub Actions** در ساعت‌های **۱۱:۰۰، ۱۷:۰۰ و ۲۱:۰۰** (به وقت تهران) اجرا می‌شود.

## مراحل راه‌اندازی در ۵ دقیقه

1. **ساخت مخزن خصوصی (Private Repository) در GitHub:**
   - وارد اکانت GitHub خود شوید و یک مخزن جدید با تیک **Private** بسازید (مثلاً با نام `rooz-online-bot`).

2. **آپلود فایل‌های این پوشه در مخزن:**
   - تمام فایل‌های داخل پوشه `rooz_online` (شامل `.github/workflows/publish.yml`، `publish.py`، `requirements.txt`، پوشه `fonts/` و `c2_bg_obsidian.jpg`) را در مخزن آپلود/پوش کنید.

3. **تنظیم محرمانه‌ها (GitHub Secrets):**
   - در صفحه مخزن، به مسیر زیر بروید:
     `Settings` ⬅️ `Secrets and variables` ⬅️ `Actions` ⬅️ `New repository secret`
   - این دو مورد را اضافه کنید:
     - **Name:** `BOT_TOKEN`  
       **Value:** `9135458767:AAFip7zAr-CFJpKelMXxaF4oh-wy6zeTvfI`
     - **Name:** `CHAT_ID`  
       **Value:** `-1006047197003`

4. **تست دستی اولیه:**
   - به تب **Actions** در مخزن خود بروید، روی **Rooz Online Auto Publisher** کلیک کنید و دکمه **Run workflow** را بزنید تا بلافاصله اجرا و نتیجه را ببینید.
