"""HTTP and WebSocket API. Loopback by default; see `Guard` for what stops other sites and other machines."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .config import ROOT, Env, Profile
from .engine import Engine

COOKIE = "falcon_session"


class Guard:
    """Host allow-list (DNS rebinding), same-origin writes (CSRF) and an optional access token."""

    def __init__(self, env: Env):
        extra = {h.strip().lower() for h in env.falcon_allowed_hosts.split(",") if h.strip()}
        self.hosts = {"127.0.0.1", "localhost", "[::1]"} | extra
        self.token = env.falcon_access_token.get_secret_value()
        self.session = hashlib.sha256(("falcon-session:" + self.token).encode()).hexdigest() if self.token else ""

    def host_ok(self, headers) -> bool:
        host = headers.get("host", "").lower()
        return (host if host.endswith("]") else host.rsplit(":", 1)[0] if ":" in host else host) in self.hosts

    def origin_ok(self, headers) -> bool:
        origin = headers.get("origin")
        return origin is None or origin.split("://", 1)[-1].lower() == headers.get("host", "").lower()

    def authed(self, conn) -> bool:
        if not self.token:
            return True
        bearer = conn.headers.get("authorization", "").removeprefix("Bearer ")
        cookie = conn.cookies.get(COOKIE, "")
        return hmac.compare_digest(bearer.encode(), self.token.encode()) or \
            hmac.compare_digest(cookie.encode(), self.session.encode())


class Login(BaseModel):
    token: str


class KillBody(BaseModel):
    reason: str = Field("manual", max_length=200)


class ReleaseBody(BaseModel):
    confirm: str


class FillBody(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z]{1,5}[0-9]?$")
    side: str = Field(pattern="^(buy|sell)$")
    qty: int = Field(gt=0)
    price: float = Field(gt=0, allow_inf_nan=False)


def create_app(env: Env | None = None, engine: Engine | None = None, dist: Path | None = None) -> FastAPI:
    env = env or Env()
    engine = engine or Engine(env)
    guard = Guard(env)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await engine.start()
        yield
        await engine.stop()

    app = FastAPI(title="Falcon Scalper", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.engine = engine

    @app.middleware("http")
    async def protect(req: Request, call_next):
        if not guard.host_ok(req.headers):
            return JSONResponse({"detail": "host not allowed"}, 403)
        if req.method not in ("GET", "HEAD") and not guard.origin_ok(req.headers):
            return JSONResponse({"detail": "cross-origin request refused"}, 403)
        path = req.url.path
        if path.startswith("/api/") and path not in ("/api/health", "/api/login") and not guard.authed(req):
            return JSONResponse({"detail": "login required"}, 401)
        res = await call_next(req)
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["X-Frame-Options"] = "DENY"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        return res

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__}

    @app.post("/api/login")
    async def login(body: Login, req: Request):
        if not guard.token or not hmac.compare_digest(body.token.encode(), guard.token.encode()):
            await asyncio.sleep(1)
            raise HTTPException(401, "wrong token")
        res = JSONResponse({"ok": True})
        res.set_cookie(COOKIE, guard.session, httponly=True, samesite="strict", max_age=30 * 86400,
                       secure=req.headers.get("x-forwarded-proto", req.url.scheme) == "https")
        return res

    @app.get("/api/snapshot")
    async def snapshot():
        return engine.snapshot()

    @app.get("/api/chart/{symbol}")
    async def chart(symbol: str):
        return engine.chart(symbol.upper())

    @app.get("/api/signals")
    async def signals(limit: int = 200):
        return engine.store.signals(max(1, min(limit, 1000)))

    @app.get("/api/performance")
    async def performance():
        return engine.performance()

    @app.get("/api/events")
    async def events():
        return engine.store.events()

    @app.get("/api/settings")
    async def get_settings():
        return engine.profile.model_dump()

    @app.put("/api/settings")
    async def put_settings(req: Request):
        try:
            p = Profile.model_validate(await req.json())
        except (ValidationError, ValueError) as e:
            detail = [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()] \
                if isinstance(e, ValidationError) else "invalid JSON"
            raise HTTPException(422, detail) from None
        await engine.set_profile(p)
        return p.model_dump()

    @app.post("/api/kill")
    async def kill(body: KillBody):
        await engine.kill(body.reason)
        return engine.risk_view()

    @app.post("/api/release")
    async def release(body: ReleaseBody):
        if body.confirm != "RELEASE":
            raise HTTPException(400, 'send {"confirm": "RELEASE"}')
        await engine.release()
        return engine.risk_view()

    @app.post("/api/signals/{sig_id}/{action}")
    async def decide(sig_id: str, action: str):
        if action not in ("approve", "reject"):
            raise HTTPException(404)
        try:
            return (await engine.decide(sig_id, action == "approve")).to_dict()
        except KeyError:
            raise HTTPException(409, "this signal is no longer waiting for a decision") from None

    @app.post("/api/positions/{symbol}/close")
    async def close(symbol: str):
        if symbol not in engine.trader.broker.positions:
            raise HTTPException(404, "no such position")
        await engine.close_position(symbol)
        return engine.portfolio()

    @app.post("/api/fills")
    async def fills(body: FillBody):
        try:
            await engine.record_fill(body.symbol, body.side, body.qty, body.price)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return engine.portfolio()

    @app.get("/api/backtests")
    async def backtests():
        out = []
        for p in sorted((env.falcon_data_dir / "backtests").glob("*.json"), reverse=True)[:50]:
            d = json.loads(p.read_text())
            out.append({"id": p.stem, **{k: d.get(k) for k in ("kind", "created", "dataset", "headline")}})
        return out

    @app.get("/api/backtests/{name}")
    async def backtest(name: str):
        known = {p.stem: p for p in (env.falcon_data_dir / "backtests").glob("*.json")}
        if name not in known:
            raise HTTPException(404)
        return json.loads(known[name].read_text())

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not (guard.host_ok(sock.headers) and guard.origin_ok(sock.headers) and guard.authed(sock)):
            await sock.close(4401)
            return
        await sock.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        engine.listeners.add(q)

        async def reader():                       # notices a closed phone browser; input is ignored
            while True:
                await sock.receive_text()

        task = asyncio.create_task(reader())
        try:
            await sock.send_json({"type": "snapshot", "data": engine.snapshot()})
            while not task.done():
                get = asyncio.create_task(q.get())
                await asyncio.wait({get, task}, return_when=asyncio.FIRST_COMPLETED)
                if get.done():
                    await sock.send_json(get.result())
                else:
                    get.cancel()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            engine.listeners.discard(q)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    dist = dist or ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
