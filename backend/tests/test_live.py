import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import websockets
from fastapi.testclient import TestClient
from helpers import CTX, DAY, at, bar, orb_day
from test_core import make_signal

from falcon.api import create_app
from falcon.broker.alpaca_paper import AlpacaPaperBroker
from falcon.broker.manual import ManualBroker
from falcon.config import CostConfig, Env, LiveTradingRefused, Profile, StrategyConfig
from falcon.data.alpaca import AlpacaData, AlpacaStream, DataError, parse_ts
from falcon.data.news import tag
from falcon.engine import Engine
from falcon.models import News
from falcon.notify import Telegram
from falcon.sources import snapshot_row
from falcon.store import Store


class FakeAlpaca:
    """A small model of Alpaca's paper order endpoints: brackets, fills, cancels, replaces."""

    def __init__(self):
        self.orders, self.calls = {}, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.url.host == "paper-api.alpaca.markets"
        self.calls.append((req.method, req.url.path))
        body = json.loads(req.content) if req.content else {}
        path = req.url.path
        if req.method == "POST" and path == "/v2/orders":
            o = {"id": uuid.uuid4().hex, "status": "new", "filled_qty": "0", "filled_avg_price": None, "filled_at": None,
                 "legs": None, **body}
            if body.get("order_class") == "bracket":
                o["legs"] = [self.leg("limit", body["take_profit"]["limit_price"]),
                             self.leg("stop", body["stop_loss"]["stop_price"])]
            self.orders[body["client_order_id"]] = o
            return httpx.Response(200, json=o)
        if path == "/v2/orders:by_client_order_id":
            o = self.orders.get(req.url.params["client_order_id"])
            return httpx.Response(200, json=o) if o else httpx.Response(404, json={})
        oid = path.rsplit("/", 1)[-1]
        o = next(x for p in self.orders.values() for x in [p, *(p["legs"] or [])] if x["id"] == oid)
        if req.method == "DELETE":
            o["status"] = "canceled"
            for x in o.get("legs") or []:
                x["status"] = "canceled"
            return httpx.Response(204)
        if req.method == "PATCH":
            o.update(body)
            return httpx.Response(200, json=o)
        raise AssertionError(path)

    @staticmethod
    def leg(kind, price):
        return {"id": uuid.uuid4().hex, "type": kind, "status": "held", "filled_qty": "0", "filled_avg_price": None,
                "filled_at": None, "price": price}

    def fill(self, o, qty, price, minute, status="filled"):
        o.update(status=status, filled_qty=str(qty), filled_avg_price=str(price), filled_at=at(minute).isoformat())


def paper():
    f = FakeAlpaca()
    return f, AlpacaPaperBroker("PKTEST", "s", CostConfig(model="alpaca"), StrategyConfig(), httpx.MockTransport(f))


async def test_paper_bracket_lifecycle():
    f, b = paper()
    sig = make_signal(qty=51)
    await b.submit(sig, at(30))
    a, c = f.orders[sig.id + "-a"], f.orders[sig.id + "-b"]
    assert (a["qty"], c["qty"]) == ("26", "25")
    assert a["stop_loss"]["stop_price"] == "2.80" and c["take_profit"]["limit_price"] == "3.40"
    f.fill(a, 26, 3.0, 31)
    f.fill(c, 25, 2.98, 31)
    await b.sync(at(31))
    p = b.positions["TEST"]
    assert p.qty == 51 and not b.pending
    await b.sync(at(31))
    assert b.positions["TEST"].qty == 51, "sync must be idempotent"
    f.fill(a["legs"][0], 26, 3.2, 35)
    a["legs"][1]["status"] = "canceled"
    await b.sync(at(35))
    assert c["legs"][1]["stop_price"] == "2.99", "the second half moves to breakeven"
    f.fill(c["legs"][0], 25, 3.4, 40)
    c["legs"][1]["status"] = "canceled"
    t, = await b.sync(at(40))
    assert t.exit_reason == "target2" and t.pnl == pytest.approx(26 * 0.2 + 25 * 0.42, abs=0.05)
    assert not b.tickets


