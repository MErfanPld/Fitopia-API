# Fitopia API — ممیزی امنیتی و مسیر کاربر برای APIها

> وضعیت: ممیزی روی `master` (کامیت پایه `f68eed7`) انجام شد. هر ادعا یا **✅ تأییدشده** است (با تست یا اجرای واقعی) یا **🔎 استنباطی** (از خواندن کد).
> Stack: Django 6.0 + DRF 3.18 + SimpleJWT، SQLite، Redis اختیاری (کش کد توکن)، Nginx/Gunicorn (Docker).
> مستندات تعاملی خود پروژه: `/api/swagger/` و `/api/schema/` (drf-spectacular).

## ۱. نقش‌ها (فقط نقش‌هایی که واقعاً در کد وجود دارند)

| نقش | تعریف در کد | دسترسی |
|---|---|---|
| بازدیدکننده (Anonymous) | بدون توکن | فقط endpointهای `AllowAny` |
| کاربر ثبت‌نام‌شده / عضو | `User` با JWT | پروفایل، پلن‌ها، خرید اشتراک، توکن ورود |
| عضو دارای اشتراک | `UserSubscription(status=active, end_date>now)` | نمایش مربیان، درخواست توکن ورود |
| باشگاه‌دار / کارمند | `User.is_staff_user=True` + `GymStaffAccess(gym, role, is_active)` | پنل باشگاه؛ نقش‌ها: `owner, manager, receptionist, accountant, coach, staff` |
| مربی | `GymCoach.user` یا `GymStaffAccess.role=coach` | پنل مربی (فقط داده‌ی شاگردان خودش) |
| ادمین پلتفرم | `User.is_staff` / `is_superuser` | `/panel/` (HTML فارسی)، `/admin/`، `POST /api/subscriptions/expire/<id>/` |

مجوزهای دقیق نقش‌ها (`gym_panel/permissions.py::ROLE_DEFAULTS`): `owner` همه؛ `manager` مشتری/دوره/حضور/مالی/مشاهده کارمند/مدیریت رشته؛ `receptionist` مشتری/ثبت‌نام/حضور/ثبت مالی؛ `accountant` مالی+استرداد؛ `coach` مشاهده مشتری/دوره/حضور؛ `staff` مشاهده مشتری + حضور. با `PUT .../employees/<id>/permissions/` می‌توان مجوزهای صریح داد (جایگزین پیش‌فرض نقش می‌شود).

## ۲. احراز هویت

- `POST /api/accounts/login/` → `{tokens:{access,refresh,...}, user, is_staff_user}`. هدر بعدی: `Authorization: Bearer <access>`.
- عمر access ۱ روز، refresh ۷ روز؛ با `remember_me=true` هر دو ۱۰ روز. `POST /api/accounts/logout/` با `{refresh}` توکن را blacklist می‌کند. endpoint refresh (`/token/refresh/`) **وجود ندارد**؛ پس refresh عملاً فقط برای logout/blacklist کاربرد دارد (🔎).
- `POST /api/gym-panel/auth/login/` ورود مخصوص `is_staff_user` (همان JWT + لیست باشگاه‌ها).
- توکن منقضی/نامعتبر → `401`؛ بدون توکن روی endpoint محافظت‌شده → `401`؛ نقش ناکافی → `403`؛ شیء متعلق به دیگری → `404` یا `403`.
- Throttle (پس از ممیزی): login ۱۰/دقیقه، register ۲۰/ساعت، change-password ۱۰/ساعت، اسکن توکن ۱۲۰/دقیقه (قابل تنظیم با env `THROTTLE_AUTH_LOGIN` …). پاسخ `429`.

## ۳. فهرست سریع endpointها (برای فرانت‌اند)

Auth: **A**=ناشناس مجاز، **U**=کاربر لاگین، **S**=کارمند باشگاه (`IsGymStaff`+مجوز)، **C**=مربی، **P**=ادمین پلتفرم.
ستون تست: ✅ تست مستقیم، ◐ فقط بخشی/غیرمستقیم، ✗ بدون تست.

