> [!WARNING]
> **وضعیت: آلفا — در حال توسعه‌ی فعال، آماده‌ی استفاده در پروداکشن نیست.**
> **روی `main` منتشر شده:** موتور `nexusagent` (tool calling، memory، streaming، tracing، retry خودکار provider) · ابزارهای داخلی · گیت‌وی FastAPI (CRUD ایجنت، چت SSE، احراز هویت API-key، محدودیت نرخ، آمار اجراها، متریک Prometheus، لاگ JSON) · اجراها و trace هر مرحله · مهاجرت نسخه‌دار اسکیما · ایمیج Docker و docker compose برای گیت‌وی (SQLite یا PostgreSQL).
> **در نقشه‌ی راه — هنوز روی `main` پیاده‌سازی نشده:** پایپ‌لاین RAG (pgvector) · صف کار Redis + arq · موتور eval · داشبورد Next.js.
> نمودار معماری در ادامه، *هدف* نهایی را نشان می‌دهد؛ هر موردِ تیک‌نخورده در بخش وضعیت و نقشه‌ی راه هنوز پیاده‌سازی نشده است. این پروژه را به‌عنوان یک محصول کامل مستقر نکنید.

<div align="center">

# NexusHub

**پلتفرم متن‌باز و self-hosted برای ساخت، اجرا و مدیریت AI Agent ها — با trace کامل و موتور eval در نقشه‌ی راه.**

با موتور [nexusagent](packages/nexusagent) · گیت‌وی FastAPI منتشرشده است — داشبورد Next.js، RAG با pgvector و صف Redis در نقشه‌ی راه‌اند