async def test_partial_entry_is_never_left_unprotected():
    f, b = paper()
    sig = make_signal(qty=10)
    await b.submit(sig, at(30))
    f.fill(f.orders[sig.id + "-a"], 3, 3.0, 31, status="partially_filled")
    await b.sync(at(31))
    await b.sync(sig.expires)                    # expiry cancels the rest and its bracket legs
    assert await b.sync(sig.expires + timedelta(seconds=3)) == []
    x = f.orders[sig.id + "-x1"]
    assert x["side"] == "sell" and x["qty"] == "3" and x["type"] == "market"
    f.fill(x, 3, 2.95, 33)
    t, = await b.sync(at(33))
    assert t.exit_reason == "unprotected" and t.qty == 3


async def test_unfilled_entry_is_cancelled_and_forgotten():
    f, b = paper()
    await b.submit(make_signal(), at(30))
    await b.sync(at(33))
    assert ("DELETE" in [m for m, _ in f.calls]) and await b.sync(at(34)) == []
    assert not b.pending and not b.positions and not b.tickets


async def test_ticket_state_survives_a_restart():
    f, b = paper()
    sig = make_signal(qty=10)
    await b.submit(sig, at(30))
    rows = json.loads(json.dumps(b.dump()))
    _, b2 = f, AlpacaPaperBroker("PKTEST", "s", CostConfig(), StrategyConfig(), httpx.MockTransport(f))
    b2.restore(rows)
    f.fill(f.orders[sig.id + "-a"], 5, 3.0, 31)
    f.fill(f.orders[sig.id + "-b"], 5, 3.0, 31)
    await b2.sync(at(31))
    assert b2.positions["TEST"].qty == 10


def test_live_keys_are_refused():
    with pytest.raises(LiveTradingRefused):
        AlpacaPaperBroker("AKLIVE", "s", CostConfig(), StrategyConfig())


async def test_manual_workflow():
    seen = []
    b = ManualBroker(CostConfig(model="sahm"), lambda k, d: seen.append(k))
    await b.submit(make_signal(qty=50), at(30))
    with pytest.raises(ValueError):
        b.record_fill("TEST", "buy", 51, 3.0, at(31))
    b.record_fill("TEST", "buy", 50, 3.0, at(31))
    with pytest.raises(ValueError):
        b.record_fill("TEST", "buy", 1, 2.9, at(31))
    await b.on_bar(bar(32, 2.8, 2.8, 2.7, 2.75))
    await b.on_bar(bar(33, 2.8, 2.8, 2.7, 2.75))
    t = b.record_fill("TEST", "sell", 50, 2.75, at(34))
    assert seen == ["ticket", "exit_now"] and t.pnl < -12.5


# ---- market data ----
async def test_rest_paging_retry_and_error():
    n = {"c": 0}

    def h(req):
        n["c"] += 1
        if n["c"] == 1:
            return httpx.Response(503)
        tok = req.url.params.get("page_token")
        row = {"t": "2026-10-19T13:30:00Z", "o": 1, "h": 1, "l": 1, "c": 1, "v": 5, "vw": 1}
        return httpx.Response(200, json={"bars": {"A": [row]}, "next_page_token": None if tok else "x"})
    api = AlpacaData("k", "s", "iex", per_minute=60_000, transport=httpx.MockTransport(h))
    assert len((await api.bars(["A"], "1Min", DAY, DAY))["A"]) == 2
    bad = AlpacaData("k", "s", "sip", transport=httpx.MockTransport(lambda r: httpx.Response(403, text="subscription")))
    with pytest.raises(DataError, match="403"):
        await bad.snapshots(["A"])


