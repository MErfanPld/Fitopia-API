# سخت‌سازی بک‌اند و راهنمای استقرار

> وضعیت: همهٔ موارد زیر **فقط روی ماشین توسعه** (SQLite و یک PostgreSQL 16 موقت محلی) تست شده‌اند؛ هیچ تأییدی روی production وجود ندارد.

## ۱. پرداخت و اشتراک
- هیچ درگاه پرداخت واقعی پیاده‌سازی نشده است. `PAYMENT_PROVIDER` پیش‌فرض خالی است.
- `POST /api/subscriptions/purchase/`:
  - قیمت فقط از `Plan.price`؛ هر `price/paid_amount/status/payment_status` کلاینت نادیده گرفته می‌شود.
  - مبلغ نهایی ۰ (پلن رایگان واقعی یا پوشش کامل با تخفیف کسب‌شده) ⇒ فعال‌سازی فوری (۲۰۱). پلن رایگان فقط **یک‌بار برای هر کاربر** (۴۰۹ `free_plan_already_used`).
  - مبلغ > ۰ و بدون درگاه ⇒ **۵۰۳ `payment_unavailable`**، هیچ اشتراک/تراکنشی ساخته نمی‌شود و تخفیف برمی‌گردد.
  - با درگاه پیکربندی‌شده: تراکنش `pending` (مبلغ سمت سرور) ⇒ `202 {payment_id, redirect_url}`. فعال‌سازی فقط در `GET|POST /api/subscriptions/payments/callback/<provider>/` پس از `provider.verify()` (تماس سرور-به-سرور) و تطبیق دقیق مبلغ؛ idempotent (قفل ردیف)؛ پارامتر وضعیت کلاینت نادیده گرفته می‌شود.
  - هدر اختیاری `Idempotency-Key` (≤۶۴) و استفادهٔ مجدد از تراکنش pending ۱۵ دقیقه‌ای، از خرید تکراری با دوبار کلیک جلوگیری می‌کند.
  - تخفیف هنگام شروع پرداخت رزرو (کسر جزئی، نه صفر کردن کل) و در شکست برگردانده می‌شود.
- `GET /api/subscriptions/payments/<id>/` فقط برای مالک (۴۰۴ برای دیگران).
- مسیرهای فعال‌سازی دستی (فقط `is_staff`): پنل `/panel/subscriptions/grant/` و ادمین Django — عمداً بدون پرداخت.
- **مانع اتصال درگاه:** merchant id/کلید، URL تایید، قواعد کارمزد و ریدایرکت نتیجه، و یک `PaymentProvider` واقعی در `subscriptions/payments.py::PROVIDERS` (initiate / extract_authority / verify).

## ۲. OTP
- هیچ OTP ثابت یا bypass در کد production وجود ندارد. `OTP_DEV_FIXED_CODE` فقط وقتی کار می‌کند که `DJANGO_DEBUG=true` (یا اجرای تست) **و** صراحتاً در env ست شده باشد؛ با `DJANGO_DEBUG=false` وجود آن باعث `ImproperlyConfigured` در راه‌اندازی می‌شود (تست زیرپروسه).
- در production باید `SMS_BACKEND` به تابع ارسال واقعی اشاره کند؛ در غیر این صورت `otp/send` ⇒ ۵۰۳ (تحویل ساختگی گزارش نمی‌شود) و کد صادرشده باطل می‌شود. کد هرگز لاگ یا در پاسخ برگردانده نمی‌شود؛ در DB فقط HMAC ذخیره می‌شود.
- چرخه: ۵ رقم، ۱۲۰ث اعتبار، ۵ تلاش، ارسال مجدد ۶۰ث، throttle (`otp_send` ۲۰/ساعت/IP، ورود ۱۰/دقیقه).

### تست OTP قبل از اتصال پیامک (شماره‌های آزمایشی)
- `OTP_TEST_PHONES=09120000001,09120000002` و `OTP_TEST_CODE=11111` در env ⇒ فقط برای همین شماره‌ها کد ثابت پذیرفته می‌شود و پیامکی لازم نیست؛ حتی با `DJANGO_DEBUG=false`. شماره‌های دیگر همچنان ۵۰۳ می‌گیرند (fail-closed).
- حساب‌های `is_staff` / `is_superuser` / `is_staff_user` هیچ‌وقت مشمول نمی‌شوند. system check هشدار `accounts.W004` می‌دهد تا فراموش نشود.
- ⚠️ هر کس شمارهٔ فهرست‌شده را بداند با این کد وارد همان حساب می‌شود؛ فقط شماره‌های آزمایشی بگذارید و بعد از اتصال SMS هر دو متغیر را حذف کنید. تست‌ها: `accounts/test_otp_test_phones.py`.

