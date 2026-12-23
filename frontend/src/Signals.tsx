import { useState } from "react";
import { api } from "./api";
import type { Signal } from "./types";
import { clock, Empty, Items, N, num, usd, useT } from "./ui";

export function SignalCard({ s, act, open = false }: { s: Signal; act: (p: Promise<unknown>) => void; open?: boolean }) {
  const t = useT();
  const [more, setMore] = useState(open);
  return (
    <article className={"signal " + s.status}>
      <header>
        <strong><N>{s.symbol}</N></strong><span className="setup"><N>{s.setup}</N></span>
        <span className={"tag " + (s.status === "blocked" ? "bad" : s.status === "submitted" ? "good" : "")}>{t("status." + s.status)}</span>
        <time><N>{clock(s.ts)}</N></time>
        <span className="score" title={t("score_note")}>{t("score")} <N>{s.score.toFixed(0)}/100</N></span>
      </header>
      {!!s.block_reasons.length && <p className="err">{t("blocked_by")}: {s.block_reasons.map((b) => t("b." + b)).join("، ")}</p>}
      <dl className="facts">
        <div><dt>{t("price")}</dt><dd><N>{num(s.price)}</N></dd></div>
        <div><dt>{t("entry")}</dt><dd><N>{num(s.entry_limit)}</N></dd></div>
        <div><dt>{t("stop")}</dt><dd><N>{num(s.stop)}</N></dd></div>
        <div><dt>{t("target1")}</dt><dd><N>{num(s.target1)}</N></dd></div>
        <div><dt>{t("target2")}</dt><dd><N>{num(s.target2)}</N></dd></div>
        <div><dt>{t("net_rr")}</dt><dd><N>{num(s.net_rr)}</N></dd></div>
        <div><dt>{t("qty")}</dt><dd><N>{s.qty}</N></dd></div>
        <div><dt>{t("risk_usd")}</dt><dd><N>{usd(s.risk_usd)}</N></dd></div>
        <div><dt>{t("rvol")}</dt><dd><N>{num(s.rvol, 1)}x</N></dd></div>
      </dl>
      {s.status === "pending_approval" && <div className="row">
        <button className="primary" onClick={() => act(api(`/signals/${s.id}/approve`, "POST"))}>{t("approve")}</button>
        <button onClick={() => act(api(`/signals/${s.id}/reject`, "POST"))}>{t("reject")}</button>
      </div>}
      <button className="link" aria-expanded={more} onClick={() => setMore(!more)}>{t("reasons")} {more ? "▴" : "▾"}</button>
      {more && <div className="why">
        <Items title={t("reasons")} items={s.reasons} />
        <Items title={t("warnings")} items={s.warnings} cls="warn" />
        <Items title={t("conditions")} items={s.entry_conditions} />
        <Items title={t("invalidation")} items={s.invalidation} />
        {!!s.data_gaps.length && <section className="items"><h4>{t("unknown_inputs")}</h4><p>{s.data_gaps.map((g) => t("c." + g)).join("، ")}</p></section>}
        <p className="note">{t("news")}: <span dir="auto">{s.catalyst ?? t("no_news")}</span></p>
        <p className="note">{t("freshness")}: <N>{num(s.data_age_s, 1)}s</N>. {t("score_note")}</p>
      </div>}
    </article>
  );
}

export default function Signals({ signals, act }: { signals: Signal[]; act: (p: Promise<unknown>) => void }) {
  const t = useT();
  return <div className="cards">{signals.length ? signals.map((s) => <SignalCard key={s.id} s={s} act={act} />) : <Empty>{t("empty_signals")}</Empty>}</div>;
}
