import { useCallback, useEffect, useRef, useState } from "react";
import Analytics from "./Analytics";
import { api, ApiError, connect } from "./api";
import { tr, type Lang } from "./i18n";
import Portfolio from "./Portfolio";
import RiskPanel, { KillButton } from "./RiskPanel";
import Scanner from "./Scanner";
import Signals from "./Signals";
import type { Performance, Signal, Snapshot, Status } from "./types";
import { clock, LangCtx, N, num } from "./ui";

const TABS = ["scanner", "signals", "portfolio", "analytics", "risk"] as const;
type Tab = (typeof TABS)[number];

export default function App() {
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem("falcon.lang") === "en" ? "en" : "ar"));
  const [tab, setTab] = useState<Tab>("scanner");
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [perf, setPerf] = useState<Performance | null>(null);
  const [up, setUp] = useState(true), [auth, setAuth] = useState(false), [bad, setBad] = useState(false), [toast, setToast] = useState("");
  const [session, setSession] = useState(0);
  const timer = useRef(0);
  const t = useCallback((k: string, p?: Record<string, unknown>) => tr(lang, k, p), [lang]);

  useEffect(() => {
    localStorage.setItem("falcon.lang", lang);
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  }, [lang]);

  const notify = useCallback((m: string) => { setToast(m); clearTimeout(timer.current); timer.current = window.setTimeout(() => setToast(""), 5000); }, []);
  const refresh = useCallback(() => {
    api<Snapshot>("/snapshot").then(setSnap).catch((e) => e instanceof ApiError && e.status === 401 && setAuth(true));
    api<Signal[]>("/signals").then(setSignals).catch(() => {});
    api<Performance>("/performance").then(setPerf).catch(() => {});
  }, []);
  const act = useCallback((p: Promise<unknown>) => { p.then(refresh).catch((e) => notify(`${t("request_failed")}: ${e.message}`)); }, [refresh, notify, t]);

  useEffect(() => {
    if (auth) return;
    refresh();
    return connect((type, d) => {
      if (type === "snapshot") setSnap(d);
      else if (type === "status") setSnap((s) => (s ? { ...s, status: d as Status } : s));
      else if (type === "signal") setSignals((l) => [d, ...l.filter((x) => x.id !== d.id)].slice(0, 200));
      else if (type === "trade") api<Performance>("/performance").then(setPerf).catch(() => {});
    }, (ok) => { setUp(ok); if (ok) refresh(); });
  }, [auth, session, refresh]);

  if (auth) return (
    <form className="login" onSubmit={(e) => {
      e.preventDefault();
      api("/login", "POST", { token: new FormData(e.currentTarget).get("token") }).then(() => { setAuth(false); setSession((n) => n + 1); }).catch(() => setBad(true));
    }}>
      <h1>FALCON SCALPER</h1><label>{t("login")}<input name="token" type="password" dir="ltr" autoComplete="current-password" autoFocus /></label>
      {bad && <p className="err">{t("login_bad")}</p>}<button className="primary">{t("login_btn")}</button>
    </form>
  );

  const s = snap?.status;
  return (
    <LangCtx.Provider value={lang}>
      <header className="top">
        <h1><N>FALCON SCALPER</N></h1>
        {s && <div className="clocks"><span>{t("new_york")} <N>{clock(s.now)}</N></span><span>{t("riyadh")} <N>{clock(s.now, "Asia/Riyadh")}</N></span>
          <span className={"phase " + s.phase}>{t("phase." + s.phase)}</span>
          <span>{t("data_age")} <N>{s.bar_age_s === null ? "–" : `${num(s.bar_age_s, 0)}s`}</N></span><span><N>{s.feed.toUpperCase()}</N></span></div>}
        <div className="tools"><span className="tag">{t("paper_only")}</span><button onClick={() => setLang(lang === "ar" ? "en" : "ar")}>{lang === "ar" ? "English" : "العربية"}</button>{snap && <KillButton killed={snap.risk.killed} act={act} />}</div>
      </header>
      {s?.synthetic && <div className="banner demo">{t("synthetic")}</div>}
      {!up && <div className="banner bad" role="alert">{t("offline")}</div>}
      {up && s && !s.connected && <div className="banner bad" role="alert">{t("feed_down")} <span dir="auto">{s.error}</span></div>}
      {up && s?.connected && s.stale && <div className="banner bad" role="alert">{t("stale")}</div>}
      <nav>{TABS.map((x) => <button key={x} aria-current={tab === x ? "page" : undefined} onClick={() => setTab(x)}>{t(x)}{x === "signals" && !!snap?.portfolio.awaiting.length && <N> ({snap.portfolio.awaiting.length})</N>}</button>)}</nav>
      <main>{snap && <>
        {tab === "scanner" && <Scanner snap={snap} signals={signals} act={act} />}
        {tab === "signals" && <Signals signals={signals} act={act} />}
        {tab === "portfolio" && <Portfolio snap={snap} trades={perf?.trades ?? []} act={act} />}
        {tab === "analytics" && <Analytics perf={perf} />}
        {tab === "risk" && <RiskPanel snap={snap} act={act} notify={notify} />}
      </>}</main>
      {toast && <div className="toast" role="status">{toast}</div>}
    </LangCtx.Provider>
  );
}