## ۳. زمان‌بندی (cron) — نام دستورهای واقعی
سرور روی UTC فرض شده (تهران = UTC+3:30). ثبت در `crontab -e` کاربر سرویس:
```
# هر ۱۰ دقیقه: توکن‌های ورود منقضی‌شده (اعتبار ۱۵ دقیقه)
*/10 * * * * cd /srv/fitopia && /srv/fitopia/venv/bin/python manage.py expire_gym_tokens >> /var/log/fitopia/expire_gym_tokens.log 2>&1
# روزانه ۰۰:۰۵ تهران (۲۰:۳۵ UTC): انقضای اشتراک‌ها و تولید تخفیف
35 20 * * * cd /srv/fitopia && /srv/fitopia/venv/bin/python manage.py expire_subscriptions >> /var/log/fitopia/expire_subscriptions.log 2>&1
```
- هر دو ایدمپوتنت‌اند، فقط ردیف‌های مشمول را پردازش می‌کنند، خطای هر رکورد را لاگ می‌کنند و با کد خروج ≠ ۰ تمام می‌شوند. `expire_subscriptions --dry-run` فقط می‌شمارد. این کران‌ها روی سرور واقعی **تنظیم نشده‌اند**.

## ۴. نظرات
- مدل `GymReview.user` (nullable) + یکتایی `(gym, user)` شرطی روی `user NOT NULL` (مایگریشن `gym/0013`، افزایشی و غیرمخرب؛ نظرهای قدیمی با `user=NULL` دست‌نخورده می‌مانند و قابل ادعا/ویرایش نیستند).
- `POST /api/gym/<id>/reviews/` ⇒ ۴۰۹ در تکرار؛ `PATCH|DELETE /api/gym/<id>/reviews/<pk>/` فقط مالک (۴۰۴ برای دیگران). `user` در پاسخ عمومی نمی‌آید. محدودیت: ۲۰ نظر/روز/کاربر. شرط «حضور/اشتراک قبلی برای نظر دادن» وجود ندارد (تصمیم محصول).

## ۵. رسانهٔ خصوصی
| عمومی (از `/media/`) | خصوصی (فقط URL امضاشده `/api/media/private/…?s=`) |
|---|---|
| `gyms/gallery`, `gyms/banners`, `gyms/coaches`, `uploads/gym/cover`, `uploads/sliders` | `uploads/user/avatar`, `uploads/coach/students`, `uploads/coach/progress`, `uploads/coach/posts`, `uploads/coach/receipts`, `uploads/gym/customers` |
- سریالایزرها برای کسی که قبلاً به شیء دسترسی دارد URL امضاشده (۱ ساعت، `PRIVATE_MEDIA_URL_TTL`) می‌سازند؛ تحویل فقط تصویرِ png/jpg/webp/gif با `nosniff`. نام فایل جدید آواتار دیگر شمارهٔ موبایل ندارد.
- **اقدام زیرساخت (لازم):** مسدودکردن مستقیم این پیشوندها در Nginx وگرنه URL های قدیمی همچنان عمومی‌اند:
```
location ~ ^/media/uploads/(user/avatar|coach|gym/customers)/ { return 404; }
# اختیاری برای کارایی: PRIVATE_MEDIA_USE_ACCEL=true
location /protected-media/ { internal; alias /srv/fitopia/media/; }
```
(در `docker/nginx.conf` اعمال شد.) فایل‌های قبلاً آپلودشده در همان مسیرها می‌مانند و پس از قاعدهٔ بالا فقط از طریق API در دسترس‌اند. در `DEBUG=true` سرور توسعه همهٔ `/media/` را باز می‌کند.

