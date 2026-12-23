import { useEffect, useState } from "react";
import { api } from "./api";
import { EquityCurve } from "./Chart";
import type { Group, Performance, Summary } from "./types";
import { Empty, N, num, Stat, signed, usd, useT } from "./ui";

type Entry = { id: string; kind: string; created: string; dataset: string; headline?: { costs?: string } };
type Report = { kind: string; dataset: string; summary?: Summary; breakdown?: Record<string, Group[]>; oos?: { summary: Summary; breakdown: Record<string, Group[]> }; holdout?: { range: string[]; summary?: Summary } };

function Summary_({ s }: { s: Summary }) {
  const t = useT();
  return <>
    <p className={"verdict " + s.verdict}>{t("verdict." + s.verdict)}</p>
    <div className="stats">
      <Stat label={t("trades")}><N>{s.trades}</N></Stat>
      <Stat label={t("pnl")} note={<>{t("fees")} <N>{usd(s.fees)}</N></>}><N tone={s.net_pnl}>{usd(s.net_pnl)}</N></Stat>
      <Stat label={t("expectancy")} note={s.expectancy_r_ci95 && <>{t("ci")} <N>{signed(s.expectancy_r_ci95[0])} … {signed(s.expectancy_r_ci95[1])}R</N></>}><N tone={s.expectancy_r}>{signed(s.expectancy_r)}R</N></Stat>
      <Stat label={t("win_rate")}><N>{num(s.win_rate, 1)}%</N></Stat>
      <Stat label={t("profit_factor")}><N>{num(s.profit_factor)}</N></Stat>
      <Stat label={t("avg_rr")}><N>{num(s.avg_reward_risk)}</N></Stat>
      <Stat label={t("max_dd")}><N>{num(s.max_drawdown_pct, 1)}%</N></Stat>
      <Stat label={t("sharpe")}><N>{num(s.sharpe)}</N></Stat>
    </div>
    {s.equity_curve.length > 1 && <><h3>{t("equity_curve")}</h3><EquityCurve points={s.equity_curve} /></>}
  </>;
}

function Breakdown({ data }: { data: Record<string, Group[]> }) {
  const t = useT();
  return <div className="breaks">{Object.entries(data).filter(([, g]) => g.length).map(([k, groups]) => (
    <section key={k}><h3>{t("by." + k)}</h3><div className="scroll"><table>
      <thead><tr><th /><th>{t("count")}</th><th>{t("wins")}</th><th>R</th><th>{t("pnl")}</th></tr></thead>
      <tbody>{groups.map((g) => <tr key={g.key}><td><bdi className="n">{k === "exit" ? t("x." + g.key) : t(g.key)}</bdi></td><td><N>{g.trades}</N></td><td><N>{num(g.win_rate, 0)}%</N></td><td><N tone={g.expectancy_r}>{signed(g.expectancy_r)}</N></td><td><N tone={g.net_pnl}>{usd(g.net_pnl)}</N></td></tr>)}</tbody>
    </table></div></section>
  ))}</div>;
}

export default function Analytics({ perf }: { perf: Performance | null }) {
  const t = useT();
  const [list, setList] = useState<Entry[]>([]), [rep, setRep] = useState<Report | null>(null);
  useEffect(() => { api<Entry[]>("/backtests").then(setList).catch(() => {}); }, []);
  const body = rep?.oos ?? (rep?.summary ? { summary: rep.summary, breakdown: rep.breakdown ?? {} } : null);
  return <>
    <section className="panel"><h2>{t("paper_results")}</h2>{perf && <><Summary_ s={perf.summary} />{!!perf.summary.trades && <Breakdown data={perf.breakdown} />}</>}</section>
    <section className="panel"><h2>{t("backtests")}</h2>
      {!list.length && <Empty>{t("no_backtests")}</Empty>}
      <div className="row wrap">{list.map((e) => <button key={e.id} onClick={() => api<Report>(`/backtests/${e.id}`).then(setRep)}><N>{e.kind} {e.created.slice(0, 16).replace("T", " ")} · {e.dataset.split(":")[0]}{e.headline?.costs ? ` · ${e.headline.costs}` : ""}</N></button>)}</div>
      {rep && body && <><h3>{t(rep.oos ? "out_sample" : "in_sample")}</h3><p className="note" dir="ltr">{rep.dataset}</p><Summary_ s={body.summary} /><Breakdown data={body.breakdown} /></>}
      {rep?.holdout?.summary && <><h3>Holdout <N>{rep.holdout.range.join(" → ")}</N></h3><Summary_ s={rep.holdout.summary} /></>}
    </section>
  </>;
}
