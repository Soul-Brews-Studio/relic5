// #405: a machine that comes and goes is grey "away", an old MISMATCH is stale, only a fresh one is red; and Home counts
// one thing once.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { MachineFresh, Status } from "../src/types";

(globalThis as unknown as { document?: unknown }).document ??= { querySelector: () => null };
const { GlancePage, checks, untold } = await import("../src/views/GlancePage");

const DAY = 86400;
const ago = (days: number) => new Date(Date.now() - days * DAY * 1000).toISOString();
const m = (f: MachineFresh, days: number): MachineFresh => ({ push_age_s: days * DAY, pushed_at: ago(days), ...f });
const OLD = "2026-12-10 02:26:28 SYNC MISMATCH  mba: text|2  hub: text|1";
const AWAY = m({ state: "away", occasional: true, sync: OLD, sync_stale: true }, 13);

const hub = (machines: Record<string, MachineFresh>, over: Partial<Status> = {}) => ({
  you: "loopback", home: "/x", code: { name: "relic5", version: "1" }, hub_machine: "m6", warnings: [],
  watermarks: { index: { at: "x", rows: 10 }, fts: { at: "x", rows: {} }, vectors: { at: "x", pending: 0, tables: {} } },
  months: { total: 1, sealed: 0, open: "2026-12", list: [] }, freshness: { machines, fts: { at: "x", age_s: 60 } },
  store: { parts: {}, search: {}, vectors: {}, logs: 0, search_total: 0, total: 1, manifests: 0, disk: { total: 2e12, used: 1e12, free: 1e12, free_pct: 50 } },
  resources: { load: [0, 0, 0], cpus: 8 }, machines: Object.fromEntries(Object.keys(machines).map(k => [k, {}])), versions: {}, rows: { text: 10 },
  jobs: { running: [], recent: [], last_error: null }, backup: { at: ago(0), bytes: 1, message: null, age_s: 60, host: "m5" },
  seals: { machines: {}, verify: { at: "x", checked: 3, problems: [] } }, ...over,
}) as unknown as Status;
const chip = (f: MachineFresh) => checks(hub({ mba: f }), []).find(c => c.key === "m-mba")!;
const page = (s: Status) => renderToStaticMarkup(<GlancePage s={s} error={null} at={new Date()} openHub={() => {}} search={() => {}} />);

test("each state has its colour, its figure and its command", () => {
  const away = chip(AWAY);
  expect([away.level, away.big, away.command]).toEqual(["away", "away 13 d", undefined]);
  const red = chip(m({ state: "mismatch", sync: "2026-12-23 11:24:08 SYNC MISMATCH  x" }, 0));
  expect(red.level).toBe("failed");
  expect(red.text).toContain("MISMATCH 11:24");
  expect(chip(m({ state: "late", sync: OLD, sync_stale: true }, 13)).level).toBe("warning");
  const stale = chip(m({ state: "stale", sync: OLD, sync_stale: true }, 3));
  expect([stale.level, stale.big]).toEqual(["unknown", "3 d, check stale"]);
  expect(stale.text).toContain("MISMATCH 12-10, stale");
  expect(chip(m({ state: "ok", sync: "2026-12-23 11:24:08 SYNC OK  x" }, 1)).level).toBe("ok");
  expect(chip({}).level).toBe("unknown");   // a hub that says nothing: never a guess
});

test("away machines are not in the sentence's count, and nothing on the page is red for them", () => {
  const html = page(hub({ m5: m({ state: "ok", sync: "2026-12-23 11:24:08 SYNC OK  x" }, 0), mba: AWAY }));
  expect(html).toContain("All in. 1 of 1 machines synced (1 away)");
  expect(html).toContain("away 13 d");
  expect(html).toContain("· occasional");
  expect(html).toContain("MISMATCH 12-10, stale");
  expect(html).not.toMatch(/border-danger|bg-danger-wash|text-danger/);
});

test("one thing is counted once", () => {
  const line = "2026-12-23 11:24:08 SYNC MISMATCH  mba: text|2  hub: text|1";
  const warnings = [`machine mba: ${line}`, "last backup 37 h ago, at x (should run nightly)", "disk: only 11.9% (29 GB) free on m6", "month recap missing for 2026-11"];
  const s = hub({ mba: m({ state: "mismatch", sync: line }, 0) }, { warnings, backup: { at: ago(2), bytes: 1, message: null, age_s: 2 * DAY, host: "m5" } });
  s.store.disk = { total: 228e9, used: 199e9, free: 29e9, free_pct: 11.9 };
  expect(page(s)).toContain("4 things need you: mba, Backup, Disk on m6.");   // and the recap
  expect(untold(warnings, [])).toEqual(warnings);   // no check says it: the hub's warning stands
});
