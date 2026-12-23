import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { T, tr } from "./i18n";

const py = (f: string) => readFileSync(new URL(`../../backend/falcon/${f}`, import.meta.url), "utf8");

test("every code the backend can emit has Arabic and English text", () => {
  const strategy = py("strategy.py"), risk = py("risk.py");
  const items = [...strategy.matchAll(/item\("(\w+)"/g)].map((m) => "i." + m[1]);
  const blocks = [...(strategy + risk).matchAll(/out\.append\("(\w+)"\)/g)].map((m) => "b." + m[1]);
  expect(items.length).toBeGreaterThan(10);
  expect(blocks.length).toBeGreaterThan(20);
  expect([...items, ...blocks].filter((k) => !T[k])).toEqual([]);
});

test("placeholders match in both languages", () => {
  const ph = (s: string) => [...s.matchAll(/\{\w+\}/g)].map((m) => m[0]).sort();
  for (const [k, [ar, en]] of Object.entries(T)) expect(ph(ar), k).toEqual(ph(en));
  expect(tr("en", "i.gap", { pct: 5 })).toBe("Gapped up 5%");
});
