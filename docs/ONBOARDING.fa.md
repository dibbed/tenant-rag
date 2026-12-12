# راهنمای گام‌به‌گام راه‌اندازی و بهره‌برداری TenantRAG (`FA`)

این راهنما مسیر کامل راه‌اندازی TenantRAG را از یک محیط خام Python 3.11/3.12 تا اجرای سرور چندمستاجری با PostgreSQL Row-Level Security (RLS)، جداسازی برداری FAISS و کش/محدودکننده نرخ Redis تا پاک‌سازی نهایی شرح می‌دهد.

> **وضعیت انتشار PyPI:** [TenantRAG 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) منتشر شده است. نصب مستقل روی Python 3.12.8 ویندوز، بررسی وابستگی‌ها و اجرای راهنمای CLI موفق بود. برای مراحل کامل PostgreSQL/Alembic زیر، از مخزن سورس استفاده کنید. [راهنمای انتشار](PUBLISHING.md).

> **دامنه مهاجرت فاز ۷:** نسخه 1.0.0 همچنان انتشار پایدار و [2.0.0b2](https://pypi.org/project/tenant-rag/2.0.0b2/) انتشار آزمایشی است. اصلاحات بازیابی کاندیدای سورس فعلی داخل این بسته‌های منتشرشده نیستند. مهاجرت از بسته‌های واقعی 1.0.0 و b1 در محیط آزمایشی مستقل PostgreSQL 17 و FAISS بررسی شده است. Alembic را از سورس متناظر نسخه اجرا کنید. ابتدا تنها مالک سرویس را متوقف کرده، نسخه دقیق قبلی و Snapshot معتبر را حفظ کنید؛ مهاجرت و بازیابی را روی دیتابیس و مسیر تازه انجام دهید و قبل از تغییر مالک، RLS، احراز هویت، شناسه‌ها، ارجاع‌ها و سلامت سرویس را بررسی کنید. Downgrade درجا مجاز نیست.

راهنماهای [مهاجرت](releases/phase7/MIGRATION_QUALIFICATION.md)، [پشتیبان رمزنگاری‌شده](releases/phase7/RECOVERY_RUNBOOK.md)، [فعال‌سازی](releases/phase7/RECOVERY_ACTIVATION_QUALIFICATION.md) و [تطبیق عملیات نیمه‌کاره](releases/phase7/PENDING_MUTATION_RECOVERY.md) را بخوانید. دامنه مرجع بازیابی، کل استقرار Linux محلی با PostgreSQL 17 و FAISS است. بازیابی مستقل Tenant، Qdrant و بازیابی بومی ویندوز تأیید نشده‌اند. فایل‌های اصلی مجاز و کلیدهای رمزنگاری را جداگانه حفظ کنید. تست مصنوعی به معنی تأیید Production یا انتشار Stable v2 نیست.

---

## ۱. پیش‌نیازها

- **پایتون:** نسخه 3.11.5 تا 3.12
- **PostgreSQL 17:** برای نگهداری معتبر داده‌های چندمستاجری و اعمال RLS الزامی است
- **Redis 6/7+:** اختیاری؛ برای کش توزیع‌شده L2 و محدودسازی نرخ مشترک بین چند پردازش توصیه می‌شود
- **کلید API ارائه‌دهنده مدل** (OpenAI، OpenRouter یا Anthropic برای پاسخ‌دهی زنده) **یا** استفاده از حالت آفلاین قطعی (`--mode offline`) برای دمو و ارزیابی بدون نیاز به کلید خارجی

---

## ۲. نصب و پیکربندی اولیه محیط

```bash
git clone https://github.com/dibbed/tenant-rag.git
cd tenant-rag

# محیط تکرارپذیر پیشنهادی با uv:
python -m pip install "uv==0.13.14"
uv sync --frozen --extra vectorstores --extra dev --extra test

# یا با venv و pip استاندارد:
python -m venv .venv
source .venv/bin/activate        # در Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[vectorstores]"
```

ساخت فایل تنظیمات `.env` از روی الگوی بسته‌بندی‌شده (درون مخزن یا خارج از آن کار می‌کند):

```bash
ragbot-setup --template example
```

فایل `.env` را با مقادیر امن محیط خود ویرایش کنید (هرگز کلید واقعی را در مخزن commit نکنید):

```env
ENVIRONMENT=production
HOST=127.0.0.1
PORT=8000

MULTI_TENANT_ENABLED=true
MULTI_TENANT_MAX_CACHED_TENANT_STORES=64

# نقش اجرایی غیرمالک با NOBYPASSRLS
DATABASE_URL=postgresql+asyncpg://tenantrag_app:<runtime_password>@127.0.0.1:5432/tenantrag

# Redis اختیاری برای کش و rate limit توزیع‌شده
ENABLE_REDIS=true
REDIS_URL=redis://127.0.0.1:6379/0
SECURITY_RATE_LIMIT_STORAGE_URL=redis://127.0.0.1:6379/1

VECTOR_DB=faiss
VECTOR_STORE_DEFAULT_STORE=faiss

# تنظیمات مدل و امبدینگ (برای پرس‌وجوی زنده جایگزین شود)
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=<your_provider_api_key>
```

> **حالت تک‌مستاجری محلی:** وقتی `MULTI_TENANT_ENABLED=false` است، دسترسی ناشناس به صورت پیش‌فرض رد می‌شود (`401`) مگر هر دو مقدار `ENVIRONMENT=development` و `ALLOW_ANONYMOUS=true` صراحتا تنظیم شوند. در حالت چندمستاجری (`MULTI_TENANT_ENABLED=true`)، مقدار `ALLOW_ANONYMOUS` نادیده گرفته شده و اعتبارنامه همیشه الزامی است.

---

## ۳. راه‌اندازی PostgreSQL، اجرای Migration و نقش کم‌دسترسی

TenantRAG نقش **مالک Migration** (`tenantrag_owner`) را از نقش **اجرایی برنامه** (`tenantrag_app` با `NOSUPERUSER` و `NOBYPASSRLS` و `NOINHERIT`) جدا نگه می‌دارد:

این دستورات را مدیر پایگاه داده اجرا کند. مجوز پارامتر اختصاصی فقط برای مالک Migration است، نه نقش اجرایی. هنگام بازیابی منطقی، مجوزهای توابع را حفظ کنید.

```sql
CREATE ROLE tenantrag_owner LOGIN PASSWORD '<owner_password>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT SET ON PARAMETER "app.is_system_admin" TO tenantrag_owner;
CREATE DATABASE tenantrag OWNER tenantrag_owner;

\c tenantrag

CREATE ROLE tenantrag_app
    LOGIN
    PASSWORD '<runtime_password>'
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOBYPASSRLS;
```

اجرای Migrationهای Alembic با نقش مالک:

```bash
DATABASE_URL="postgresql+asyncpg://tenantrag_owner:<owner_password>@127.0.0.1:5432/tenantrag" \
  python -m alembic upgrade head
```

اعطای دسترسی حداقلی به نقش اجرایی (جزئیات کامل در [مستند PostgreSQL Multi-Tenancy](features/postgresql-multitenancy/README.md)):

```sql
GRANT CONNECT ON DATABASE tenantrag TO tenantrag_app;
GRANT USAGE ON SCHEMA public TO tenantrag_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO tenantrag_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.lookup_api_key_auth(text) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.lookup_session_auth(text) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.list_tenant_ids_admin(boolean) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.deactivate_expired_api_keys_admin(timestamptz) TO tenantrag_app;
GRANT EXECUTE ON FUNCTION public.delete_expired_sessions_admin(timestamptz) TO tenantrag_app;
```

---

## ۴. آزمایش جریان کامل دومستاجری (دموی خودکار و دستی)

### روش الف: اجرای دموی خودکار و تکرارپذیر بدون نیاز به کلید LLM

```bash
# اجرای مستقل آفلاین (FAISS مجزا + SemanticCache + احراز هویت scrypt + مسیرهای HTTP)
python examples/two_tenant_demo.py --mode offline

# اجرای همان جریان با PostgreSQL 17 واقعی و پاک‌سازی خودکار مستاجران آزمایشی
python examples/two_tenant_demo.py --mode offline \
  --database-url "postgresql+asyncpg://tenantrag_owner:<owner_password>@127.0.0.1:5432/tenantrag"
```

### روش ب: گام‌های دستی با CLI و HTTP

1. **ایجاد دو مستاجر و صدور کلید API:**

   ```bash
   tenantrag tenant create --tenant-id tenant_alpha --name "Alpha Corp" --tier free --plan trial
   tenantrag tenant create --tenant-id tenant_beta  --name "Beta Inc"  --tier free --plan trial

   tenantrag tenant create-api-key --tenant-id tenant_alpha --name "alpha-ops"
   tenantrag tenant create-api-key --tenant-id tenant_beta  --name "beta-ops"
   ```

   > کلید خام با فرمت `rgb_<key_id>_<secret>` فقط یک‌بار هنگام ساخت نمایش داده می‌شود؛ در پایگاه‌داده فقط هش `scrypt` نگهداری می‌شود.

2. **اجرای سرور API:**

   ```bash
   uvicorn ragbot.api.app:app --host 127.0.0.1 --port 8000
   ```

3. **درج اسناد مجزا (`POST /api/v1/documents/text`):**

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/text \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"title": "alpha_sla", "text": "Alpha guarantees 99.95% uptime and routes alerts to noc-alpha@example.invalid."}'

   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/text \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <beta_api_key>" \
     -d '{"title": "beta_sla", "text": "Beta guarantees 99.50% uptime and routes alerts to ops-beta@example.invalid."}'
   ```

4. **پرس‌وجو، مشاهده کش معنایی و بررسی عدم نشت بین مستاجران:**

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'

   # درخواست تکراری برای بررسی cache hit (در صورت confidence > 0.7 مقدار metadata.cached = true است)
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'

   # پرس‌وجوی مستاجر Beta فقط منابع Beta را برمی‌گرداند
   curl -s -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <beta_api_key>" \
     -d '{"question": "What is our SLA uptime target?", "top_k": 4}'
   ```