async def test_stream_auth_subscribe_reconnect():
    got, subs, conns = [], [], []

    async def server(ws):
        conns.append(1)
        await ws.send(json.dumps([{"T": "success", "msg": "connected"}]))
        assert json.loads(await ws.recv())["action"] == "auth"
        await ws.send(json.dumps([{"T": "success", "msg": "authenticated"}]))
        subs.append(json.loads(await ws.recv()))
        await ws.send(json.dumps([
            {"T": "b", "S": "A", "o": 2, "h": 2, "l": 2, "c": 2, "v": 9, "t": "2026-10-19T13:30:00Z"},
            {"T": "s", "S": "A", "sc": "P", "rm": "LULD pause", "t": "2026-10-19T13:31:00Z"},
            {"T": "q", "S": "A", "bp": 1.99, "ap": 2.0, "bs": 1, "as": 1, "t": "2026-10-19T13:31:00.123456789Z"}]))
        if len(conns) > 1:
            await ws.wait_closed()

    async def on_bar(b):
        got.append(("bar", b.close))
    async with websockets.serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        st = AlpacaStream("k", "s", "iex", on_bar, lambda q: got.append(("quote", q.ask)),
                          lambda s, h, r: got.append(("halt", h)), url=f"ws://127.0.0.1:{port}")
        await st.set_symbols({"A"})
        task = asyncio.create_task(st.run())
        for _ in range(60):
            await asyncio.sleep(0.05)
            if len(subs) == 2 and len(got) >= 6:
                break
        assert st.connected
        task.cancel()
    assert subs[0]["bars"] == ["A"] and len(subs) == 2, "must re-subscribe after a drop"
    assert got[:3] == [("bar", 2.0), ("halt", True), ("quote", 2.0)]


def test_parsers():
    assert parse_ts("2026-10-19T13:30:00.123456789Z") == datetime(2026, 10, 19, 13, 30, 0, 123456, tzinfo=UTC)
    assert "offering" in tag("Acme Announces Pricing of $5M Registered Direct Offering")
    assert tag("Acme wins FDA clearance") == ["fda"]
    s = {"latestTrade": {"p": 3.3}, "dailyBar": {"t": "2026-10-16T04:00:00Z", "c": 3.0, "v": 100}, "prevDailyBar": {"c": 1.0}}
    assert snapshot_row("A", s, DAY)["change_pct"] == pytest.approx(10), "premarket compares with the LAST session's close"
    s["dailyBar"]["t"] = "2026-10-19T04:00:00Z"
    assert snapshot_row("A", s, DAY)["change_pct"] == pytest.approx(230)


async def test_telegram_never_leaks_the_token(caplog):
    def boom(req):
        raise httpx.ConnectError(f"failed {req.url}")
    t = Telegram("SECRET123", "1", httpx.MockTransport(boom))
    t.send("x")
    task = asyncio.create_task(t.run())
    await asyncio.sleep(0.05)
    task.cancel()
    assert t.error == "ConnectError" and "SECRET123" not in caplog.text


# ---- engine and API ----
class StubSource:
    name, connected, error = "alpaca", True, ""

    def __init__(self):
        self.t = at(0)

    def now(self):
        return self.t

    async def run(self):
        await asyncio.sleep(3600)


def engine(tmp_path, store=None, **kw):
    env = Env(_env_file=None, falcon_data_dir=tmp_path, **kw)
    e = Engine(env, store or Store(":memory:"))
    e.source = StubSource()
    p = Profile()
    p.strategy = StrategyConfig(min_score=50, min_net_rr=0)
    p.costs = CostConfig(model="alpaca")
    return e, p


async def feed(e, bars, with_quote=True):
    from falcon.models import Quote
    for b in bars:
        e.source.t = b.ts + timedelta(minutes=1, seconds=2)
        if with_quote:
            e.on_quote(Quote(b.symbol, e.source.t, round(b.close - 0.01, 2), round(b.close, 2)))
        await e.process([b])


async def test_engine_trades_persists_and_restores(tmp_path):
    e, p = engine(tmp_path)
    await e.set_profile(p)
    e.add_symbol("TEST", CTX, DAY)
    bars = orb_day()
    await feed(e, bars[:64])
    assert e.store.signals()[0]["status"] == "submitted"
    assert "TEST" in e.trader.broker.positions
    e.env.falcon_source = "alpaca"                          # restore path of a real session
    e._save()
    e2 = Engine.__new__(Engine)
    e2.__dict__.update(e.__dict__)
    e2.trader = type(e.trader)(e.profile, type(e.trader.broker)(p.costs, p.strategy), True, "alpaca")
    e2._restore()
    assert e2.trader.broker.positions["TEST"].qty == e.trader.broker.positions["TEST"].qty
    assert e2.trader.risk.state.trades == 1


