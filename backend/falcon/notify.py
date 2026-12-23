"""Telegram notifications (optional). Outbound only: Falcon accepts no commands from chat."""
from __future__ import annotations

import asyncio
import contextlib
import logging

import httpx

log = logging.getLogger("falcon.notify")
# httpx logs full request URLs at INFO, and a Telegram URL contains the bot token
logging.getLogger("httpx").setLevel(logging.WARNING)


class Telegram:
    def __init__(self, token: str, chat_id: str, transport: httpx.AsyncBaseTransport | None = None):
        self.enabled = bool(token and chat_id)
        self._url, self.chat_id = f"https://api.telegram.org/bot{token}/sendMessage", chat_id
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._transport = transport
        self.error = ""

    def send(self, text: str) -> None:
        if self.enabled:
            with contextlib.suppress(asyncio.QueueFull):
                self.queue.put_nowait(text[:4000])

    async def run(self) -> None:
        async with httpx.AsyncClient(timeout=10, transport=self._transport) as http:
            while True:
                text = await self.queue.get()
                try:
                    r = await http.post(self._url, json={"chat_id": self.chat_id, "text": text})
                    self.error = "" if r.status_code == 200 else f"HTTP {r.status_code}"
                except httpx.HTTPError as e:
                    self.error = type(e).__name__          # never str(e): it can hold the URL and token
                if self.error:
                    log.warning("telegram: %s", self.error)
                await asyncio.sleep(1)


def signal_text(s: dict, source: str) -> str:
    head = "🧪 بيانات تجريبية مُولَّدة\n" if source == "demo" else ""
    blocked = f"\n⛔ محجوبة: {', '.join(s['block_reasons'])}" if s["block_reasons"] else ""
    return (f"{head}📈 {s['symbol']} · {s['setup']} · تقييم الإعداد {s['score']:.0f}/100 (ليس احتمال ربح)\n"
            f"السعر {s['price']:.2f} | حد الدخول {s['entry_limit']:.2f}\nالوقف {s['stop']:.2f} | "
            f"هدف1 {s['target1']:.2f} | هدف2 {s['target2']:.2f}\nالعائد/المخاطرة الصافي {s['net_rr']} | "
            f"الكمية {s['qty']} | المخاطرة ${s['risk_usd']}\nRVOL {s['rvol'] or '؟'} | {s['catalyst'] or 'لا يوجد خبر معروف'}"
            f"{blocked}\nتداول ورقي فقط")


def trade_text(t: dict, source: str) -> str:
    head = "🧪 بيانات تجريبية مُولَّدة\n" if source == "demo" else ""
    return (f"{head}{'✅' if t['pnl'] > 0 else '🔻'} إغلاق {t['symbol']}: {t['entry_price']} ← {t['exit_price']} × {t['qty']}\n"
            f"الصافي ${t['pnl']} ({t['r']}R) | السبب: {t['exit_reason']} | ورقي")