[![engine-ci](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/engine-ci.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/engine-ci.yml)
[![api-ci](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/api-ci.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/api-ci.yml)
[![codeql](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/codeql.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/NexusHub?sort=semver)](https://github.com/Abolfazlrwm/NexusHub/releases)
[![Container](https://img.shields.io/badge/ghcr.io-nexushub--api-2496ED?logo=docker&logoColor=white)](https://github.com/Abolfazlrwm/NexusHub/pkgs/container/nexushub-api)
[![Coverage ≥ 90%](https://img.shields.io/badge/coverage-%E2%89%A5%2090%25%20enforced-brightgreen.svg)](CONTRIBUTING.md#pull-requests)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](packages/nexusagent/pyproject.toml)
[![Code style: ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

[English](README.md) · فارسی

</div>

---

**کدام بسته را نصب کنم؟** در این پروژه بستهٔ محلی
[`nexusagent`](packages/nexusagent/pyproject.toml) همراه کد است. [درگاه FastAPI](apps/api/pyproject.toml)
بازهٔ نسخه‌های سازگار را مشخص می‌کند. نصب محلی را در محیط مجزا انجام بده.
[کتابخانهٔ مستقل](https://github.com/Abolfazlrwm/nexusagent) با نام `nexusagent-runtime`
توزیع می‌شود و فقط نام import مشترک است. این دو بسته را در یک محیط نصب نکن.

**کدام اجراها در آمار حساب شده‌اند؟** برای دیدن فهرست و آمار یک بازه،
`since` و `until` را در هر دو مسیر `/v1/runs` و `/v1/stats` یکسان بفرست.
مثلاً برای ساعت ۴:۳۰ تا ۶:۳۰ صبح به وقت ایران در روز اول ژانویهٔ ۲۰۲۶،
از [نمونهٔ دو ساعته](apps/api/README.md#compare-the-same-run-window) استفاده کن.
شروع بازه حساب می‌شود و پایان آن به بازهٔ بعدی تعلق دارد. زمان بدون منطقهٔ زمانی UTC است.

## NexusHub چیست؟

NexusHub یک پلتفرم متن‌باز و **self-hosted برای ساخت، اجرا و مدیریت AI Agent** ها است — چیزی شبیه Dify یا LangSmith، ولی سبک‌تر، ساده‌تر و کاملاً روی زیرساخت خودت.

کل ایده‌ی پروژه این است: **اگر نتوانی agent ات را بسنجی، نمی‌توانی آن را منتشر کنی.** امروز هر run به‌طور کامل trace می‌شود — هر فراخوانی مدل و ابزار، تعداد توکن و latency — و موتور ارزیابی (دیتاست YAML، امتیازدهی LLM-as-judge، مقایسه‌ی نسخه‌ها) مایل‌استون بعدی است.

| دردسر رایج | راه‌حل NexusHub |
| --- | --- |
| پلتفرم‌های ابریِ agent، داده‌هایت را بیرون از شرکت می‌فرستند | ذاتاً self-hosted — همه‌چیز روی سرور خودت اجرا می‌شود؛ گیت‌وی همین حالا با `docker compose up` بالا می‌آید |
| ابزارهای متن‌بازِ agent معمولاً eval ندارند | امروز runtime با trace کامل؛ موتور eval — دیتاست YAML، امتیازدهی LLM-as-judge، مقایسه‌ی نسخه‌ها — مایل‌استون بعدی است |
| یک ابزار برای RAG، یک ابزار برای eval، یک ابزار برای trace | یک پلتفرم واحد روی یک هسته: امروز trace و observability، و RAG و eval هم روی همان هسته می‌نشینند |

## معماری

```text
                    ┌─────────────────────────┐
                    │   Dashboard (Next.js)   │
                    │ builder · chat · traces │
                    └────────────┬────────────┘
                                 │ REST + SSE
                    ┌────────────▼────────────┐
                    │   API Gateway (FastAPI) │
                    │  API-key auth · OpenAPI │
                    └──┬─────────┬─────────┬──┘
                       │         │         │
        ┌──────────────▼──┐  ┌───▼─────────┴───┐
        │  Agent Runtime  │  │    Job Queue    │
        │  (nexusagent)   │  │  (Redis + arq)  │
        │  tool calling · │  └───┬─────────────┘
        │  memory · stream│      │
        └──────┬──────────┘      │
               │                 │
        ┌──────▼─────────────────▼───────┐
        │ RAG pipeline: upload → chunk → │
        │ embed → pgvector → retrieval   │
        └──────────────┬─────────────────┘
        ┌──────────────▼─────────────────┐
        │ Eval engine: YAML datasets →   │
        │ parallel runs → scoring →      │
        │ comparison reports             │
        └──────────────┬─────────────────┘
        ┌──────────────▼─────────────────┐
        │ PostgreSQL + pgvector          │
        │ agents · runs · documents ·    │
        │ evals · api keys               │
        └────────────────────────────────┘
```

طرح کامل کامپوننت‌ها و جریان داده‌ها را در [docs/architecture.md](docs/architecture.md) ببینید.

## ساختار ریپو

```text
NexusHub/
├── packages/
│   └── nexusagent/      # موتور اجرای agent (پکیج مستقل پایتونی)
├── apps/
│   ├── api/             # گیت‌وی FastAPI     (منتشرشده)
│   └── dashboard/       # داشبورد Next.js    (مایل‌استون بعدی)
├── docs/                # مستندات معماری و طراحی
├── deploy/              # entrypoint کانتینر
├── Dockerfile           # ایمیج گیت‌وی (کاربر غیر root، با healthcheck)
├── docker-compose.yml   # خودمیزبانی گیت‌وی با یک دستور (+ docker-compose.postgres.yml)
└── Makefile             # تسک‌های توسعه (lint / typecheck / test)
```

مسیرهایی که برچسب (مایل‌استون بعدی) دارند هنوز روی `main` وجود ندارند — هم‌گام با مایل‌استون خودشان اضافه می‌شوند.

موتور یک پکیج مستقل و قابل انتشار است که پلتفرم از آن استفاده می‌کند: موتور به‌تنهایی کار می‌کند و پلتفرم آن را به محصول تبدیل می‌کند.

## وضعیت و نقشه راه

NexusHub در حال توسعه‌ی فعال است. کارها روی feature branch انجام می‌شوند و مایل‌استون به مایل‌استون در `main` مرج می‌شوند.

- [x] **موتور nexusagent** — تایپ‌ها، tool calling، حافظه، استریم، trace
- [x] **ابزارهای داخلی** — ماشین‌حساب، تاریخ/ساعت، UUID
- [x] **گیت‌وی FastAPI** — مدیریت agent ها، چت با استریم SSE، احراز هویت با API key
- [x] **اجراها و trace ها** — تاریخچه‌ی کامل اجراها؛ اجراهای همگام و استریم‌شده هر دو trace کاملِ هر مرحله را ذخیره می‌کنند
- [x] **آمار اجراها** — `/v1/stats`: نتیجه‌ها، نرخ خطا، توکن‌ها، تأخیر p50/p95
- [x] **سخت‌سازی برای پروداکشن** — مهاجرت Alembic، محدودیت نرخ برای هر کلید، retry در provider، سقف زمانی هر اجرا، محدودیت حجم درخواست، شناسه‌ی درخواست، readiness probe، CLI مدیریتی
- [x] **مشاهده‌پذیری** — متریک‌های Prometheus، لاگ ساخت‌یافته‌ی JSON، قرارداد OpenAPI ثبت‌شده در مخزن
- [x] **خودمیزبانی گیت‌وی** — ایمیج Docker و docker compose (SQLite یا PostgreSQL)
- [ ] **پایپ‌لاین RAG** — دریافت سند، امبدینگ، بازیابی با pgvector
- [ ] **صف کار** — ورکرهای async با Redis + arq
- [ ] **موتور ارزیابی** — دیتاست YAML، اجرای موازی، امتیازدهی، مقایسه
- [ ] **داشبورد Next.js** — سازنده‌ی agent، پلی‌گراند، نمایشگر trace، گزارش eval
- [ ] **compose کامل** — ورکر، pgvector و داشبورد با رسیدن هر مایل‌استون به compose اضافه می‌شوند

## شروع سریع — راه‌اندازی گیت‌وی روی سرور خودت

```bash
git clone https://github.com/Abolfazlrwm/NexusHub.git
cd NexusHub
docker compose up -d --build                           # گیت‌وی روی http://localhost:8000
docker compose exec api nexushub-api create-key admin  # کلید API فقط یک بار چاپ می‌شود
```

`OPENAI_API_KEY` (و در صورت نیاز `OPENAI_BASE_URL` برای OpenRouter، vLLM یا
Ollama) را در فایل `.env` کنار `docker-compose.yml` قرار بده. راه‌اندازی با
PostgreSQL، همه‌ی تنظیمات و فهرست کامل endpoint ها در
[README گیت‌وی](apps/api/README.md) آمده است.

## شروع سریع — موتور

`nexusagent` با **هر endpoint سازگار با OpenAI** کار می‌کند: OpenAI، OpenRouter،
vLLM، LM Studio یا Ollama لوکال.

```bash
git clone https://github.com/Abolfazlrwm/NexusHub.git
cd NexusHub
pip install -e "packages/nexusagent[dev]"
```

```python
import asyncio

from nexusagent import Agent, AgentConfig, OpenAICompatProvider


async def main() -> None:
    provider = OpenAICompatProvider(
        model="gpt-4o-mini",                    # یا "qwen2.5" با Ollama
        api_key="sk-...",                       # برای مدل‌های لوکال: "ollama"
        base_url="https://api.openai.com/v1",   # یا "http://localhost:11434/v1"
    )
    agent = Agent(
        config=AgentConfig(system_prompt="You are a precise assistant."),
        provider=provider,
    )
    result = await agent.run("What is 37 * 142? Use the calculator.")
    print(result.output)              # پاسخ نهایی
    print(result.usage.total_tokens)  # محاسبه‌ی توکن
    print(result.trace.model_dump())  # هر فراخوانی مدل و ابزار


asyncio.run(main())
```

## مستندات

- [مرور معماری](docs/architecture.md) (انگلیسی)
- [مستندات موتور nexusagent](packages/nexusagent/README.md) (انگلیسی)
- [راهنمای مشارکت](CONTRIBUTING.md)
- [تغییرات](CHANGELOG.md)

## مشارکت

Issue و pull request خوش‌آمد هستند. برای محیط توسعه، نام‌گذاری برنچ و قواعد کامیت [CONTRIBUTING.md](CONTRIBUTING.md) را بخوانید.

## لایسنس

[MIT](LICENSE) © 2026 Abolfazlrwm
