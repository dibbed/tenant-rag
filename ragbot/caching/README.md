# 🔄 Semantic Caching System

سیستم کش معنایی پیشرفته برای بهبود عملکرد و کاهش مصرف منابع در سیستم RAGBot.

## 📋 Overview

این سیستم شامل چندین لایه کش است که بر اساس شباهت معنایی پرسش‌ها، پاسخ‌های مشابه را ذخیره و بازیابی می‌کند:

- **SemanticCache**: کش معنایی پایه
- **AdaptiveCache**: کش تطبیقی با حذف هوشمند
- **CacheMetrics**: سیستم متریک‌ها و نظارت
- **CacheStrategies**: استراتژی‌های مختلف کش

## 🏗️ Architecture

```
ragbot/caching/
├── semantic_cache.py      # کش معنایی اصلی
├── adaptive_cache.py      # کش تطبیقی
├── cache_metrics.py       # متریک‌ها و نظارت
├── cache_strategies.py    # استراتژی‌های کش
├── cache_manager.py       # مدیر کش چندلایه
└── README.md             # این فایل
```

## 🚀 Quick Start

### 1. استفاده از کش معنایی پایه

```python
from ragbot.caching.semantic_cache import SemanticCache

# ایجاد کش
cache = SemanticCache(
    similarity_threshold=0.8,
    max_size=1000,
    ttl_seconds=3600
)

# ذخیره پاسخ
await cache.cache_answer(
    query="What is machine learning?",
    answer="ML is a subset of AI...",
    context=["Context chunks"],
    metadata={"language": "en"},
    confidence_score=0.9
)

# جستجوی پاسخ مشابه
result = await cache.get_similar_answer("What is ML?")
if result:
    print(result.answer)
```

### 2. استفاده از کش تطبیقی

```python
from ragbot.caching.adaptive_cache import AdaptiveCache

# ایجاد کش تطبیقی
cache = AdaptiveCache(
    similarity_threshold=0.8,
    max_size=1000,
    eviction_strategy="adaptive"
)

# استفاده مشابه کش معنایی
await cache.cache_answer(...)
result = await cache.get_similar_answer(...)

# ویژگی‌های اضافی
patterns = await cache.get_access_patterns()
prediction = await cache.predict_cache_performance()
```

### 3. استفاده از Cache Manager

```python
from ragbot.caching import cache_manager

# مقداردهی اولیه
await cache_manager.initialize()

# استفاده از کش معنایی
semantic_result = await cache_manager.get_semantic_answer("سوال شما")

if not semantic_result:
    # تولید پاسخ جدید
    answer = generate_answer(query)

    # ذخیره در کش
    await cache_manager.cache_semantic_answer(
        query="سوال شما",
        answer=answer,
        context=context_chunks,
        metadata={"language": "fa"},
        confidence_score=0.8
    )
```

### 4. استفاده با ایزولاسیون چندمستأجری (Multi-Tenant)

```python
# ذخیره پاسخ مختص یک مستأجر خاص
await cache.cache_answer(
    query="سوال سازمانی",
    answer="پاسخ محرمانه",
    context=context_chunks,
    tenant_id="acme_corp"
)

# بازیابی فقط درون همان مستأجر
result = await cache.get_similar_answer("سوال مشابه", tenant_id="acme_corp")

# پاک‌سازی فقط کش همان مستأجر
await cache.clear_cache(tenant_id="acme_corp")
```

## ⚙️ Configuration

تنظیمات در `ragbot/configs/settings.py`:

```python
class SemanticCacheSettings(BaseSettings):
    enable_semantic_cache: bool = True
    similarity_threshold: float = 0.8
    max_size: int = 1000
    ttl_seconds: int = 3600
    enable_query_cache: bool = True
    eviction_strategy: str = "adaptive"
    enable_cache_metrics: bool = True
    cleanup_interval: int = 300
```

متغیرهای محیطی (پیشوند `CACHE_`):

```bash
CACHE_ENABLE_SEMANTIC_CACHE=true
CACHE_SIMILARITY_THRESHOLD=0.8
CACHE_MAX_SIZE=1000
CACHE_TTL_SECONDS=3600
CACHE_ENABLE_QUERY_CACHE=true
CACHE_EVICTION_STRATEGY=adaptive
```

## 📊 Monitoring & Metrics

### 1. آمار کش

```python
from ragbot.caching.cache_metrics import CacheMetricsCollector

metrics = CacheMetricsCollector()

# ثبت متریک‌ها
metrics.record_cache_hit()
metrics.record_cache_miss()
metrics.update_cache_size(100)

# دریافت خلاصه
summary = metrics.get_metrics_summary()
```

### 2. تحلیل عملکرد

```python
from ragbot.caching.cache_metrics import CachePerformanceAnalyzer

analyzer = CachePerformanceAnalyzer()

analysis = await analyzer.analyze_performance(cache_stats)
print(analysis["recommendations"])
```

### 3. بررسی سلامت

```python
from ragbot.caching.cache_metrics import CacheHealthChecker

health_checker = CacheHealthChecker(metrics_collector)
health = await health_checker.check_health()
```

## 🎯 Cache Strategies

### 1. Semantic Strategy

بر اساس شباهت معنایی:

```python
from ragbot.caching.cache_strategies import SemanticCacheStrategy

strategy = SemanticCacheStrategy(similarity_threshold=0.8)
```

### 2. Exact Strategy

تطبیق دقیق:

```python
from ragbot.caching.cache_strategies import ExactCacheStrategy

strategy = ExactCacheStrategy()
```

### 3. Adaptive Strategy

ترکیب استراتژی‌ها:

```python
from ragbot.caching.cache_strategies import CacheStrategyFactory

strategy = CacheStrategyFactory.create_hybrid_strategy()
```

## 🔧 Advanced Features

### 1. Cache Export/Import

```python
# صادرات کش
exported_data = await cache.export_cache()

# واردات کش
await cache.import_cache(exported_data)
```

`import_cache` یک Snapshot نامعتبر را نمی‌پذیرد:

- هر ورودی باید Mapping معتبر با Query متنی، Embedding متناهی، Context و
  Metadata درست باشد؛ در غیر این صورت `ValueError` می‌دهد.
- Key هر ورودی از محتوای خود آن ساخته می‌شود؛ کلید ارسالی Caller هویت نیست.
- مجموع Snapshot و ورودی‌های موجود نباید از `max_size` بیشتر شود؛ ورودی یا
  آمار نامعتبر پیش از هر تغییر رد می‌شود. داده‌های ورودی به‌صورت مستقل کپی می‌شوند.

Snapshot import is a trusted research/operator helper, not an authenticated
serving endpoint or a proof of current corpus ownership. Imported entries keep
their version tags; do not import external answers into a live service cache.

`cache_answer` returns a boolean publication result. Local invalidation during
awaited embedding/eviction prevents publication, and adaptive bookkeeping only
records successful writes.

### 2. Pattern-based Invalidation

```python
# حذف ورودی‌های مطابق با الگو
invalidated_count = await cache_manager.invalidate_pattern("user:123:*")
```

### 3. Adaptive Sizing

```python
# بهینه‌سازی خودکار اندازه
await adaptive_cache.optimize_cache_size()
```

## 📈 Expected Effect

این پروژه عدد عملکردی اندازه‌گیری‌شده‌ای برای کش منتشر نمی‌کند. اثر واقعی کش
به معیارهای Stage 07 (Capacity and Soak) واگذار شده است.

بدون کش، هر پرسش تکراری یک مسیر کامل Embedding، Retrieval و Generation را طی
می‌کند. با Hit معتبر، این مسیر حذف می‌شود؛ اندازه این صرفه‌جویی فقط با
Benchmark همان نسخه و همان سخت‌افزار قابل ادعاست.

## 🔒 Bounds, Identity and Privacy

- هویت هر ورودی شامل Tenant، زبان، Top-k، پیکربندی Retrieval و Generation،
  نسخه Index و نسخه Model است. عدم تطبیق نسخه به معنی Miss است.
- مسیر Live API فقط درخواست تک‌مرحله‌ای بدون History را با تطبیق دقیق Query
  بازاستفاده می‌کند. کش معنایی تقریبی فقط برای Helperهای تحقیقاتی است.
- ظرفیت حافظه، اندازه Cache، بخش Embedding و Telemetry محدود هستند.
- `cache_analytics` متن خام پرسش را ذخیره یا Log نمی‌کند؛ فقط Digest و طول
  پرسش را نگه می‌دارد.
- در Serialization از JSON نسخه‌دار استفاده می‌شود؛ Pickle خوانده نمی‌شود.

## 🧪 Testing

اجرای تست‌ها:

```bash
# تست‌های واحد
pytest tests/unit/test_semantic_cache.py -v

# تست‌های integration
pytest tests/integration/ -k cache

# اجرای مثال‌ها
python examples/semantic_cache_example.py
```

## 🔍 Troubleshooting

### مشکلات رایج:

1. **کش خیلی کم hit می‌کند**

   - آستانه شباهت را کاهش دهید
   - اندازه کش را افزایش دهید

2. **مصرف حافظه زیاد**

   - TTL را کاهش دهید
   - حداکثر اندازه کش را کم کنید

3. **عملکرد کند**
   - embedding cache را فعال کنید
   - استراتژی حذف را بهینه کنید

### لاگ‌های مفید:

```python
import logging
logging.getLogger("ragbot.caching").setLevel(logging.DEBUG)
```

## 📚 API Reference

### SemanticCache

```python
class SemanticCache:
    async def cache_answer(query, answer, context, metadata, confidence_score)
    async def get_similar_answer(query) -> Optional[CacheEntry]
    async def get_cache_stats() -> Dict[str, Any]
    async def clear_cache()
    async def export_cache() -> Dict[str, Any]
    async def import_cache(cache_data)
```

### AdaptiveCache

```python
class AdaptiveCache(SemanticCache):
    async def optimize_cache_size()
    async def get_adaptive_stats() -> Dict[str, Any]
    async def get_access_patterns() -> Dict[str, Any]
    async def predict_cache_performance() -> Dict[str, Any]
```

### CacheManager

```python
class CacheManager:
    async def get_semantic_answer(query) -> Optional[Dict[str, Any]]
    async def cache_semantic_answer(query, answer, context, metadata, confidence_score)
    async def get_semantic_cache_stats() -> Dict[str, Any]
    async def clear_semantic_cache()
```

## 🤝 Contributing

برای مشارکت در توسعه:

1. Fork کنید
2. Feature branch ایجاد کنید
3. تست‌ها را اجرا کنید
4. Pull request بفرستید

## 📄 License

این پروژه تحت لایسنس MIT منتشر شده است.

---

**آخرین بروزرسانی:** 2024-01-21
**نسخه:** 1.0.0
**وضعیت:** Production Ready
