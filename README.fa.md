# TenantRAG — زیرساخت RAG چندمستأجری برای بک‌اند سامانه‌های SaaS

**میکروسرویس RAG چندمستأجری مبتنی بر FastAPI برای توسعه‌دهندگان سامانه‌های ابری و سازمانی.**

[![CI](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tenant-rag.svg)](https://pypi.org/project/tenant-rag/)
[![Python](https://img.shields.io/badge/Python-3.11.5%2B%20%7C%203.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.141+-009688.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**نسخه منتشرشده:** [TenantRAG 1.0.0](https://pypi.org/project/tenant-rag/1.0.0/) و [آرتیفکت‌های انتشار](https://github.com/dibbed/tenant-rag/releases/tag/v1.0.0). نصب بسته با `pip install tenant-rag==1.0.0`؛ برای [راه‌اندازی PostgreSQL و مهاجرت Alembic](docs/ONBOARDING.fa.md) همچنان از مخزن سورس استفاده کنید.

**نسخه آزمایشی 2.0.0b2 (امنیت و سازگاری):** برای ارزیابی محلی با FAISS و داده مصنوعی، نه محیط تولید. برای هر مجموعه داده یک worker و یک مالک لازم است. Chroma از مسیرهای نصب حذف شده است؛ Qdrant Server، OCR و ارائه‌دهندگان غیرمرجع هنوز مشروط یا آزمایشی هستند. ممیزی موفق وابستگی‌ها به معنی تأیید اجرای واقعی نیست. مهاجرت و بازیابی، هم‌زمانی، مدل واقعی و آزمون پایداری هنوز نیازمند تأیید هستند. پیش‌فرض بازیابی و تصمیم پژوهشی NO-GO تغییر نکرده‌اند. [محدوده و مهاجرت نسخه بتا](docs/PUBLISHING.md#20-beta-scope).

نسخه‌های پشتیبانی‌شده پایتون: 3.11.5 تا 3.12. پشتیبانی از 3.10 به دلیل به‌روزرسانی امنیتی وابستگی‌ها پایان یافته است.

پروژه **TenantRAG** یک میکروسرویس مستقل و API-محور به زبان پایتون است که امکان پیاده‌سازی تولید تقویت‌شده با بازیابی اطلاعات (**RAG**) را با تمرکز ویژه بر **جداسازی داده‌های چندمستأجری (Multi-Tenancy)** فراهم می‌سازد. در این سامانه، مخازن برداری هر سازمان در دایرکتوری‌های مجزا ذخیره شده، کش معنایی به شناسه مستأجر مقید است و احراز هویت با کلیدهای API بر پایه هش نمک‌دار scrypt انجام می‌پذیرد.

> [!NOTE]
> **English Documentation**: مستندات انگلیسی به همراه جزئیات معماری در فایل [README.md](README.md) در دسترس است.

---

![تصویر معرفی TenantRAG](docs/media/social-preview.png)

## چه زمانی این ابزار کاربرد دارد؟

- هدایت هر درخواست به مخزن برداری و کش معنایی اختصاصی همان مستأجر و احراز هویت با کلیدهای API هش‌شده (`scrypt`).
- ترکیب بازیابی BM25 و برداری با نرمال‌سازی دوزبانه (فارسی/انگلیسی)، ادغام امتیاز و رتبه در روش فعلی و رتبه‌بندی مجدد اختیاری.
- بازتولید [ارزیابی آفلاین ۱۶۰ پرسشی](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md) و بررسی [پیکره ارزیابی](evals/README.md).

| راهبرد روی مجموعه held-out (۶۰ پرسش) | Recall@5 | Citation F1 | p95 گزارش‌شده (ms) |
| --- | ---: | ---: | ---: |
| BM25 | 0.9851 | 0.8761 | 1.496 |
| Dense | 0.8958 | 0.8261 | 4.541 |
| Hybrid | 0.9851 | 0.8761 | 5.237 |
| Hybrid + reranking | 0.9851 | 0.8761 | 13.395 |

اعداد بالا با امبدر دترمینستیک آفلاین و امتیازدهی محلی گزارش شده‌اند و به معنی کیفیت مدل برخط، تأخیر تولید یا معیار مستقل خارجی نیستند. [جزئیات روش‌شناسی و محدودیت‌ها](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md).

**پژوهش اکتشافی Phase 6:** [گزارش نهایی پذیرش محدود](docs/research/retrieval-optimization/FINAL_PHASE6_ACCEPTANCE.md). RRF و Linear گزینه‌های اختیاری هستند؛ راهبرد پیش‌فرض قدیمی حفظ شده است.

---

## ⚡ راه‌اندازی سریع در ۶۰ ثانیه

### ۱. نصب و آماده‌سازی محیط

```bash
# دریافت مخزن
git clone https://github.com/dibbed/tenant-rag.git
cd tenant-rag

# ایجاد و فعال‌سازی محیط مجازی
python -m venv venv
# در ویندوز (PowerShell):
.\venv\Scripts\Activate.ps1
# در لینوکس / مکینتاش:
source venv/bin/activate

# نصب وابستگی‌ها
pip install -r requirements.txt
pip install -e . --no-deps

# تنظیم فایل متغیرهای محیطی
cp env.example .env
# نکته: مقدار MULTI_TENANT_ENABLED=true در .env جداسازی داده‌ها و احراز هویت کلیدهای API را فعال می‌کند.
# در صورت غیرفعال بودن، درخواست‌های API با خطای HTTP 401 رد می‌شوند، مگر آنکه ENVIRONMENT=development و ALLOW_ANONYMOUS=true هر دو تنظیم شده باشند (ناامن و فقط برای توسعه محلی).
```

### ۲. اجرای سرور API

```bash
python main.py
# سرور بر روی پورت 8000 اجرا می‌شود: http://localhost:8000
# مستندات تعاملی Swagger: http://localhost:8000/docs
```

### ۳. ایجاد مستأجر و کلید API (از طریق CLI)

```bash
# ایجاد مستأجر جدید
tenantrag tenant create --tenant-id acme_corp --name "Acme Corporation"

# صدور کلید دسترسی امن (کلید فقط یک‌بار نمایش داده می‌شود)
tenantrag tenant create-key --tenant-id acme_corp --name "backend_api"
# قالب کلید چاپ‌شده rgb_<key_id>_<secret> است، برای نمونه: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000
```

### ۴. بارگذاری و ایندکس سند (cURL)

```bash
curl -X POST "http://localhost:8000/api/v1/documents/text" \
  -H "X-Tenant-ID: acme_corp" \
  -H "X-API-Key: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000" \
  -H "Content-Type: application/json" \
  -d '{
    "text": "کارکنان شرکت مجاز هستند سالانه تا سقف ۵۰۰ دلار بابت تجهیزات دورکاری هزینه دریافت کنند.",
    "title": "expense_policy_2026"
  }'
```

### ۵. پرسش و دریافت پاسخ با ارجاع مستند (cURL)

```bash
curl -X POST "http://localhost:8000/api/v1/query" \
  -H "X-Tenant-ID: acme_corp" \
  -H "X-API-Key: rgb_9f8a2b3c4d5e6f708192a3b4c5d6e7f8_EXAMPLE-SECRET-DO-NOT-USE-0000000000000" \
  -H "Content-Type: application/json" \
  -d '{
    "question": "سقف بودجه سالانه تجهیزات دورکاری چقدر است؟",
    "language": "fa"
  }'
```

**نمونه پاسخ سرور:**
```json
{
  "answer": "بر اساس خط‌مشی ثبت‌شده، کارکنان مجاز به دریافت سالانه تا سقف ۵۰۰ دلار جهت تجهیزات دورکاری هستند.",
  "sources": ["expense_policy_2026"],
  "confidence_score": 0.95,
  "processing_time": 0.38,
  "language": "fa"
}
```

---

## 🏢 معماری جداسازی داده‌ها در مدل چندمستأجری

برخلاف سامانه‌هایی که داده‌های کاربران مختلف را در یک کالکشن مشترک تنها با متادیتا فیلتر می‌کنند، TenantRAG از **تفکیک فیزیکی دایرکتوری‌ها** استفاده می‌کند:

```
درخواست کلاینت (X-Tenant-ID: acme_corp, X-API-Key: rgb_...)
       │
       ▼
┌────────────────────────────────────────────────────────┐
│ لایه FastAPI (احراز هویت و بررسی مرز دسترسی مستأجر)   │
└───────────────────────────┬────────────────────────────┘
                            │
              ┌─────────────┴─────────────┐
              ▼                           ▼
    ┌──────────────────┐        ┌──────────────────┐
    │ Tenant A: Acme   │        │ Tenant B: Beta   │
    ├──────────────────┤        ├──────────────────┤
    │ • کش اختصاصی     │        │ • کش اختصاصی     │
    │ • مخزن FAISS A   │        │ • مخزن FAISS B   │
    │   data/vector_   │        │   data/vector_   │
    │   stores/acme/   │        │   stores/beta/   │
    └──────────────────┘        └──────────────────┘
```

- **تفکیک در سطح سیستم فایل:** فایل‌های ایندکس هر مستأجر در پوشه مجزا (`data/vector_stores/<tenant_id>/`) ذخیره می‌شوند. مستأجر A به هیچ عنوان امکان جستجو یا ویرایش ایندکس‌های مستأجر B را ندارد.
- **کش معنایی مقید به مستأجر:** ورودی‌های کش حاوی `tenant_id` بوده و محاسبات شباهت کسینوسی منحصراً در محدوده داده‌های همان مستأجر انجام می‌گیرد.
- **جداسازی مسیر از هویت:** هویت کاربر (`X-API-Key`) مستقل از هدر مسیر (`X-Tenant-ID`) سنجیده می‌شود. تلاش برای دسترسی به مستأجر دیگر با خطای `HTTP 403 Forbidden` مسدود می‌گردد.
- *توضیح فنی:* جداسازی بر پایه پارتیشن‌بندی دایرکتوری‌ها و تفکیک پرس‌وجوهاست؛ فایل‌های روی دیسک رمزنگاری شده نیستند. برای اطلاعات تکمیلی به [SECURITY.md](SECURITY.md) مراجعه کنید.

---

## 🏛️ دیاگرام معماری سیستم

```mermaid
flowchart TD
    Client["کلاینت‌های متصل<br/>(بک‌اند سامانه‌های SaaS، وب‌هوک‌ها، میکروسرویس‌ها)"]

    subgraph Transport ["۱. لایه ارتباطی و امنیت HTTP (FastAPI)"]
        RL["محدودساز نرخ درخواست<br/>(به ازای کاربر احرازشده یا نشانی کلاینت، HTTP 429)"]
        BodyLimit["محدودیت اندازه درخواست<br/>(HTTP 413)"]
        Proxy["تشخیص نشانی کلاینت<br/>(فقط از پراکسی‌های مورد اعتماد)"]
        CORS["فهرست مجاز مبدأهای CORS<br/>(به‌طور پیش‌فرض هیچ مبدأیی مجاز نیست)"]
        AuthResolver["احراز هویت هویت کاربر<br/>(X-API-Key / Bearer Token)"]
        TenantBoundary["اعتبارسنجی مرز مستأجر<br/>(تطبیق X-Tenant-ID و بررسی وضعیت فعال)"]
        APIRouter["مسیریاب اصلی REST (/api/v1)"]
    end

    subgraph ServiceLayer ["۲. لایه سرویس‌ها و هماهنگی"]
        IntService["IntegrationService<br/>(مدیریت چرخه حیات سامانه)"]
        RAGService["RAGService<br/>(خط لوله پرسش، بارگذاری سند، بازنشانی)"]
        TenantMgr["TenantManager & TenantAuth<br/>(PostgreSQL RLS، SQLAlchemy async و scrypt)"]
        PluginMgr["PluginManager<br/>(موتور افزونه‌های درون‌پردازشی با تفکیک خطا)"]
    end

    subgraph CacheSystem ["۳. سیستم کش چند لایه"]
        SemanticCache["کش معنایی SemanticCache<br/>(تفکیک‌شده بر اساس مستأجر با شباهت کسینوسی)"]
        L1Cache["کش حافظه L1"]
        L2Cache["کش توزیع‌شده Redis L2 (اختیاری)"]
    end

    subgraph RAGCore ["۴. هسته پردازشی RAG"]
        Loaders["لودرها<br/>(PDF, DOCX, XLSX, PPTX, HTML, Markdown, OCR)"]
        Chunkers["چانکرها<br/>(توکنی، معنایی، سلسله‌مراتبی، تطبیقی)"]
        Embedders["امبدینگ‌ها<br/>(SentenceTransformers, OpenAI)"]
        Stores["پایگاه‌های برداری<br/>(FAISS با async_lock، Qdrant مشروط)"]
        QAChain["زنجیره تولید پاسخ QAChain<br/>(پرامپت‌های اختصاصی دوزبانه و ارجاع منبع)"]
    end

    subgraph Providers ["۵. ارائه‌دهندگان مدل‌های زبانی (LLM)"]
        OpenAI["OpenAI (GPT-4o, GPT-3.5)"]
        Claude["Anthropic Claude"]
        OpenRouter["OpenRouter (مدل‌های متن‌باز و تجاری)"]
        Ollama["Ollama (مدل‌های محلی آفلاین)"]
        HFLocal["HuggingFace Local (اجرای آفلاین CPU/GPU)"]
    end

    Client --> Proxy --> CORS --> RL --> BodyLimit --> AuthResolver --> TenantBoundary --> APIRouter
    APIRouter --> IntService
    APIRouter --> RAGService

    RAGService <--> PluginMgr
    RAGService <--> TenantMgr
    RAGService <--> SemanticCache

    RAGService --> Loaders --> Chunkers --> Embedders --> Stores
    RAGService --> Stores --> QAChain --> Providers
    SemanticCache --> L1Cache
    SemanticCache --> L2Cache
```

---

## ✨ قابلیت‌های تأییدشده سامانه

1. **طراحی بومی برای چندمستأجری:** PostgreSQL منبع اصلی تنظیمات مستأجر، کاربران، کلیدهای API، نشست‌ها، سهمیه، مصرف و audit است و RLS مرز ردیف‌های هر مستأجر را اعمال می‌کند. مخازن برداری و کش نیز به ازای هر مستأجر جدا می‌مانند.
2. **معماری مستقل و Headless:** ارائه به عنوان یک میکروسرویس REST API سبک بدون تحمیل رابط کاربری سنگین؛ ایده‌آل برای یکپارچه‌سازی با سامانه‌های موجود.
3. **کش معنایی مقید به مستأجر:** بازاستفاده از پاسخ‌های پرسش‌های مشابه معنایی از طریق محاسبه شباهت کسینوسی در محدوده داده‌های همان مستأجر.
4. **پشتیبانی از پایگاه‌های برداری استاندارد:** اتصال به مخازن **FAISS** (همراه با قفل‌های غیرهمزمان برای رفع تداخل فایل‌ها)، و **Qdrant** به صورت مشروط. در کاندیدای منتشرنشده فاز ۷، Chroma خارج از محدوده پشتیبانی است.
5. **اتصال به مدل‌های متنوع LLM:** امکان کار با **OpenAI**، **Anthropic Claude**، **OpenRouter**، **Ollama** (مدل‌های محلی آفلاین) و **HuggingFace Local**.
6. **ذخیره کلیدها با هش نمک‌دار scrypt:** کلیدهای دسترسی با قالب `rgb_<key_id>_<secret>` فقط به صورت هش نمک‌دار scrypt ذخیره و با شناسه کلید جستجو می‌شوند. اعتبارسنجی با مقایسه زمان‌ثابت (`hmac.compare_digest`) انجام می‌شود و کلیدهای قدیمی SHA-256 پذیرفته نمی‌شوند.
7. **سازگاری تراکنشی بین workerها:** PostgreSQL و به‌روزرسانی‌های اتمیک سهمیه/مصرف، لغو کلید و نشست را بین workerها هماهنگ می‌کنند. در صورت استفاده از FAISS، `asyncio.Lock` همچنان از عملیات فایل محلی محافظت می‌کند.
8. **افزونه‌های درون‌پردازشی با ایزولاسیون خطا:** امکان اجرای هوک‌های مختلف پردازشی بدون اینکه خطای یک افزونه موجب قطعی درخواست کلاینت شود.
9. **پشتیبانی دوزبانه انگلیسی و فارسی:** شناسایی علائم نگارشی فارسی (`؟`، `؛`، `،`) در تقطیع متن، تبدیل ارقام فارسی، تنظیم پیش‌فرض OCR به `fas+eng` و الگوهای پرامپت بومی‌سازی‌شده.
10. **واسط خط فرمان (`tenantrag`):** ابزار CLI کاربردی جهت مدیریت مستأجران، صدور و لغو کلیدها، مهاجرت مخازن و ارزیابی عملکرد.

---

## 📡 مرجع مسیرهای API

| متد | مسیر (Endpoint) | شرح عملکرد | نیاز به احراز هویت |
|:---|:---|:---|:---|
| `GET` | `/health` / `/api/v1/health` | بررسی سلامت سرویس و وضعیت اجزا | خیر |
| `POST` | `/api/v1/query` | پرسش از اسناد با ارجاع منبع و شاخص اعتماد | بله (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/text` | ثبت متن خام در ایندکس مستأجر | بله (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/upload` | بارگذاری فایل سند (PDF, DOCX, XLSX و ...) | بله (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/url` | استخراج و ایندکس محتوا از نشانی وب | بله (`X-API-Key`, `X-Tenant-ID`) |
| `POST` | `/api/v1/documents/reset` | پاک‌سازی ایندکس‌ها و کش مستأجر (بدون بدنه) | بله (`super_admin`، `admin` همان مستأجر، یا مجوز `delete_documents`) |

---

## 🛠️ راهنمای ابزار خط فرمان (CLI)

دستور `tenantrag` (دارای نام مستعار `ragbot-cli` برای حفظ سازگاری گذشته):

```bash
# راهنمای کلی دستورات
tenantrag --help

# ایجاد مستأجر جدید
tenantrag tenant create --tenant-id org_alpha --name "Alpha Organization"

# صدور کلید دسترسی
tenantrag tenant create-key --tenant-id org_alpha --name "production_key"

# مشاهده کلیدهای فعال
tenantrag tenant list-keys --tenant-id org_alpha

# لغو کلید دسترسی
tenantrag tenant revoke-key --tenant-id org_alpha --key-id <key_id>

# ایندکس فایل محلی با مشخص کردن مستأجر
tenantrag ingest --file handbook.pdf --tenant-id org_alpha

# پرسش از مستأجر با CLI
tenantrag query --question "مفاد سیاست چیست؟" --tenant-id org_alpha
```

---

## 📊 بنچمارک‌های تجدیدپذیر

مجموعه بنچمارک جامع و تکرارپذیر در پوشه `benchmarks/` همراه با گزارش [performance-report.md](docs/reviews/tenant-rag-hardening/performance-report.md) در دسترس است:

```bash
# اجرای کامل بنچمارک‌ها (شروع سرد، مقیاس ۱..۱۰۰۰ مستأجر، تزریق خطا، کش و پروفایل)
python -m benchmarks.run_benchmarks --output benchmarks/results_latest.json

# اسکریپت‌های سنجش مجزا
python benchmarks/bench_cache.py --iterations 50
python benchmarks/bench_memory.py --chunks 1000
python benchmarks/bench_concurrency.py --concurrency 10 --tenants 3 --ops 10
python benchmarks/bench_ingest.py --backend faiss --chunks 500
```

---

## 🧪 تست‌ها و اعتبارسنجی

مجموعه تست‌های خودکار در محیط ایزوله پردازنده (CPU Isolation) اجرا می‌شوند:

```powershell
# اجرای تست‌ها در ویندوز (PowerShell):
$env:CUDA_VISIBLE_DEVICES = ""
$env:TORCH_DEVICE = "cpu"
pytest -q
```

وضعیت زنده اجرای تست‌ها و تحلیل ایستا از طریق نشانگر [Verification Pipeline](https://github.com/dibbed/tenant-rag/actions/workflows/ci.yml) روی پایتون `3.11` و `3.12` در دسترس است (شامل تست‌های کامل و امنیتی، پایگاه داده واقعی PostgreSQL 17، ممیزی وابستگی‌ها، اسکن اسرار، SBOM، ساخت کانتینر و کنترل‌های مسدودکننده Ruff، MyPy، Bandit و ارزیابی RAG). گزارش اجرای محلی و CI در [execution-log.md](docs/reviews/tenant-rag-hardening/execution-log.md) و [evidence-index.md](docs/reviews/tenant-rag-hardening/evidence-index.md) ثبت شده است. جزئیات در [docs/features/security-verification-pipeline/README.md](docs/features/security-verification-pipeline/README.md).

---

## 🐳 راه‌اندازی با داکر (Docker)

پیکربندی کانتینر در فایل‌های `Dockerfile` و `docker-compose.yml` آماده استفاده است:

```bash
# ساخت و اجرای کانتینر روی پورت 8000
docker compose up --build -d

# بررسی سلامت سرویس
curl http://localhost:8000/api/v1/health
```

---

## 📚 فهرست مستندات

- 🛡️ [سند امنیت و مرزبندی مستأجران](SECURITY.md)
- 🤝 [راهنمای مشارکت در پروژه](CONTRIBUTING.md)
- 📖 [راهنمای جامع معماری](docs/ARCHITECTURE.md)
- 📡 [مشخصات کامل REST API](docs/API.md)
- ⚙️ [تنظیمات و پیکربندی](docs/configuration.md)
- 🚀 [راهنمای استقرار در سرور](docs/DEPLOYMENT.md)
- 🧭 [راهنمای کامل راه‌اندازی و بهره‌برداری (`FA`)](docs/ONBOARDING.fa.md) | [Onboarding (`EN`)](docs/ONBOARDING.md)
- 👥 [دموی ایزوله‌سازی دومستاجری (`examples/two_tenant_demo.py`)](examples/two_tenant_demo.py)
- 🏛️ [مطالعه موردی: جداسازی مستاجران و PostgreSQL RLS](docs/architecture/tenant-partitioning-rls-case-study.md)
- 📝 [ثبت تصمیمات معماری (`docs/adr/`)](docs/adr/README.md)
- ⚖️ [مقایسه معماری (`docs/COMPARISON.md`)](docs/COMPARISON.md)
- 🛡️ [گزارش نهایی سخت‌سازی و آمادگی انتشار](docs/reviews/tenant-rag-hardening/final-report.md)
- 🗄️ [پایگاه‌های برداری](docs/VECTOR_STORES.md)
- 📚 [پشتیبانی از فرمت‌های اسناد](docs/MULTI_FORMAT_SUPPORT.md)
- 💡 [نمونه‌های کاربردی](docs/EXAMPLES.md)
- ❓ [پرسش‌های متداول (FAQ)](docs/FAQ.md)
- 📜 [تاریخچه تغییرات](CHANGELOG.md)
- 📊 [گزارش کارایی و بهینه‌سازی](docs/reviews/tenant-rag-hardening/performance-report.md)
- 🧪 [گزارش ارزیابی دوزبانه RAG](docs/reviews/tenant-rag-hardening/rag-evaluation-report.md)
- 🚀 [نقطه شروع و محدودیت‌ها](docs/START_HERE.md)
- 🗂️ [آرشیو مستندات تاریخی](docs/legacy/README.md)

---

## 📄 مجوز (License)

مجوز MIT © 2025–2026 تیم توسعه TenantRAG.


## نگه‌دارنده پروژه

این پروژه توسط **علی خلیلی (Dibbed / ItsDibbed)** نگه‌داری می‌شود.

- [وب‌سایت و پروفایل رسمی](https://dibbed.github.io/fa/about/)
- [پروفایل گیت‌هاب](https://github.com/dibbed)
- [لینکدین](https://www.linkedin.com/in/itsdibbed/)
- [تلگرام](https://t.me/dibbed)
