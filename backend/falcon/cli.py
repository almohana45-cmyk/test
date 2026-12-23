"""falcon serve | doctor | costs | download | backtest | walkforward"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, date, datetime

from .config import CostConfig, Env, Profile


def _env() -> Env:
    return Env()


def _profile(env: Env) -> Profile:
    from .store import Store
    return Profile.model_validate(Store(env.falcon_data_dir / f"{env.falcon_source}.sqlite").get("profile", {}))


def serve(_a) -> int:
    import uvicorn

    from .api import create_app
    env = _env()
    print(f"FALCON SCALPER (paper only) http://{env.falcon_host}:{env.falcon_port}  source={env.falcon_source} "
          f"broker={env.falcon_broker}")
    uvicorn.run(create_app(env), host=env.falcon_host, port=env.falcon_port, log_level="warning")
    return 0


def doctor(_a) -> int:
    from .data.alpaca import AlpacaData, DataError
    env = _env()
    print(f"paper only: yes | source={env.falcon_source} broker={env.falcon_broker} feed={env.alpaca_feed}")
    key, secret = env.alpaca_api_key.get_secret_value(), env.alpaca_secret_key.get_secret_value()
    print("telegram:", "configured" if env.telegram_bot_token.get_secret_value() and env.telegram_chat_id else "off")
    if not key:
        print("alpaca keys: NOT SET (only demo mode works)")
        return 0 if env.falcon_source == "demo" else 1

    async def go() -> int:
        import httpx

        from .broker.alpaca_paper import AlpacaPaperBroker
        try:
            p = Profile()
            acct = await AlpacaPaperBroker(key, secret, p.costs, p.strategy).check_account()
            print("paper account:", acct["status"], "| positions unknown to Falcon:", acct["foreign_positions"] or "none")
            api = AlpacaData(key, secret, env.alpaca_feed)
            snap = await api.snapshots(["SPY"])
            print("market data:", env.alpaca_feed, "SPY", (snap.get("SPY", {}).get("latestTrade") or {}).get("p"))
        except (httpx.HTTPError, DataError, RuntimeError) as e:
            print("FAILED:", e)
            return 1
        return 0
    return asyncio.run(go())


def costs(_a) -> int:
    """How far price must move just to pay for a round trip."""
    print("Round trip, both sides, spread and 1c slippage per side included. Verify Sahm's rates in its app.\n")
    print(f"{'price':>6} {'shares':>7} {'sahm $':>8} {'sahm %':>7} {'alpaca $':>9} {'alpaca %':>9}")
    for price in (1.0, 1.5, 2.0, 3.0, 4.0, 5.0):
        q = int(1000 / price)
        row = [CostConfig(model=m).round_trip_per_share(price, q) for m in ("sahm", "alpaca")]
        s, x = (c / price * 100 for c in row)
        print(f"{price:6.2f} {q:7d} {row[0] * q:8.2f} {s:6.2f}% {row[1] * q:9.2f} {x:8.2f}%")
    return 0


def _save(env: Env, kind: str, dataset, body: dict, headline: dict) -> None:
    d = env.falcon_data_dir / "backtests"
    d.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    p = d / f"{now:%Y%m%d-%H%M%S-%f}-{kind}.json"      # microseconds: two runs in one second must both survive
    p.write_text(json.dumps({"kind": kind, "created": now.isoformat(), "dataset": f"{dataset.source}: {dataset.info}",
                             "headline": headline, **body}))
    print("saved", p)


def _dataset(env: Env, a):
    from .data.barstore import BarStore, Dataset, load_floats
    ds = Dataset(BarStore(env.falcon_data_dir / "bars.sqlite"), a.dataset, load_floats(env.falcon_data_dir / "floats.csv"))
    days = [d for d in ds.days() if (not a.start or d >= a.start) and (not a.end or d <= a.end)]
    if not days:
        sys.exit(f"no days for dataset {a.dataset}: run `falcon download` first")
    return ds, days


def download(a) -> int:
    from .data.alpaca import AlpacaData
    from .data.barstore import BarStore
    from .data.barstore import download as run
    from .data.yahoo import YahooData
    env = _env()
    cfg = _profile(env).strategy

    async def go():
        api = (YahooData(cfg.min_price, cfg.max_price) if a.provider == "yahoo" else
               AlpacaData(env.alpaca_api_key.get_secret_value(), env.alpaca_secret_key.get_secret_value(), a.feed))
        try:
            await run(api, BarStore(env.falcon_data_dir / "bars.sqlite"), a.start, a.end, cfg, a.feed,
                      source="yahoo" if a.provider == "yahoo" else None, min_gap_pct=a.min_gap, top_per_day=a.top)
            if getattr(api, "failed", None):
                print(f"incomplete or missing at Yahoo: {len(api.failed)} symbols: {' '.join(sorted(api.failed)[:20])}")
        finally:
            await api.aclose()
    asyncio.run(go())
    return 0


def _show(s: dict) -> None:
    for k, v in s.items():
        if k != "equity_curve":
            print(f"  {k:22} {v}")


def backtest(a) -> int:
    from .backtest import runner
    env = _env()
    ds, days = _dataset(env, a)
    p = _profile(env)
    p.costs.model = a.costs
    rep = runner.report(asyncio.run(runner.run(ds, p, days)), p, ds.regime)
    print(f"{ds.source}: {ds.info}\nIN-SAMPLE result (parameters were not chosen on separate data):")
    _show(rep["summary"])
    _save(env, "backtest", ds, {**rep, "profile": p.model_dump()},
          {k: rep["summary"][k] for k in ("trades", "expectancy_r", "win_rate", "verdict")} | {"costs": a.costs})
    return 0


def walkforward(a) -> int:
    from .backtest import calibration, runner
    from .models import Trade
    env = _env()
    ds, days = _dataset(env, a)
    p = _profile(env)
    p.costs.model = a.costs
    out = asyncio.run(runner.walk_forward(ds, p, days, a.train, a.test))
    out["calibration"] = calibration.calibrate([Trade.from_dict(t) for t in out["oos"]["trades"]])
    print(f"{ds.source}: {ds.info}\nOUT-OF-SAMPLE, {len(out['folds'])} folds:")
    _show(out["oos"]["summary"])
    if out.get("holdout", {}).get("summary"):
        print("HOLDOUT", out["holdout"]["range"])
        _show(out["holdout"]["summary"])
    print("score calibrated as a probability:", out["calibration"]["calibrated"])
    s = out["oos"]["summary"]
    _save(env, "walkforward", ds, {**out, "profile": p.model_dump()},
          {k: s[k] for k in ("trades", "expectancy_r", "win_rate", "verdict")} | {"costs": a.costs})
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="falcon", description=__doc__)
    sub = ap.add_subparsers(required=True)
    for f in (serve, doctor, costs):
        sub.add_parser(f.__name__, help=f.__doc__).set_defaults(fn=f)
    d = sub.add_parser("download")
    d.add_argument("--start", type=date.fromisoformat, required=True)
    d.add_argument("--end", type=date.fromisoformat, required=True)
    d.add_argument("--provider", choices=["alpaca", "yahoo"], default="alpaca",
                   help="yahoo: no account needed, about 3 weeks of usable 1-minute data, research only")
    d.add_argument("--feed", choices=["sip", "iex"], default="sip")
    d.add_argument("--min-gap", type=float, default=4.0)
    d.add_argument("--top", type=int, default=30, help="candidates per day")
    d.set_defaults(fn=download)
    for f in (backtest, walkforward):
        s = sub.add_parser(f.__name__)
        s.add_argument("--dataset", default="alpaca-sip", help="alpaca-sip | alpaca-iex | yahoo")
        s.add_argument("--start", type=date.fromisoformat)
        s.add_argument("--end", type=date.fromisoformat)
        s.add_argument("--costs", choices=["sahm", "alpaca"], default="sahm")
        if f is walkforward:
            s.add_argument("--train", type=int, default=60)
            s.add_argument("--test", type=int, default=20)
        s.set_defaults(fn=f)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
