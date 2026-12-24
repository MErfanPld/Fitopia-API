# Fitopia API

بک‌اند پلتفرم فیتوپیا — Django + Django REST Framework + JWT

ریپازیتوری: `https://github.com/MErfanPld/Fitopia-API`  
شاخه کاری: **`master`**

راهنمای [فرم مدیریت باشگاه و ساعات/تعرفه‌های جنسیتی](docs/platform-admin-gym-editor.md).

---

## فهرست

1. [پیش‌نیازها](#پیش‌نیازها)
2. [نصب سریع با Docker (پیشنهادی برای سرور)](#نصب-سریع-با-docker)
3. [نصب دستی (venv)](#نصب-دستی-venv)
4. [متغیرهای محیطی](#متغیرهای-محیطی)
5. [مهاجرت و سوپریوزر](#مهاجرت-و-سوپریوزر)
6. [مسیرهای اصلی API](#مسیرهای-اصلی-api)
7. [احراز هویت](#احراز-هویت)
8. [عملیات روزمره روی سرور](#عملیات-روزمره-روی-سرور)
9. [عیب‌یابی](#عیب‌یابی)

---

## پیش‌نیازها

### سرور (Docker)

| مورد | نسخه پیشنهادی |
|------|----------------|
| OS | Ubuntu 22.04+ / Debian 12 |
| Docker | 24+ |
| Docker Compose | v2 (`docker compose`) |
| RAM | حداقل 1 GB |
| پورت | `80` (یا هر پورت دلخواه در `.env`) |

### توسعه محلی (بدون Docker)

| مورد | نسخه |
|------|------|
| Python | **3.11** |
| pip / venv | استاندارد |
| Redis (اختیاری) | 7 — اگر نباشد توکن‌ها فقط در DB کار می‌کنند |

---

## نصب سریع با Docker

مناسب برای **دیپلوی روی سرور**.

### ۱) کلون

```bash
git clone git@github.com:MErfanPld/Fitopia-API.git
cd Fitopia-API
# یا:
# git clone https://github.com/MErfanPld/Fitopia-API.git
```

اگر ریپو **Private** است، از SSH key یا Personal Access Token استفاده کنید.

### ۲) فایل محیط

```bash
cp .env.example .env
nano .env   # یا vim / editor دیگر
```

حداقل این‌ها را تنظیم کنید:

```env
DJANGO_SECRET_KEY=یک-رشته-تصادفی-بلند-و-سخت
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=api.yourdomain.com,YOUR_SERVER_IP
CSRF_TRUSTED_ORIGINS=https://api.yourdomain.com
DJANGO_TIME_ZONE=Asia/Tehran
REDIS_URL=redis://redis:6379/0
REDIS_OPTIONAL=true
HTTP_PORT=80
```

> **مهم:** در production مقدار `DJANGO_SECRET_KEY` را عوض کنید و `DEBUG=false` بگذارید.

### ۳) بیلد و اجرا

```bash
docker compose build
docker compose up -d
```

سرویس‌ها:

| کانتینر | نقش |
|---------|-----|
| `fitopia-web` | Django + Gunicorn |
| `fitopia-redis` | Redis (توکن روزانه / کش) |
| `fitopia-nginx` | پروکسی HTTP + static/media |

در استارت، `entrypoint` به‌صورت خودکار:

- `migrate`
- `collectstatic`

را اجرا می‌کند.

### ۴) ساخت ادمین

```bash
docker compose exec web python manage.py createsuperuser
```

### ۵) تست

| آدرس | توضیح |
|------|--------|
| `http://SERVER_IP/` یا دامنه | از طریق Nginx |
| `http://SERVER_IP/admin/` | پنل مدیریت فارسی |
| `http://SERVER_IP/api/swagger/` | مستندات تعاملی API |
| `http://SERVER_IP/api/schema/` | OpenAPI schema |

لاگ‌ها:

```bash
docker compose logs -f web
docker compose ps
```

---

## نصب دستی (venv)

برای توسعه یا سروری که Docker ندارد.

```bash
git clone git@github.com:MErfanPld/Fitopia-API.git
cd Fitopia-API

python3.11 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

pip install -U pip
pip install -r req.txt
pip install gunicorn whitenoise   # برای اجرای production-like

cp .env.example .env
# متغیرها را تنظیم کنید

export $(grep -v '^#' .env | xargs)   # اختیاری

python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser

# توسعه
python manage.py runserver 0.0.0.0:8000

# یا production-like
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
```

دیتابیس پیش‌فرض: **SQLite** (`db.sqlite3` یا مسیر `SQLITE_PATH`).

---

## متغیرهای محیطی

| متغیر | پیش‌فرض | توضیح |
|--------|---------|--------|
| `DJANGO_SECRET_KEY` | (الزامی در Docker) | کلید امنیتی |
| `DJANGO_DEBUG` | `true` در dev / `false` در compose | حالت دیباگ |
| `DJANGO_ALLOWED_HOSTS` | `*` | دامنه/IP مجاز (با کاما) |
| `CSRF_TRUSTED_ORIGINS` | خالی | مثلاً `https://api.example.com` |
| `DJANGO_TIME_ZONE` | `Asia/Tehran` | منطقه زمانی |
| `SQLITE_PATH` | `db.sqlite3` | در Docker: `/app/data/db.sqlite3` |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | آدرس Redis |
| `REDIS_OPTIONAL` | `true` | اگر `true` باشد بدون Redis هم بالا می‌آید |
| `HTTP_PORT` | `80` | پورت میزبان برای Nginx |

---

## مهاجرت و سوپریوزر

```bash
# Docker
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py collectstatic --noinput

# venv
python manage.py migrate
python manage.py createsuperuser
```

در صورت پیام conflict مایگریشن:

```bash
python manage.py showmigrations
# فقط با آگاهی از وضعیت DB و طبق مستندات تیم — از makemigrations --merge استفاده کنید
```

---

## مسیرهای اصلی API

Base URL مثال: `https://api.yourdomain.com`

| پیشوند | کاربرد |
|--------|--------|
| `/api/accounts/` | ثبت‌نام، لاگین، پروفایل، تغییر رمز |
| `/api/gym/` | باشگاه‌ها، رشته‌ها، نظرات (اپ مشتری) |
| `/api/core/` | اسلایدر و محتوای عمومی |
| `/api/subscriptions/` | پلن و اشتراک |
| `/api/tokens/` | درخواست/لیست توکن ورود کاربر |
| `/api/gym-panel/` | پنل باشگاه‌دار (مشتری، حضور، مالی، توکن…) |
| `/api/coach-panel/` | پنل مربی |
| `/api/swagger/` | Swagger UI |
| `/admin/` | پنل مدیریت Django |

### چند endpoint پرکاربرد

**لاگین**

```http
POST /api/accounts/login/
Content-Type: application/json

{
  "username": "0912xxxxxxx",
  "password": "******",
  "remember_me": true
}
```

- `remember_me: true` → توکن JWT حدود **۱۰ روز**
- بدون آن → access ≈ ۱ روز، refresh ≈ ۷ روز

**درخواست توکن ورود باشگاه (کاربر)**

```http
POST /api/tokens/request/
Authorization: Bearer <access>

{ "gym_id": 3 }
```

یا بدون `gym_id` برای بلیت سراسری.

**باشگاه‌دار — بررسی توکن**

```http
POST /api/gym-panel/gyms/{gym_id}/tokens/lookup/
Authorization: Bearer <staff_access>

{ "token_code": "48291" }
```

**باشگاه‌دار — تایید ورود و مصرف توکن**

```http
POST /api/gym-panel/gyms/{gym_id}/tokens/admit/
Authorization: Bearer <staff_access>

{ "token_code": "48291" }
```

**باشگاه‌دار — ورودهای امروز**

```http
GET /api/gym-panel/gyms/{gym_id}/tokens/today/
Authorization: Bearer <staff_access>
```

جزئیات کامل‌تر در **Swagger**: `/api/swagger/`

---

## احراز هویت

- نوع: **JWT** (`Authorization: Bearer <access_token>`)
- لاگین با **شماره موبایل** یا **username**
- خروج: `POST /api/accounts/logout/` با body `{ "refresh": "..." }` (blacklist)

---

## عملیات روزمره روی سرور

### آپدیت کد

```bash
cd Fitopia-API
git pull origin master
docker compose build web
docker compose up -d
# migrate در entrypoint خودکار است؛ در صورت نیاز:
docker compose exec web python manage.py migrate --noinput
```

### بکاپ دیتابیس (SQLite در volume)

```bash
docker compose exec web cp /app/data/db.sqlite3 /app/data/db.backup.$(date +%F).sqlite3
# یا از هاست:
docker run --rm -v fitopia-api_fitopia_data:/data -v $(pwd):/backup alpine \
  cp /data/db.sqlite3 /backup/db.sqlite3
```

نام volume ممکن است با پیشوند پوشه پروژه فرق کند؛ با `docker volume ls` چک کنید.

### ری‌استارت

```bash
docker compose restart web
# یا همه:
docker compose down && docker compose up -d
```

### توقف

```bash
docker compose down
```

حجم‌های `data` / `media` / `redis` با `down` بدون `-v` پاک **نمی‌شوند**.

---

## عیب‌یابی

| مشکل | کار پیشنهادی |
|------|----------------|
| `DisallowedHost` | `DJANGO_ALLOWED_HOSTS` را درست کنید |
| CSRF / ادمین روی HTTPS | `CSRF_TRUSTED_ORIGINS=https://دامنه` |
| استاتیک ادمین لود نمی‌شود | `collectstatic` + ری‌استارت nginx/web |
| تعارض مایگریشن | `showmigrations` و رفع leafهای تکراری |
| Redis در دسترس نیست | `REDIS_OPTIONAL=true` |
| پورت 80 اشغال | در `.env`: `HTTP_PORT=8080` |
| 502 از Nginx | `docker compose logs web` — Gunicorn بالا آمده؟ |

سلامت سرویس:

```bash
curl -f http://127.0.0.1/api/schema/
# یا داخل کانتینر:
docker compose exec web curl -f http://127.0.0.1:8000/api/schema/
```

---

## ساختار اپ‌ها (خلاصه)

| اپ | نقش |
|----|-----|
| `accounts` | ثبت‌نام / لاگین / پروفایل |
| `users` | مدل کاربر |
| `gym` | باشگاه، رشته، مربی، نظر |
| `gym_panel` | پنل مدیریت باشگاه |
| `coach_panel` | پنل مربی |
| `subscriptions` | پلن و اشتراک |
| `tokens` | توکن ۵رقمی ورود |
| `core` | اسلایدر و محتوای عمومی |
| `acl` | نقش‌ها |

---

## نکات امنیتی production

1. `DJANGO_DEBUG=false`
2. `SECRET_KEY` قوی و یکتا
3. `ALLOWED_HOSTS` محدود به دامنه واقعی
4. ترجیحاً پشت **HTTPS** (مثلاً Cloudflare یا Certbot روی host)
5. ریپوی Private + دسترسی محدود به سرور
6. بکاپ منظم از volume دیتابیس و `media`

---

## لایسنس / مالکیت

پروژه اختصاصی **Fitopia** — استفاده طبق توافق تیم.

---

برای سوال فنی API به Swagger مراجعه کنید: **`/api/swagger/`**