### accounts — `/api/accounts/`
| Method | Path | کاربرد | Auth | تست |
|---|---|---|---|---|
| POST | `otp/send/` | ارسال کد ۵رقمی پیامکی {phone_number, purpose: register\|login\|reset_password}؛ فاصلهٔ ارسال مجدد ۶۰ث، اعتبار ۱۲۰ث | A | ✅ |
| POST | `register/` | ثبت‌نام با **موبایل + otp_code** (+gender الزامی؛ password اختیاری ≥8؛ full_name, username اختیاری) → توکن | A | ✅ |
| POST | `login/` | ورود با موبایل/نام کاربری + رمز | A | ✅ |
| POST | `login/otp/` | ورود با موبایل + کد پیامکی {phone_number, otp_code, remember_me} | A | ✅ |
| POST | `password/forgot/` | فراموشی رمز: ارسال کد به موبایل {phone_number} (پاسخ ۲۰۰ یکسان برای شمارهٔ ناشناس) | A | ✅ |
| POST | `password/reset/` | تنظیم رمز جدید {phone_number, otp_code, new_password, confirm_password}؛ همهٔ refreshها باطل می‌شود | A | ✅ |
| POST | `logout/` | blacklist کردن refresh | U | ✅ |
| GET/PUT/PATCH | `profile/` | مشاهده/ویرایش پروفایل (username, full_name, gender, birth_date, avatar≤2MB) | U | ✅ |
| POST | `change-password/` | تغییر رمز (old/new/confirm) | U | ✅ |

### gym (عمومی) — `/api/gym/` و `/api/core/`
| Method | Path | کاربرد | Auth | تست |
|---|---|---|---|---|
| GET | `/api/health/` | healthcheck | A | ✗ |
| GET | `gym/categories/`, `gym/sports/`, `gym/prices/` | کاتالوگ | A | ✗ |
| GET | `gym/` | لیست باشگاه‌ها (`gender=women|men|both`, `is_open`, `access=mine`) | A | ✗ |
| GET | `gym/top/` | ۵ باشگاه محبوب | A | ✗ |
| GET | `gym/nearby/?lat&lon&radius` | باشگاه‌های نزدیک + `has_access` | U | ✅ |
| GET | `gym/<id>/` | جزئیات باشگاه | A | ✗ |
| GET | `gym/<id>/sports-access/` | رشته‌ها و دسترسی کاربر | A | ✅ |
| GET | `gym/<id>/sport/<sid>/coaches/` | مربیان رشته (نیاز اشتراک فعال شامل آن باشگاه) | U | ✅ |
| GET | `gym/<id>/sport/<sid>/schedule/` | برنامه زمانی رشته | A | ✗ |
| POST | `gym/<id>/reviews/` | ثبت نظر {rating 1–5, comment} | U | ✗ |
| GET | `core/home-sliders/` | اسلایدر صفحه اصلی | A | ✗ |

### subscriptions — `/api/subscriptions/`
| Method | Path | کاربرد | Auth | تست |
|---|---|---|---|---|
| GET | `plans/`, `plans/<id>/` | پلن‌های فعال | U | ◐ |
| POST | `purchase/` | خرید {plan_id, use_discount} → ۲۰۱ | U | ✅ |
| GET | `my/` | اشتراک تجمیعی (۴۰۴ اگر فعال نباشد) | U | ✅ |
| GET | `history/` | تاریخچه | U | ✗ |
| GET | `my-discount/` | تخفیف ناشی از توکن‌های باقیمانده | U | ✗ |
| POST | `expire/<id>/` | انقضای دستی اشتراک | ادمین (`is_staff`) | ✗ |
| GET | `subscriptions/<id>/gyms/` | باشگاه‌های یک اشتراک (فقط مالک اشتراک یا staff) | U | ✗ |
| GET | `subscriptions/me/gyms/` | باشگاه‌های اشتراک‌های فعال من | U | ✗ |

### tokens (ورود به باشگاه) — `/api/tokens/`
| Method | Path | کاربرد | Auth | تست |
|---|---|---|---|---|
| POST | `request/` | صدور/نمایش توکن ۵رقمی ۱۵ دقیقه‌ای {gym_id?} + QR | U (اشتراک فعال) | ✅ |
| GET | `my/`, `my/active/` | توکن‌های من | U | ✗ |
| POST | `validate/` | مسیر قدیمی مصرف توکن {token_code, gym_id?} | S (هر کارمند باشگاه با `attendance.create`) | ✅ |

