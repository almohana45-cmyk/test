import { useState } from "react";
import { api } from "./api";
import type { Snapshot, Trade } from "./types";
import { clock, Empty, N, num, Stat, signed, usd, useT } from "./ui";

function Fill({ symbol, side, qty, price, act }: { symbol: string; side: "buy" | "sell"; qty: number; price: number; act: (p: Promise<unknown>) => void }) {
  const t = useT();
  const [q, setQ] = useState(String(qty)), [p, setP] = useState(price.toFixed(2));
  return (
    <form className="row fill" onSubmit={(e) => { e.preventDefault(); act(api("/fills", "POST", { symbol, side, qty: Number(q), price: Number(p) })); }}>
      <label>{t("qty")}<input dir="ltr" inputMode="numeric" value={q} onChange={(e) => setQ(e.target.value)} /></label>
      <label>{t("fill_price")}<input dir="ltr" inputMode="decimal" value={p} onChange={(e) => setP(e.target.value)} /></label>
      <button className="primary">{t("record_fill")} ({t(side)})</button>
    </form>
  );
}

export function TradeTable({ trades }: { trades: Trade[] }) {
  const t = useT();
  if (!trades.length) return <Empty>{t("empty_trades")}</Empty>;
  return <div className="scroll"><table>
    <thead><tr><th>{t("time")}</th><th>{t("symbol")}</th><th>{t("qty")}</th><th>{t("avg_entry")}</th><th>{t("exit")}</th><th>{t("pnl")}</th><th>R</th></tr></thead>
    <tbody>{trades.map((x) => (
      <tr key={x.id}><td><N>{x.closed.slice(5, 10)} {clock(x.closed)}</N></td><td><N>{x.symbol}</N></td><td><N>{x.qty}</N></td><td><N>{num(x.entry_price)}</N></td>
        <td><N>{num(x.exit_price)}</N> {t("x." + x.exit_reason)}</td><td><N tone={x.pnl}>{usd(x.pnl)}</N></td><td><N tone={x.r}>{signed(x.r)}</N></td></tr>
    ))}</tbody>
  </table></div>;
}

export default function Portfolio({ snap, trades, act }: { snap: Snapshot; trades: Trade[]; act: (p: Promise<unknown>) => void }) {
  const t = useT(), p = snap.portfolio, manual = snap.status.broker === "manual";
  return (
    <>
      <div className="stats">
        <Stat label={t("equity")}><N>{usd(p.equity)}</N></Stat>
        <Stat label={t("day_pnl")}><N tone={p.day_pnl}>{usd(p.day_pnl)}</N></Stat>
        <Stat label={t("cash")}><N>{usd(p.cash)}</N></Stat>
      </div>
      <section className="panel">
        <h2>{t("open_positions")}</h2>
        {manual && <p className="note">{t("manual_note")}</p>}
        {!p.positions.length && <Empty>{t("empty_positions")}</Empty>}
        {p.positions.map((x) => (
          <article className="position" key={x.id}>
            <header><strong><N>{x.symbol}</N></strong><N>{x.qty} × {num(x.entry_price)}</N><N tone={x.unrealized}>{usd(x.unrealized)}</N>
              {x.closing ? <span className="tag">{t("closing")}: {t("x." + x.closing)}</span> : <button onClick={() => act(api(`/positions/${x.symbol}/close`, "POST"))}>{t("close")}</button>}
            </header>
            <dl className="facts">
              <div><dt>{t("price")}</dt><dd><N>{num(x.last_price)}</N></dd></div><div><dt>{t("stop")}</dt><dd><N>{num(x.stop)}</N></dd></div>
              <div><dt>{t("target1")}</dt><dd><N>{num(x.target1)}{x.t1_done ? " ✓" : ""}</N></dd></div><div><dt>{t("target2")}</dt><dd><N>{num(x.target2)}</N></dd></div>
            </dl>
            {manual && <Fill symbol={x.symbol} side="sell" qty={x.qty} price={x.last_price} act={act} />}
          </article>
        ))}
        {!!p.pending.length && <h3>{t("working_orders")}</h3>}
        {p.pending.map((s) => (
          <article className="position" key={s.id}>
            <header><strong><N>{s.symbol}</N></strong><N>{s.qty} × {num(s.entry_limit)}</N><span>{t("stop")} <N>{num(s.stop)}</N></span></header>
            {manual && <Fill symbol={s.symbol} side="buy" qty={s.qty} price={s.entry_limit} act={act} />}
          </article>
        ))}
      </section>
      <section className="panel"><h2>{t("closed_trades")}</h2><TradeTable trades={trades} /></section>
    </>
  );
}
