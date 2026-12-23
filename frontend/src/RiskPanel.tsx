import { useEffect, useState } from "react";
import { api } from "./api";
import type { Profile, Snapshot } from "./types";
import { clock, N, num, Stat, usd, useT } from "./ui";

const FIELDS: [keyof Profile, string[]][] = [
  ["risk", ["capital", "risk_per_trade_pct", "max_daily_loss_pct", "max_consecutive_losses", "max_positions", "max_trades_per_day", "max_position_pct", "max_entry_slippage_pct"]],
  ["strategy", ["min_price", "max_price", "min_score", "min_rvol", "max_spread_pct", "min_net_rr", "opening_range_minutes", "max_hold_min"]],
];

export function KillButton({ killed, act }: { killed: boolean; act: (p: Promise<unknown>) => void }) {
  const t = useT();
  const [armed, setArmed] = useState(false);
  useEffect(() => { if (!armed) return; const h = setTimeout(() => setArmed(false), 4000); return () => clearTimeout(h); }, [armed]);
  if (killed) return <span className="tag bad">{t("killed")}</span>;
  return <button className="kill" title={t("kill_help")} onClick={() => { if (armed) { act(api("/kill", "POST", {})); setArmed(false); } else setArmed(true); }}>{t(armed ? "kill_confirm" : "kill")}</button>;
}

export default function RiskPanel({ snap, act, notify }: { snap: Snapshot; act: (p: Promise<unknown>) => void; notify: (m: string) => void }) {
  const t = useT(), r = snap.risk;
  const [form, setForm] = useState<Record<string, string> | null>(null), [base, setBase] = useState<Profile | null>(null);
  const [events, setEvents] = useState<{ ts: string; kind: string; symbol?: string; reason?: string }[]>([]);
  useEffect(() => {
    api<Profile>("/settings").then((p) => {
      setBase(p);
      setForm(Object.fromEntries(FIELDS.flatMap(([g, ks]) => ks.map((k) => [k, String((p[g] as Record<string, unknown>)[k])])).concat([["model", String(p.costs.model)]])));
    }).catch(() => {});
    api<typeof events>("/events").then(setEvents).catch(() => {});
  }, [r.killed]);

  const save = () => {
    if (!base || !form) return;
    const next = structuredClone(base);
    for (const [g, ks] of FIELDS) for (const k of ks) (next[g] as Record<string, unknown>)[k] = Number(form[k]);
    next.costs.model = form.model;
    act(api<Profile>("/settings", "PUT", next).then((p) => { setBase(p); notify(t("saved")); }));
  };
  const used = Math.min(100, Math.max(0, (-r.day_pnl / r.daily_loss_limit) * 100));
  const filters = Object.entries(r.filters).sort((a, b) => b[1] - a[1]), top = filters[0]?.[1] ?? 1;
  return <>
    <section className="panel">
      <div className="killrow">
        <p>{r.killed ? t("killed") : r.day_halted ? `${t("day_stopped")}: ${t("b." + r.day_halted)}` : t("kill_help")}</p>
        {r.killed ? <button className="primary" onClick={() => act(api("/release", "POST", { confirm: "RELEASE" }))}>{t("release")}</button> : <KillButton killed={false} act={act} />}
      </div>
      <div className="stats">
        <Stat label={t("day_pnl")} note={<div className="track loss"><div style={{ width: `${used}%` }} /></div>}><N tone={r.day_pnl}>{usd(r.day_pnl)}</N></Stat>
        <Stat label={t("daily_limit")}><N>{usd(-r.daily_loss_limit)}</N></Stat>
        <Stat label={t("risk_trade")}><N>{usd(r.risk_per_trade)}</N></Stat>
        <Stat label={t("trades_today")}><N>{r.trades_today}</N></Stat>
        <Stat label={t("losses_row")}><N>{r.consecutive_losses}</N></Stat>
      </div>
    </section>
    {!!filters.length && <section className="panel"><h2>{t("filters")}</h2><div className="parts">{filters.map(([k, n]) => (
      <div className="part" key={k}><span>{t("b." + k)}</span><div className="track"><div style={{ width: `${(n / top) * 100}%` }} /></div><N>{num(n, 0)}</N></div>
    ))}</div></section>}
    {form && <section className="panel"><h2>{t("settings")}</h2>
      <form className="settings" onSubmit={(e) => { e.preventDefault(); save(); }}>
        {FIELDS.flatMap(([, ks]) => ks).map((k) => <label key={k}>{t("s." + k)}<input dir="ltr" inputMode="decimal" value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></label>)}
        <label>{t("s.model")}<select value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })}><option value="sahm">{t("sahm")}</option><option value="alpaca">{t("alpaca")}</option></select></label>
        <button className="primary">{t("save")}</button>
      </form>
    </section>}
    <section className="panel"><h2>{t("activity")}</h2><ul className="events">{events.map((e, i) => <li key={i}><N>{e.ts ? clock(e.ts) : ""}</N> {t("e." + e.kind)} {e.symbol && <N>{e.symbol}</N>}</li>)}</ul></section>
  </>;
}