5. **بررسی مسدودشدن درخواست بین‌مستاجری (`403 Forbidden`):**

   ```bash
   curl -i -X POST http://127.0.0.1:8000/api/v1/query \
     -H "Content-Type: application/json" \
     -H "X-API-Key: <alpha_api_key>" \
     -H "X-Tenant-ID: tenant_beta" \
     -d '{"question": "What is our SLA uptime target?"}'
   ```

6. **بازنشانی دانش‌نامه فقط برای مستاجر Alpha (`200 OK`):**
   نیازمند نقش `admin` به همراه مجوز `delete_documents` (یا `super_admin` با هدر `X-Tenant-ID`) و بدنه خالی است:

   ```bash
   curl -s -X POST http://127.0.0.1:8000/api/v1/documents/reset \
     -H "X-API-Key: <alpha_admin_key>"
   ```

7. **ابطال فوری کلید API (`401 Unauthorized` در درخواست بعدی):**

   ```bash
   tenantrag tenant list-api-keys --tenant-id tenant_alpha
   tenantrag tenant revoke-api-key --tenant-id tenant_alpha --key-id <key_id>
   ```

---

## ۵. راستی‌آزمایی و پاک‌سازی نهایی

```bash
python scripts/verification/run_rag_eval.py
python scripts/verification/secret_scan.py

# حذف پایگاه‌داده آزمایشی پس از پایان تست:
dropdb --if-exists tenantrag_test
```

برای قرارداد دقیق مسیرها به [API Reference](API.md) و برای مرزهای امنیتی و رفع خطاهای متداول (`401`، `403`، `413`، `429`، `503`) به [SECURITY.md](../SECURITY.md) و [Edge Protection](features/edge-protection/README.md) مراجعه کنید.