### gym-panel (پنل باشگاه‌دار) — `/api/gym-panel/`
| Method | Path | کاربرد | Auth/مجوز | تست |
|---|---|---|---|---|
| POST | `auth/login/` | ورود کارمند | A | ◐ |
| GET | `gyms/` | باشگاه‌های من + نقش | S | ✗ |
| PATCH | `gyms/<g>/update/` | ویرایش توضیحات/تماس/ساعت کاری | S + `offering.manage` | ✅ (رد) |
| POST | `gyms/<g>/change-requests/` | تیکت تغییر نام/آدرس/مختصات | S | ✗ |
| GET | `gyms/<g>/change-requests/list/`, `tickets/<id>/` | مشاهده تیکت‌ها | S | ✗ |
| POST | `gyms/<g>/tickets/<id>/messages/` | پیام روی تیکت | S | ✗ |
| POST | `gyms/<g>/suggest-sport/` | پیشنهاد رشته | S | ✗ |
| GET/POST | `gyms/<g>/coaches/` | لیست/ساخت مربی (+ساخت حساب) | S؛ ساخت: owner یا `employee.manage` | ✅ |
| GET/PUT/PATCH/DELETE | `gyms/<g>/coaches/<id>/` | مدیریت مربی | S؛ تغییر: owner/`employee.manage` | ✅ |
| GET/POST | `gyms/<g>/customers/`, `customers/<id>/` (+PUT/PATCH/DELETE) | مشتریان (نسخه قدیمی) | `customer.view/create/update/delete` | ✅ |
| GET/POST/…| `gyms/<g>/prices/`, `prices/<id>/` | قیمت رشته‌ها | S؛ تغییر: `offering.manage` | ✅ |
| GET/POST/PUT/PATCH/DELETE | `gyms/<g>/offerings/[<id>/]` | رشته‌ها + برنامه هفتگی | `offering.manage` | ✅ |
| GET/POST/…| `gyms/<g>/courses/[<id>/]` | دوره‌ها | `course.*` | ✅ |
| POST | `gyms/<g>/courses/<c>/enroll/` | ثبت‌نام مشتری در دوره {customer, price_paid?} | `course.enroll` | ✅ |
| GET/POST/…| `gyms/<g>/members/[<id>/]` | مشتریان (نسخه گسترش‌یافته؛ multipart مجاز) | `customer.*` | ✅ |
| GET/POST | `gyms/<g>/single-sessions/` | فروش جلسه تکی (+تراکنش درآمد) | `finance.create` | ✅ |
| GET/POST | `gyms/<g>/employees/` | کارکنان | `employee.view` / `employee.manage` | ✅ |
| GET/PUT/PATCH/DELETE | `gyms/<g>/employees/<id>/` | مدیریت دسترسی کارمند | `employee.manage` (+قواعد owner) | ✅ |
| PUT | `gyms/<g>/employees/<id>/permissions/` | تنظیم مجوزهای صریح | `employee.manage` (+قواعد owner) | ✅ |
| POST | `gyms/<g>/attendance/check-in/`, `check-out/` | ورود/خروج مشتری | `attendance.create` | ✅ |
| GET | `gyms/<g>/attendance/`, `attendance/stats/` | حضور/آمار | `attendance.view` | ◐ |
| GET/POST | `gyms/<g>/finance/transactions/`, `finance/payments/` | تراکنش/پرداخت مشتری | `finance.view` / `finance.create` | ✅ |
| POST | `gyms/<g>/finance/refunds/` | استرداد (مجموع ≤ مبلغ تراکنش) | `finance.refund` | ✅ |
| GET | `gyms/<g>/finance/reports/` | گزارش روزانه/ماهانه/بدهی | `finance.report` | ✅ |
| GET | `gyms/<g>/audit-logs/` | ۲۰۰ لاگ آخر | owner/manager | ✗ |
| POST | `gyms/<g>/tokens/lookup/` | بررسی توکن بدون مصرف | `attendance.create` | ✅ |
| POST | `gyms/<g>/tokens/admit/` | تایید ورود + مصرف توکن + ثبت حضور | `attendance.create` | ✅ |
| GET | `gyms/<g>/tokens/today/` | ورودهای امروز با توکن | `attendance.view` | ✗ |

### پنل مربی — `/api/gym-panel/coach/…` و `/api/coach-panel/…`
همه: `IsGymStaff` + مربی (`IsCoach` / `IsCoachOnly`). مسیرهای `gym-panel/coach/*` عیناً زیر `coach-panel/` هم mount شده‌اند؛ برای `me/` و `analytics/` نسخهٔ `coach_panel` (اولین match) اجرا می‌شود (🔎 shadowing).

| Method | Path (پس از `/api/coach-panel/` یا `/api/gym-panel/coach/`) | کاربرد | تست |
|---|---|---|---|
| GET/PATCH | `me/` | پروفایل مربی (`?gym_id=`) | ◐ |
| GET/POST, GET/PUT/PATCH/DELETE | `gyms/<g>/students/[<id>/]` | شاگردان | ✅ (ممیزی) |
| GET/POST, GET/DELETE | `gyms/<g>/posts/[<id>/]` | پست‌های مربی | ✗ |
| GET/POST/…| `gyms/<g>/training/[<id>/]`, `diet/…`, `supplements/…` | برنامه تمرینی/غذایی/مکمل ماهانه | ✅ (ممیزی) |
| GET/POST/… | `gyms/<g>/stats/[<id>/]` | آمار ماهانه شاگرد | ✗ |
| GET | `gyms/<g>/analytics/` | آمار ماهانه (`year`, `month`) | ✅ (ورودی نامعتبر) |
| `coach-panel` فقط: exercises, workouts, prs, progress-photos, progress, leaderboard, feed (+like, comments) | بانک حرکات، جلسات تمرین، رکورد، عکس پیشرفت، نمودار، لیدربورد، شبکه اجتماعی مربی | ◐ |

