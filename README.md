# FALCON SCALPER

منصة لمراقبة أسهم أمريكية بين 1$ و5$ وتوليد إشارات سكالبينج وتجربتها **ورقيًا فقط**. لا يوجد في الكود أي مسار لتداول حقيقي.

> لا توجد أي نتيجة تثبت أن الاستراتيجية رابحة. الدرجة 0–100 ليست احتمال ربح. هذا ليس نصيحة مالية.

التقييم الكامل: [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) · الحالة الحالية: [`PROJECT_STATUS.md`](PROJECT_STATUS.md)

## التشغيل على MacBook

تحتاج Python 3.11+ وNode 22+ (`brew install python@3.13 node`).

```bash
scripts/setup.sh
.venv/bin/falcon serve        # ثم افتح http://127.0.0.1:8787
```

يبدأ بوضع `demo`: بيانات **مصطنعة** للتعرف على الشاشات فقط.

## الانتقال إلى بيانات حقيقية (تداول ورقي)

1. من [app.alpaca.markets](https://app.alpaca.markets) اختر **Paper Trading** ثم أنشئ مفاتيح API.
2. ضعها في ملف `.env` على جهازك (لا ترسلها في محادثة، والملف مستبعد من git):

```bash
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
FALCON_SOURCE=alpaca
FALCON_BROKER=sim             # أو alpaca_paper أو manual
```

3. تحقق ثم شغّل: `.venv/bin/falcon doctor` ثم `.venv/bin/falcon serve`.

| `FALCON_BROKER` | ما يحدث |
|---|---|
| `sim` | محاكٍ داخلي متشائم |
| `alpaca_paper` | أوامر حقيقية الشكل على حساب Alpaca التجريبي |
| `manual` | تذكرة تنفذها بنفسك في تطبيق سهم ثم تسجل السعر |

## الاختبار التاريخي

```bash
.venv/bin/falcon costs                                            # كم يجب أن يتحرك السهم لتتعادل
.venv/bin/falcon download --start 2025-12-01 --end 2026-11-30     # يحتاج مفاتيح Alpaca، ويستغرق وقتًا
.venv/bin/falcon walkforward                                      # النتيجة خارج العينة
```

دون حساب: `falcon download --provider yahoo --start ... --end ...` ثم `falcon backtest --dataset yahoo`. يكفي لنحو 3 أسابيع فقط، فهو فحص تشغيل وليس دليلًا.

## الفتح من الهاتف

لا تفتح المنفذ على الإنترنت. استخدم شبكة [Tailscale](https://tailscale.com) الخاصة على الماك والهاتف، ثم:

```bash
FALCON_ACCESS_TOKEN=...       # من: openssl rand -hex 24
FALCON_ALLOWED_HOSTS=اسم-الماك.tailnet.ts.net
tailscale serve --bg 8787     # داخل شبكتك فقط؛ لا تستخدم funnel
```

يبقى Falcon على `127.0.0.1`. لم أجرب هذه الخطوة على جهازك.

## Telegram (اختياري)

أنشئ بوتًا من `@BotFather`، ثم ضع `TELEGRAM_BOT_TOKEN` و`TELEGRAM_CHAT_ID` في `.env`.

## الخادم السحابي لاحقًا

`docker compose up -d` بالملفات نفسها على أي خادم صغير مع Tailscale، ودون نشر المنفذ للعموم. صورة Docker لم تُبنَ بعد في اختباراتي.

## التطوير

```bash
.venv/bin/ruff check backend && .venv/bin/pytest backend
npm --prefix frontend test && npm --prefix frontend run build
```
