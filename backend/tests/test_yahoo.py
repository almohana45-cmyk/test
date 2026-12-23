import asyncio
from datetime import UTC, date, datetime

import httpx
import pytest
from helpers import at

from falcon.config import StrategyConfig
from falcon.data.alpaca import DataError
from falcon.data.barstore import BarStore, Candidate, Dataset, download
from falcon.data.yahoo import YahooData, parse_chart, parse_symbols, unadjust
from falcon.models import Bar

D = date(2026, 10, 19)


def chart(ts, close, volume=None, splits=None):
    n = len(ts)
    return {"timestamp": ts, "events": {"splits": splits or {}},
            "indicators": {"quote": [{"open": close, "high": close, "low": close, "close": close,
                                      "volume": volume or [100] * n}]}}


def test_symbol_lists_keep_only_common_stock():
    text = ("Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
            "GOOD|Good Inc. - Common Stock|Q|N|N|100|N|N\nGOODW|Good Inc. - Warrants|Q|N|N|100|N|N\n"
            "FUNDX|Some ETF|Q|N|N|100|Y|N\nZTEST|Test|Q|Y|N|100|N|N\nFile Creation Time: 1019202621:30|||||||\n")
    assert parse_symbols(text) == ["GOOD"]


def test_chart_drops_empty_minutes_the_live_tick_and_the_close_row():
    t = [int(at(m).timestamp()) for m in (0, 1, 2)] + [int(at(3).timestamp()) + 17, int(at(390).timestamp())]
    bars, _ = parse_chart("X", chart(t, [2.0, None, 2.1, 2.2, 2.3]), daily=False)
    assert [b.ts for b in bars] == [at(0), at(2)]


def test_unadjust_restores_the_price_that_traded_before_a_reverse_split():
    split = int(datetime(2026, 11, 2, 14, 30, tzinfo=UTC).timestamp())
    before = Bar("X", at(0), 40, 40, 40, 40, 1000)
    after = Bar("X", datetime(2026, 11, 3, 14, 30, tzinfo=UTC), 41, 41, 41, 41, 1000)
    a, b = unadjust([before, after], [(split, 1 / 20)])
    assert a.close == 2.0 and a.volume == 20_000 and b.close == 41


def test_refusal_is_an_error_not_a_hole():
    async def go(code):
        api = YahooData(per_second=1e6, transport=httpx.MockTransport(lambda r: httpx.Response(code)))
        try:
            return await api.bars(["X"], "1Day", D, D), api.failed
        finally:
            await api.aclose()
    with pytest.raises(DataError):
        asyncio.run(go(403))
    assert asyncio.run(go(404)) == ({}, {"X"})


def test_resumed_download_fetches_history_for_a_day_that_was_only_warmup(tmp_path):
    """Day D's bars are already stored as warm-up of a later candidate; its own earlier sessions are not."""
    calls = []

    class Api:
        async def assets(self, include_inactive=False):
            return [{"symbol": "X", "status": "active"}]

        async def bars(self, symbols, tf, start, end, adjustment="raw", feed=None):
            if tf == "1Min":
                calls.append(start.date())
                return {"X": [Bar("X", at(0), 2, 2, 2, 2, 5)]}
            return {}
    store = BarStore(tmp_path / "b.sqlite")
    store.add_bars("yahoo", [Bar("X", at(0), 2, 2, 2, 2, 5)])
    import falcon.data.barstore as m
    real = m.select_candidates
    m.select_candidates = lambda *a, **k: m.Selection([Candidate("X", D, 1.8, 1.9, 1.7, 11.0)])
    try:
        for _ in range(2):
            asyncio.run(download(Api(), store, D, D, StrategyConfig(), progress=lambda _: None, source="yahoo"))
    finally:
        m.select_candidates = real
    assert calls == [date(2026, 10, 3)]
    assert Dataset(store, "yahoo").days() == [D]