> هیچ endpointی برای «خود شاگرد» جهت دیدن برنامه‌اش وجود ندارد؛ برنامه‌ها فقط برای مربی قابل دسترسی‌اند (🔎).

### پنل وب ادمین پلتفرم — `/panel/` (HTML، session، CSRF)
`login/`, `logout/`, کاربران، باشگاه‌ها (CRUD، تصاویر، ساعات پیک، کارکنان)، امکانات، دسته‌ها/رشته‌ها، مربیان، توکن‌ها (انقضا)، پلن‌ها، اشتراک‌ها (لغو)، تیکت‌ها (تایید/رد/پاسخ). فقط `is_staff|is_superuser`. همهٔ عملیات حذف/تغییر با `POST` + CSRF. (بدون تست خودکار جز ورود و guardهای افزوده‌شده در این ممیزی.)

## ۴. مسیرهای کاربر (User Journeys)

### ۴.۱ بازدیدکننده → عضو دارای اشتراک → ورود به باشگاه (✅ اغلب با تست پوشش داده شده)
```mermaid
sequenceDiagram
  participant U as کاربر (اپ)
  participant API as Fitopia API
  participant G as باشگاه‌دار
  U->>API: POST /api/accounts/register/ {phone,gender,password}
  API-->>U: 201 {tokens, user}
  U->>API: GET /api/gym/ , /api/gym/{id}/ (بدون توکن هم ممکن)
  U->>API: GET /api/subscriptions/plans/ (Bearer)
  U->>API: POST /api/subscriptions/purchase/ {plan_id}
  API-->>U: 201 {subscription, final_price}
  U->>API: POST /api/tokens/request/ {gym_id}
  API-->>U: 201 {token_code(5 رقم), qr_code, seconds_remaining=900}
  U-->>G: نمایش کد/QR
  G->>API: POST /api/gym-panel/gyms/{g}/tokens/lookup/ {token_code}
  API-->>G: {valid, user{name,phone}}
  G->>API: POST /api/gym-panel/gyms/{g}/tokens/admit/ {token_code}
  API-->>G: 200 توکن used + GymVisit + GymCustomer
```
1. **پیش‌شرط:** هیچ. **ثبت‌نام/ورود:** بدنهٔ `register` شامل `gender` الزامی است؛ ورود با `login`. خطاها: ۴۰۰ (اعتبارسنجی، شماره تکراری)، ۴۰۱ (رمز اشتباه)، ۴۲۹ (throttle).
2. **خرید:** `plan_id` از `plans/`؛ قیمت فقط از سرور خوانده می‌شود (کلاینت قیمت نمی‌فرستد). اشتراک‌های فعال قبلی لغو نمی‌شوند و جمع می‌شوند (stack). **توجه:** درگاه پرداخت در کد وجود ندارد؛ خرید بدون پرداخت ثبت می‌شود (به بخش «ریسک‌های باقی‌مانده» مراجعه کنید).
3. **توکن:** `tokens/request/` یک توکن فعال برای همان `gym_id` بازمی‌گرداند (idempotent، ۲۰۰ در تکرار). `gym_id` را از `subscriptions/me/gyms/` بگیرید؛ بدون `gym_id` بلیت سراسری است. خطاهای ۴۰۰ با `code`: `no_tokens`, `no_subscription`, `cooldown` (۴ ساعت پس از ورود تاییدشده), `gym_not_in_plan`.
4. **ورود:** فقط `admit` سهمیه (`tokens_used`) را کم می‌کند و پس از قفل‌کردن اشتراک، انقضا و سهمیه دوباره بررسی می‌شود (ممیزی). توکن مصرف‌شده دوباره ۴۰۴/۴۰۰ می‌دهد.
5. **بازیابی خطا:** توکن منقضی → دوباره `request/`؛ سهمیه تمام → خرید پلن جدید؛ `my-discount/` توکن‌های باقی‌مانده را به تخفیف تبدیل می‌کند (هر توکن ۵۰۰۰ تومان، پس از `expire`).

