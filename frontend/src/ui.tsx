import { createContext, useContext, type ReactNode } from "react";
import { tr, type Lang } from "./i18n";
import type { Item } from "./types";

export const LangCtx = createContext<Lang>("ar");
export const useT = () => {
  const lang = useContext(LangCtx);
  return (k: string, p?: Record<string, unknown>) => tr(lang, k, p);
};

export const num = (x: number | null | undefined, d = 2) => (x === null || x === undefined || !isFinite(x) ? "–" : x.toFixed(d));
export const signed = (x: number | null | undefined, d = 2, suffix = "") =>
  x === null || x === undefined ? "–" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(d)}${suffix}`;
export const usd = (x: number | null | undefined) =>
  x === null || x === undefined ? "–" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const compact = (x: number | null | undefined) =>
  x === null || x === undefined ? "–" : Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(x);
export const clock = (iso: string | number, tz = "America/New_York") =>
  new Date(iso).toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit" });

/** Numbers and tickers stay left-to-right inside Arabic text. */
export const N = ({ children, tone }: { children: ReactNode; tone?: number | null }) => (
  <bdi dir="ltr" className={"n" + (tone ? (tone > 0 ? " up" : " down") : "")}>{children}</bdi>
);

export function Items({ title, items, cls = "" }: { title: string; items: Item[]; cls?: string }) {
  const t = useT();
  if (!items.length) return null;
  return (
    <section className={"items " + cls}>
      <h4>{title}</h4>
      <ul>{items.map((x, i) => <li key={i}>{t("i." + x.code, x.params)}</li>)}</ul>
    </section>
  );
}

export function Stat({ label, children, note }: { label: string; children: ReactNode; note?: ReactNode }) {
  return <div className="stat"><span>{label}</span><strong>{children}</strong>{note && <small>{note}</small>}</div>;
}

export const Empty = ({ children }: { children: ReactNode }) => <p className="empty">{children}</p>;