## ۶. صفحه‌بندی
opt-in و سازگار: بدون `page` همان آرایهٔ قبلی؛ با `?page=N&page_size≤100` ⇒ `{count,next,previous,results}`. روی: `gym/` , `gym/prices/`, `subscriptions/history/`, `tokens/my/`, مشتریان، `members/`, `attendance/`, `finance/transactions|payments/`. بقیهٔ لیست‌ها (دسته‌ها، رشته‌ها، پلن‌ها، اسلایدر) کوچک‌اند و عمداً بدون صفحه‌بندی ماندند.

## ۷. وابستگی‌ها و اسرار
- Pillow 13.0.0 (همهٔ ۴۰+ توصیهٔ pip-audit برای 12.3 در 13.0.0 رفع شده)؛ ۱۴۳ تست وابسته به تصویر/پنل روی Pillow 13 + Python 3.13 پاس شد. `psycopg[binary]` فقط برای PostgreSQL اختیاری است (در req.txt نیست).
- `.env` هرگز commit نشده. **کلید خصوصی TLS محلی (`localhost+2-key.pem`, mkcert)** در commit `35f9e77` به تاریخچه رفته و هنوز در تاریخچه است؛ فقط برای localhost است. اقدام: گواهی را با mkcert بازتولید کنید و از هیچ سرور واقعی استفاده نکنید. هیچ کلید API/توکن دیگری در تاریخچه پیدا نشد (جستجوی الگو؛ نه تضمین کامل). هیچ credential ای rotate نشده است.
- `DJANGO_DEBUG` اگر ست نشود `true` است (هشدار `accounts.W003`)؛ `JWT_ACCESS_MINUTES` (پیش‌فرض ۱۴۴۰) قابل کوتاه‌کردن است.

## ۸. PostgreSQL
- انتخاب اختیاری با `DJANGO_DB_ENGINE=postgresql` + `DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT` (پیش‌فرض SQLite بدون تغییر).
- تست روی PostgreSQL 16 محلی یک **باگ واقعی production-only** پیدا کرد: `GymToken.use()` با `select_for_update` روی join nullable خطای `FOR UPDATE cannot be applied to the nullable side of an outer join` می‌داد (تایید ورود با توکن روی PostgreSQL همیشه ۵۰۰ می‌شد). رفع: `select_for_update(of=("self",))`.

## ۹. اتصال پیامک ملی‌پیامک
- فقط در env سرویس (systemd) این‌ها را بگذارید و سرویس را restart کنید:
```
MELIPAYAMAK_API_KEY=<کلید کنسول>
MELIPAYAMAK_FROM=<شمارهٔ خط ارسال همان پنل>
```
  با ست‌بودن کلید، `SMS_BACKEND` خودکار `accounts.sms.melipayamak_backend` می‌شود (مگر صریحاً چیز دیگری بگذارید). کلید را commit نکنید.
- درخواست: `POST https://console.melipayamak.com/api/send/simple/<API_KEY>` با JSON `{"from","to","text"}` (مطابق مستندات کنسول REST ملی‌پیامک). موفقیت فقط با HTTP 2xx و `recId>0` (یا وضعیت «موفق») ثبت می‌شود؛ در غیر این صورت ۵۰۳ و کد باطل می‌شود (و cooldown ۶۰ثانیه‌ای اعمال نمی‌شود). کلید و متن پیام هرگز لاگ نمی‌شوند.
- این مسیر **روی ملی‌پیامک واقعی تست نشده** (کلید در دسترس نبود)؛ تست‌ها با mock هستند. ممکن است پنل شما برای خط اشتراکی فقط «پیامک پترن» بپذیرد؛ در آن صورت پاسخ رد می‌شود و ۵۰۳ می‌گیرید و باید پترن (bodyId) به همین backend اضافه شود.
- پس از اتصال، `OTP_TEST_PHONES/OTP_TEST_CODE` را از env حذف کنید.

### ۹.۱ خواندن `.env`
`config/settings.py` فایل `<BASE_DIR>/.env` را (اگر باشد) می‌خواند؛ متغیرهای واقعی محیط (systemd `Environment=`/`EnvironmentFile=`، export) همیشه اولویت دارند. قبلاً `.env` اصلاً خوانده نمی‌شد (فقط docker-compose آن را تزریق می‌کرد) و روی سرور systemd کلید نادیده می‌ماند. `.env` در git نیست و نباید باشد. بعد از تغییر env، سرویس را restart کنید و با `python manage.py sms_check` وضعیت را ببینید.