### ۴.۲ باشگاه‌دار (owner/manager/…)
1. `POST gym-panel/auth/login/` → توکن + لیست `gyms[{gym, role}]` ← `gym_id` از همین‌جا.
2. راه‌اندازی: `offerings/` (رشته+قیمت+برنامه) → `prices/` → `courses/` → `members/`.
3. روزانه: `attendance/check-in/` {customer_id, method, sport_id?} → `check-out/` {visit_id}. تکرار check-in برای مشتری داخل باشگاه → ۴۰۰.
4. ورود با اپ فیتوپیا: `tokens/lookup/` → `tokens/admit/`.
5. مالی: `finance/payments/` (تراکنش درآمد خودکار) → `finance/refunds/` → `finance/reports/`.
6. کارکنان: `employees/` (فقط owner/`employee.manage`) → `employees/<id>/permissions/`. قواعد امنیتی: فقط owner می‌تواند نقش owner بدهد/ویرایش/حذف کند؛ کارمند غیرمالک دسترسی خودش را تغییر نمی‌دهد.
7. تغییر نام/آدرس/مختصات: `change-requests/` (تیکت) → ادمین پلتفرم در `/panel/tickets/` تایید می‌کند (فقط فیلدهای `name,address,latitude,longitude` اعمال می‌شوند).
- مرز مالکیت: هر `gym_id` در مسیر باید `GymStaffAccess` فعال کاربر باشد؛ در غیر این‌صورت ۴۰۳. FKهای ارسالی (مربی، دوره، مشتری، تراکنش…) باید متعلق به همان باشگاه باشند وگرنه ۴۰۰.

### ۴.۳ مربی
1. حساب مربی را باشگاه‌دار با `coaches/` {username, phone_number, password (اعتبارسنجی Django), gender?} می‌سازد؛ مربی با `gym-panel/auth/login/` وارد می‌شود.
2. `students/` (اتصال اختیاری به `gym_customer` همان باشگاه / `fitopia_user` که مشتری همان باشگاه است) → `training|diet|supplements/` {student,…} → `stats/` → `analytics/?year=&month=`.
3. فقط داده‌های شاگردان خود مربی دیده/ویرایش می‌شود؛ تغییر `student` یک برنامه به شاگرد مربی دیگر ۴۰۳ می‌دهد. مربی غیرفعال (`is_active=False`) دسترسی ندارد.
4. `coach-panel/`: بانک حرکات، ثبت جلسه/ست/PR (تمرین باید عمومی یا مال همان باشگاه باشد)، عکس پیشرفت، لیدربورد، فید.

### ۴.۴ ادمین پلتفرم
`/panel/login/` (قفل ۱۵ دقیقه‌ای پس از ۱۰ تلاش ناموفق از یک IP؛ `next` فقط به همان host) → مدیریت کاربران/باشگاه‌ها/پلن‌ها/تیکت‌ها. ادمین غیر‌سوپریوزر نمی‌تواند سوپریوزر را ویرایش یا حذف کند. `POST /api/subscriptions/expire/<id>/` با JWT کاربر `is_staff`.

## ۵. یافته‌های ممیزی

