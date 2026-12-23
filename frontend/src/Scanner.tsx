import { useEffect, useState } from "react";
import { api } from "./api";
import Chart from "./Chart";
import { SignalCard } from "./Signals";
import type { ChartData, Row, Signal, Snapshot } from "./types";
import { clock, compact, Empty, N, num, signed, useT } from "./ui";

const MAX: Record<string, number> = { rvol: 20, momentum: 15, volume_spike: 15, trend: 15, alignment_5m: 5, catalyst: 10, gap: 5, float: 5, liquidity: 10 };

function Detail({ row }: { row: Row }) {
  const t = useT();
  return (
    <div className="detail">
      <div className="parts">
        {Object.entries(row.components).map(([k, v]) => {
          const max = MAX[k] ?? 20, gap = row.data_gaps.includes(k);
          return (
            <div key={k} className="part">
              <span>{t("c." + k)}</span>
              <div className="track"><div style={{ width: `${Math.min(100, (v / max) * 100)}%` }} /></div>
              <N>{gap ? "?" : num(v, 0)}</N>
            </div>
          );
        })}
      </div>
      <p className="note">{t("score_note")}</p>
      <dl className="facts">
        <div><dt>{t("gap")}</dt><dd><N>{signed(row.gap_pct, 1, "%")}</N></dd></div>
        <div><dt>{t("rsi")}</dt><dd><N>{num(row.rsi, 0)}</N></dd></div>
        <div><dt>{t("roc5")}</dt><dd><N>{signed(row.roc5, 1, "%")}</N></dd></div>
        <div><dt>{t("spread")}</dt><dd><N>{num(row.spread_pct)}%</N></dd></div>
        <div><dt>{t("float")}</dt><dd><N>{compact(row.float)}</N></dd></div>
        <div><dt>{t("volume")}</dt><dd><N>{compact(row.volume)}</N></dd></div>
      </dl>
      <h4>{t("news")}</h4>
      {row.news.length ? <ul className="news">{row.news.map((n, i) => (
        <li key={i}><N>{clock(n.ts)}</N> {/^https:\/\//.test(n.url) ? <a href={n.url} target="_blank" rel="noreferrer noopener" dir="auto">{n.headline}</a> : <span dir="auto">{n.headline}</span>}</li>
      ))}</ul> : <p className="note">{t("no_news")}</p>}
    </div>
  );
}

export default function Scanner({ snap, signals, act }: { snap: Snapshot; signals: Signal[]; act: (p: Promise<unknown>) => void }) {
  const t = useT();
  const [sel, setSel] = useState("");
  const [chart, setChart] = useState<ChartData | null>(null);
  const rows = snap.watchlist, row = rows.find((r) => r.symbol === sel) ?? rows[0];
  const symbol = row?.symbol;

  useEffect(() => {
    if (!symbol) return;
    let live = true;
    api<ChartData>(`/chart/${symbol}`).then((d) => live && setChart(d)).catch(() => {});
    return () => { live = false; };
  }, [symbol, snap]);

  const signal = signals.find((s) => s.symbol === symbol);
  // Levels of a blocked or expired signal must not look like a live plan on the chart
  const fresh = signal && signal.status !== "blocked" && new Date(snap.status.now) <= new Date(signal.expires) ? signal : undefined;
  return (
    <div className="scanner">
      <section className="panel list">
        <h2>{t("watchlist")}</h2>
        {!rows.length && <Empty>{t("empty_watch")}</Empty>}
        {!!rows.length && <div className="scroll"><table>
          <thead><tr><th>{t("symbol")}</th><th>{t("price")}</th><th>{t("change")}</th><th>{t("rvol")}</th><th>{t("score")}</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.symbol} aria-selected={r.symbol === symbol} onClick={() => setSel(r.symbol)}>
              <td><button className="sym"><N>{r.symbol}</N></button>{r.halted ? <em className="tag bad">{t("halted")}</em> : r.cooldown ? <em className="tag">{t("cooldown")}</em> : null}</td>
              <td><N>{num(r.price)}</N></td>
              <td><N tone={r.change_pct}>{signed(r.change_pct, 1, "%")}</N></td>
              <td><N>{num(r.rvol, 1)}x</N></td>
              <td><div className="scorecell"><div className="track"><div style={{ width: `${r.score}%` }} /></div><N>{r.score.toFixed(0)}</N></div></td>
            </tr>
          ))}</tbody>
        </table></div>}
        {!!snap.movers.length && <>
          <h2>{t("movers")}</h2>
          <ul className="movers">{snap.movers.slice(0, 10).map((m) => (
            <li key={m.symbol}><N>{m.symbol}</N><N>{num(m.price)}</N><N tone={m.change_pct}>{signed(m.change_pct, 1, "%")}</N><N>{compact(m.volume)}</N></li>
          ))}</ul>
        </>}
      </section>
      {row && <section className="panel main">
        <h2 className="ticker"><N>{row.symbol}</N> <N>{num(row.price)}</N> <N tone={row.change_pct}>{signed(row.change_pct, 1, "%")}</N></h2>
        {chart?.symbol === symbol && <Chart data={chart} signal={fresh} />}
      </section>}
      {row && <section className="panel side">
        {signal && <SignalCard s={signal} act={act} open />}
        <Detail row={row} />
      </section>}
    </div>
  );
}