async def test_no_quote_no_trade_when_live(tmp_path):
    e, p = engine(tmp_path)
    await e.set_profile(p)
    e.add_symbol("TEST", CTX, DAY)
    await feed(e, orb_day(), with_quote=False)
    assert e.store.signals() == [] and e.trader.filter_counts["spread"] > 0


async def test_kill_switch_flattens_and_survives_restart(tmp_path):
    e, p = engine(tmp_path)
    await e.set_profile(p)
    e.add_symbol("TEST", CTX, DAY)
    bars = orb_day()
    await feed(e, bars[:64])
    await e.kill("test")
    assert e.trader.broker.positions["TEST"].closing == "kill_switch"
    await feed(e, bars[64:65])
    assert not e.trader.broker.positions and e.store.trades()[-1].exit_reason == "kill_switch"
    e3, _ = engine(tmp_path, e.store)
    assert e3.trader.risk.state.killed


async def test_approval_mode_rechecks_at_the_moment_of_yes(tmp_path):
    e, p = engine(tmp_path, falcon_auto_paper=False)
    await e.set_profile(p)
    e.add_symbol("TEST", CTX, DAY)
    await feed(e, orb_day()[:62])
    sid, = e.trader.awaiting
    assert not e.trader.broker.pending
    e.source.t += timedelta(seconds=30)                     # the quote is now too old
    sig = await e.decide(sid, True)
    assert sig.status == "blocked" and "stale_quote" in sig.block_reasons


def client(tmp_path, **kw):
    e, _ = engine(tmp_path, **kw)
    return e, TestClient(create_app(e.env, e, tmp_path / "none"), base_url="http://127.0.0.1:8787")


def test_api_security(tmp_path):
    tok = "t" * 32
    _, c = client(tmp_path, falcon_access_token=tok)
    with c:
        assert c.get("/api/snapshot").status_code == 401
        assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 403
        assert c.post("/api/login", json={"token": tok}, headers={"origin": "https://evil.example"}).status_code == 403
        assert c.post("/api/login", json={"token": "no"}).status_code == 401
        r = c.post("/api/login", json={"token": tok})
        assert r.status_code == 200 and tok not in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
        assert c.get("/api/snapshot").status_code == 200
        with c.websocket_connect("ws://127.0.0.1:8787/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
        with pytest.raises(Exception), c.websocket_connect(  # noqa: B017
                "ws://127.0.0.1:8787/ws", headers={"origin": "http://evil.example"}):
            pass


def test_api_settings_and_kill(tmp_path):
    e, c = client(tmp_path)
    with c:
        s = c.get("/api/settings").json()
        s["risk"]["risk_per_trade_pct"] = 50
        assert c.put("/api/settings", json=s).status_code == 422
        s["risk"]["risk_per_trade_pct"] = 1
        assert c.put("/api/settings", json=s).status_code == 200
        assert e.trader.risk.cfg.risk_per_trade_pct == 1
        assert c.post("/api/kill", json={}).json()["killed"]
        assert c.post("/api/release", json={"confirm": "yes"}).status_code == 400
        assert not c.post("/api/release", json={"confirm": "RELEASE"}).json()["killed"]
        assert c.get("/api/backtests/..%2f..%2fetc").status_code == 404


async def test_demo_session_runs_and_is_labelled(tmp_path):
    from falcon.sources import DemoSource
    e = Engine(Env(_env_file=None, falcon_data_dir=tmp_path), Store(":memory:"))
    e.source = DemoSource(e, speed=0, seed=3)
    await e.source.play(DAY)
    st = e.status()
    assert st["synthetic"] and st["feed"] == "synthetic"
    assert all(r["symbol"].startswith("DEMO") for r in e.watchlist())
    assert e.store.signals() and not e.trader.broker.positions
    assert e.chart("DEMO1")["bars"][-1]["vwap"]


def test_news_visibility():
    from falcon.state import SymbolState
    s = SymbolState("A")
    s.news = [News("1", at(10), "x", ["A"])]
    assert not s.recent_news(at(9)) and s.recent_news(at(11))