### رفع‌شده (هرکدام با تست رگرسیون در `gym_panel/test_security_audit.py` که روی کد قبلی fail می‌شد)
| # | شدت | مورد | ریشه | رفع |
|---|---|---|---|---|
| 1 | **High** | سهمیه اشتراک قابل عبور بود | `GymToken.use()` اعتبار/انقضا/سهمیه اشتراک را دوباره نمی‌سنجید؛ چند توکن هم‌زمان (باشگاه‌های مختلف) مجاز بود | قفل ردیف اشتراک و بررسی `active/end_date/tokens_remaining` |
| 2 | **High** | نشت PII (نام/موبایل) | `tokens/lookup/` برای توکن مصرف‌شده، مشخصات کاربر را به هر کارمند هر باشگاه می‌داد | فقط برای باشگاه مرتبط با توکن |
| 3 | **High** | ارتقای دسترسی در کارکنان | کسی با `employee.manage` می‌توانست نقش owner بدهد، owner را ویرایش/حذف کند یا به خودش مجوز بدهد؛ `user` در ویرایش قابل تعویض؛ کارمند تکراری ⇒ خطای یکتایی/۵۰۰ احتمالی | `_guard_employee_change` + یکتایی + `user` غیرقابل‌تغییر |
| 4 | **High** | تصاحب حساب مربی | ویرایش مربی، username/phone/password کاربر لینک‌شده را می‌تغییر داد حتی اگر مالک باشگاه دیگر بود | رد تغییر اعتبارنامه برای حساب‌هایی که جای دیگر نقش دارند + `validate_password` |
| 5 | **Medium/High** | BFLA بین نقش‌ها | endpointهای قدیمی مشتری/قیمت/ویرایش باشگاه فقط عضویت را می‌سنجیدند (پذیرش/حسابدار می‌توانست مشتری حذف یا قیمت عوض کند) | مجوزهای `customer.*` و `offering.manage` |
| 6 | **Medium** | BOLA بین باشگاه‌ها/مربیان | FKهای cross-tenant (مربی/offering/دوره/تراکنش/مشتری)؛ تغییر `student` برنامه/آمار/PR به شاگرد مربی دیگر؛ `gym_customer`/`fitopia_user` دلخواه؛ تمرین خصوصی باشگاه دیگر | اعتبارسنجی مالکیت در serializer/view |
| 7 | **Medium** | استرداد نامحدود | هر استرداد تنها ≤ مبلغ تراکنش بود؛ تکرار ⇒ بیش از مبلغ | مجموع ≤ مبلغ، با قفل تراکنش |
| 8 | **Medium** | brute-force | login/register/gym-panel login/تغییر رمز/اسکن توکن بدون محدودیت (rate تعریف‌شده ولی اعمال نشده بود) | `ScopedRateThrottle` + قفل ورود `/panel/` |
| 9 | **Medium** | Open redirect | `/panel/login/?next=` | `url_has_allowed_host_and_scheme` |
| 10 | **Medium** | ادمین غیر‌سوپریوزر می‌توانست سوپریوزر را غیرفعال/تغییر دهد | نبود guard در `user_detail` | guard |
| 11 | **Medium** | ثبت‌نام همزمان در دوره از ظرفیت می‌گذشت | بدون قفل | `transaction.atomic` + `select_for_update` |
| 12 | **Medium** | HTTP 500 با ساخت حساب مربی | `create_user` بدون `gender` ⇒ `ValueError` | فیلد `gender` (پیش‌فرض male) — قبلاً ساخت حساب مربی همیشه ۵۰۰ بود |
| 13 | **Low** | ورودی نامعتبر ⇒ ۵۰۰ | `year=abc`, `days=abc`, `from=bad`, `sport_id` ناموجود, `customer_id=abc`, `gym_id=abc`, lat/lon NaN | ۴۰۰/۴۰۳ با پیام مناسب؛ محدودکردن `radius` |
| 14 | **Low** | آپلود آواتار | پسوند فایل از کلاینت بدون کنترل؛ بدون سقف حجم | allow-list پسوند + سقف ۲MB |
| 15 | **Low** | بلیت سراسری پس از شکست مصرف به باشگاه قفل می‌ماند | `update(gym_id)` پیش از `use()` | بازگردانی در شکست |
| 16 | **Low** | `validate/` به هر کاربر لاگین اجازهٔ کاوش کد ۵رقمی می‌داد | oracle 404/400/403 | فقط کارمند فعال باشگاه با `attendance.create` |
| 17 | **Low** | مربی غیرفعال همچنان از مسیر `GymStaffAccess` وارد می‌شد | `get_or_create` بدون بررسی `is_active` | رد دسترسی |
| 18 | **Low** | حسابدار می‌توانست توکن ورود را تایید کند | `or has_gym_access` بی‌اثرکنندهٔ شرط | الزام `attendance.create` |
| 19 | **Low** | فایل کلید خصوصی TLS (`localhost+2-key.pem`) در git track بود | با وجود `*.pem` در `.gitignore` | `git rm --cached` (در تاریخچه می‌ماند ⇒ باید بازتولید شود) |
| 20 | **Low** | وابستگی‌های آسیب‌پذیر (pip-audit) | Django 6.0.6, DRF 3.17.1, PyJWT 2.13.0, sqlparse 0.5.5, Pillow 12.2.0 | ارتقا به Django 6.0.8، DRF 3.18.2، PyJWT 2.15.0، sqlparse 0.6.0، Pillow 12.3.0 (تست‌ها با نسخه‌های جدید پاس شد) |
| 21 | Info | تست‌های موجود قدیمی/شکسته | ۲۵ تست به‌علت `gender` اجباری ERROR و ۲ تست انتظار رفتار قدیمی (انقضا تا نیمه‌شب، کسر هنگام صدور) داشتند | تست‌ها با رفتار واقعی (و مستند در کد) هم‌تراز شدند؛ رفتار حذف/ضعیف نشد |
| 22 | Info | migration ناقص | تغییر Meta/index بدون migration (`makemigrations --check` fail) | سه migration بدون تغییر داده افزوده شد |

### باقی‌مانده / تأیید‌نشده (نیاز به تصمیم یا زیرساخت)
| شدت | مورد |
|---|---|
| **High (کسب‌وکار)** | `POST /subscriptions/purchase/` درگاه پرداخت ندارد؛ هر کاربر لاگین‌شده اشتراک رایگان می‌گیرد و می‌تواند بی‌نهایت بار بخرد. نیاز به پیاده‌سازی/اتصال درگاه (خارج از محدودهٔ بدون اطلاعات). |
| **High (پیکربندی)** | پیش‌فرض `DJANGO_DEBUG=true` وقتی env ست نشده؛ با آن SECRET_KEY شناخته‌شده استفاده می‌شود. در production باید `DJANGO_DEBUG=false` و `DJANGO_SECRET_KEY` قوی ست باشد (Docker/.env.example این‌طور است). تغییر پیش‌فرض عمداً انجام نشد تا dev شکسته نشود. |
| **Medium** | Pillow باید به 13.x برود (advisoryهای باقی‌مانده)؛ ارتقای major انجام نشد. |
| **Medium** | `/media/` توسط Nginx برای همه باز است؛ عکس پیشرفت/شاگرد (داده حساس) در صورت دانستن URL بدون احراز هویت قابل دریافت است. پیشنهاد: media خصوصی با X-Accel-Redirect. |
| **Medium** | کلید TLS commit‌شده قبلی در تاریخچه git است؛ بازتولید گواهی. |
| **Medium** | JWT: access ۱ روزه (۱۰ روز با remember_me)، بدون rotation/refresh endpoint؛ تغییر رمز توکن‌های قبلی را باطل نمی‌کند. |
| **Low** | `POST gym/<id>/reviews/` بدون محدودیت یک‌نظر-در-کاربر و بدون ارتباط با کاربر (مدل فیلد user ندارد)؛ spam ممکن است. |
| **Low** | `/api/schema/` و `/api/swagger/` عمومی‌اند؛ لیست باشگاه/قیمت بدون pagination. |
| **Low** | `has_gym_access` به `start_date/end_date` کارمند توجه نمی‌کند؛ check-in اشتراک/جلسات مشتری تمام‌شده را مانع نمی‌شود (سیاست کسب‌وکار نامشخص). |
| **Low** | `ForcePersianMiddleware`/CORS سفارشی با `Allow-Credentials`؛ لیست مبداء مجاز از env است (بررسی شد، مشکل مستقیم نیافتیم). Redis اختیاری است و در نبود آن کش توکن غیرفعال می‌شود (رفتار عمدی). |
| تأیید‌نشده | تست بار/هم‌زمانی واقعی روی PostgreSQL (SQLite قفل ردیف را اجرا نمی‌کند؛ `select_for_update` فقط روی DB واقعی اثر دارد). `/security-review` خودکار در این محیط اجرا نشد؛ ممیزی دستی انجام شد. |

## ۶. اجرای تست‌ها
```bash
python -m venv venv && . venv/bin/activate && pip install -r req.txt
SQLITE_PATH=/tmp/test.sqlite3 python manage.py test        # 77 تست
python manage.py check
python manage.py makemigrations --check --dry-run
pip-audit -r req.txt
```

## ۷. ورود/ثبت‌نام با کد پیامکی (OTP)
- کد ۵رقمی، یک‌بارمصرف، ۱۲۰ ثانیه اعتبار، حداکثر ۵ تلاش برای هر کد، ارسال مجدد پس از ۶۰ ثانیه، ذخیره‌شده به‌صورت HMAC (مدل `accounts.PhoneOTP`). شماره به قالب `09xxxxxxxxx` نرمال می‌شود (`+98`، ارقام فارسی و … پذیرفته).
- **فعلاً کد ثابت `11111` است** (`OTP_FIXED_CODE`، پیش‌فرض `11111`) و پیامکی ارسال نمی‌شود. ⚠️ با کد ثابت هر کس شماره‌ای را بداند می‌تواند وارد شود یا رمز را ریست کند. برای استفادهٔ واقعی: `OTP_FIXED_CODE=` (خالی) و تنظیم `SMS_BACKEND` به تابع ارسال سرویس‌دهنده (`accounts/sms.py`؛ پیش‌فرض فقط لاگ می‌کند). یک هشدار `accounts.W001` در `manage.py check` هنگام فعال‌بودن کد ثابت در حالت غیر DEBUG نمایش داده می‌شود.
- جریان ثبت‌نام: `otp/send/ (register)` → `register/`. جریان ورود: `otp/send/ (login)` → `login/otp/` (یا ورود رمزی قبلی). جریان فراموشی: `password/forgot/` → `password/reset/`.
- کاربرانی که بدون رمز ثبت‌نام می‌کنند رمز قابل‌استفاده ندارند و فقط با OTP وارد می‌شوند؛ می‌توانند با «فراموشی رمز» رمز تعیین کنند.
- **تغییر ناسازگار:** `register/` اکنون `otp_code` و `phone_number` را الزامی می‌داند (ثبت‌نام فقط با username حذف شد).

## ۸. پنل مدیریت صاحبان پلتفرم (`/panel/`) — امکانات تکمیل‌شده
علاوه بر کاربران، باشگاه‌ها، پلن‌ها، اشتراک‌ها، توکن‌ها و تیکت‌ها، این بخش‌ها افزوده شد (فقط `is_staff|is_superuser`، همه با CSRF و عملیات تغییر با POST):
- **گزارش مالی و تسویه** `/panel/reports/?from=&to=&format=csv`: درآمد فروش اشتراک، تعداد اشتراک، کاربران جدید، توکن صادر/مصرف‌شده، اشتراک فعال، و برای هر باشگاه تعداد ورودهای تاییدشده با توکن و **مبلغ قابل پرداخت** (جمع قیمت ثبت‌شده در لحظهٔ ورود) + حاشیهٔ تقریبی و خروجی CSV (محافظت در برابر CSV-injection).
- **اشتراک دستی** `/panel/subscriptions/grant/` (هدیه/پشتیبانی، با موبایل یا نام کاربری) و **انقضای دستی** (توکن‌های باقیمانده به تخفیف تبدیل می‌شود؛ تکرار اثری ندارد).
- **تغییر رمز کاربر** از صفحهٔ کاربر (اعتبارسنجی رمز، بستن همهٔ نشست‌ها؛ غیرسوپریوزر نمی‌تواند رمز سوپریوزر را عوض کند).
- **اسلایدر صفحه اصلی** `/panel/sliders/` (CRUD، تصویر PNG/WebP ≤۶۰۰KB) و **نظرات کاربران** `/panel/reviews/` (جستجو، حذف).
- تست: `platform_admin/test_owner.py`.

## ۹. قرارداد نشست/توکن (به‌روزشده)
- `POST /api/accounts/token/refresh/` {refresh} → `{access}`؛ refreshِ منقضی/blacklist/کاربر غیرفعال ⇒ ۴۰۱. (rotation خاموش است؛ سیاست قبلی حفظ شد.) access تمدیدشده عمر پیش‌فرض (۱ روز) دارد، حتی اگر ورود با `remember_me` بوده باشد.
- `logout/` فقط refreshِ متعلق به همان کاربر را باطل می‌کند.
- endpointهای عمومی (ورود/ثبت‌نام/OTP، کاتالوگ باشگاه، اسلایدر) هدر `Authorization` کهنه یا نامعتبر را **نادیده** می‌گیرند؛ `gym/` و `gym/<id>/sports-access/` با توکن معتبر شخصی‌سازی می‌شوند و با توکن نامعتبر مانند ناشناس رفتار می‌کنند. endpointهای محافظت‌شده همچنان ۴۰۱ می‌دهند.
- پاسخ ۴۰۱ توکن: `{"code":"token_not_valid", ...}`؛ ۴۲۹ برای throttle.
- API عمومی باشگاه دیگر `agreed_visit_price`، `off_peak_percent`، `settlement_price_now` و شناسهٔ حساب مربی (`coaches[].user`) را برنمی‌گرداند.
- دستور جدید: `python manage.py expire_subscriptions` (cron روزانه) برای منقضی‌کردن اشتراک‌های گذشته و ساخت تخفیف.

## ۱۰. تغییرات قرارداد (سخت‌سازی دور سوم) — جزئیات در `docs/HARDENING_AND_DEPLOYMENT.md`
- `POST subscriptions/purchase/`: پلن پولی بدون درگاه ⇒ ۵۰۳ (`payment_unavailable`)؛ با درگاه ⇒ ۲۰۲ + `redirect_url`؛ پلن رایگان فوری ۲۰۱ و فقط یک‌بار (۴۰۹). جدید: `GET subscriptions/payments/<id>/` و `GET|POST subscriptions/payments/callback/<provider>/`.
- `POST gym/<id>/reviews/`: تکرار ⇒ ۴۰۹؛ جدید: `PATCH|DELETE gym/<id>/reviews/<pk>/` (فقط مالک).
- فیلدهای تصویر خصوصی (`avatar`, `photo`, `image` شاگرد/پیشرفت/پست مربی/مشتری) اکنون URL امضاشدهٔ زمان‌دار `…/api/media/private/…?s=…` هستند (به‌جای `/media/…`)؛ فرانت باید آن را مستقیم در `<img src>` بگذارد و هنگام انقضا (۱ ساعت) دوباره از API بگیرد.
- صفحه‌بندی opt-in با `?page=`/`page_size` روی لیست‌های پرحجم.
- OTP: کد ثابت در production وجود ندارد؛ بدون `SMS_BACKEND` واقعی ⇒ ۵۰۳.
