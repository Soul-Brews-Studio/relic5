// #405: a machine that comes and goes is grey "away", an old MISMATCH is stale, only a fresh one is red; and Home, the
// shell and the floating card count the same things, each once.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { JobEvent, MachineFresh, Status } from "../src/types";

const g = globalThis as unknown as Record<string, unknown>;
g.document ??= { querySelector: () => null };
g.localStorage ??= { getItem: () => null, setItem: () => {} };
g.location ??= { hash: "", pathname: "/" };
const { GlancePage, checks, untold } = await import("../src/views/GlancePage");
const { Incidents, openItems, shellWords } = await import("../src/components/Incidents");
const { IncidentsView } = await import("../src/views/IncidentsView");
const { secs } = await import("../src/format");
const { machineLevel, machineNames } = await import("../src/components/sync");
const { prefetch } = await import("../src/api");
const { App } = await import("../src/App");

const DAY = 86400;
const ago = (days: number) => new Date(Date.now() - days * DAY * 1000).toISOString();
/** A machine's own clock (Bangkok) so many days ago, as its check's line carries it. */
const stamp = (days: number) => new Date(Date.now() - days * DAY * 1000 + 7 * 3600e3).toISOString().slice(0, 19).replace("T", " ");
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
const page = (s: Status, error: string | null = null) =>
  renderToStaticMarkup(<GlancePage s={s} items={openItems(s, [], error)} error={error} at={new Date()} openHub={() => {}} search={() => {}} />);
const shell = (s: Status) => shellWords(s, null, openItems(s, [], null));

test("each state has its colour, its figure and its command", () => {
  const away = chip(AWAY);
  expect([away.level, away.big, away.command]).toEqual(["away", "away 13 d", undefined]);
  // red: the word, the day of the check, what it counted, and a command that can make it green again (relic-chain's own
  // check arrives with the push after, so it could only make it stale)
  const line = stamp(5), red = chip(m({ state: "mismatch", sync: `${line} SYNC MISMATCH  mba: text|2  hub: text|1` }, 5));
  expect([red.level, red.big, red.command]).toEqual(["failed", "MISMATCH 5 d", "ssh mba 'RELIC5_MACHINE=mba ~/.local/bin/relic5 import'"]);
  expect(red.text).toBe(`Its last check (${line.slice(5, 16)}) found other counts on the hub than on the machine: mba: text|2  hub: text|1`);
  const late = chip(m({ state: "late", sync: OLD, sync_stale: true }, 13));
  expect([late.level, late.big]).toEqual(["warning", "late 13 d"]);
  expect(late.command).toContain("relic-chain");
  const stale = chip(m({ state: "stale", sync: OLD, sync_stale: true }, 3));
  expect([stale.level, stale.big]).toEqual(["unknown", "3 d, check stale"]);
  expect(stale.text).toContain("MISMATCH 12-10, stale");
  expect(chip(m({ state: "ok", sync: `${stamp(0)} SYNC OK  x` }, 0)).text).toContain(`SYNC ${stamp(0).slice(11, 16)}.`);
  expect(chip(m({ state: "ok", sync: `${stamp(3)} SYNC OK  x` }, 3)).text).toContain(`SYNC ${stamp(3).slice(5, 16)}.`);   // not today's
  expect(chip({}).level).toBe("unknown");   // a hub that says nothing: never a guess
  expect(chip({}).text).toContain("it runs an older version than this page");
  expect(chip({ state: "unknown" }).text).toStartWith("No push seen");
  expect(machineLevel({ state: "asleep" as never })).toBe("unknown");   // a word of a later hub
  // its folder was moved away (retired), and the index has not run yet
  expect(checks(hub({}, { machines: { old: {} } }), []).find(c => c.key === "m-old")!.text).toStartWith("Its folder is gone from the hub");
});

test("a machine that checks and whose pushes do not arrive whole", () => {
  const late = chip(m({ state: "late", partial: true, sync: `${stamp(0)} SYNC OK  x` }, 13));
  expect([late.level, late.text]).toEqual(["warning", `It is there (SYNC ${stamp(0).slice(11, 16)}), and no push arrived whole for 13 d: its import says what fails.`]);
  // a new one, whose first push lost a stream: the hub has its folder and its check, no rows and no push time
  const s = hub({ m5: m({ state: "ok" }, 0) }), line = `${stamp(0)} SYNC MISMATCH  mini: text|2  hub: text|1`;
  s.freshness.machines.mini = { state: "mismatch", sync: line, partial: true };
  s.warnings = [`machine mini: ${line}`];
  expect(machineNames(s).sort()).toEqual(["m5", "mini"]);
  expect(page(s)).toContain("1 thing needs you: mini.");
});

test("an age is never rounded up, as relic5 doctor says it", () => {   // tests/test_doctor.py has the same figures
  expect([45, 3599, 7199, 7200, 36.9 * 3600, 47.9 * 3600, 2 * DAY, 13.9 * DAY].map(secs)).toEqual(["45 s", "59 min", "119 min", "2 h", "36 h", "47 h", "2 d", "13 d"]);
});

test("away machines are not in the sentence's count, and nothing on the page is red for them", () => {
  const html = page(hub({ m5: m({ state: "ok", sync: "2026-12-23 11:24:08 SYNC OK  x" }, 0), mba: AWAY }));
  expect(html).toContain("All in. 1 of 1 machines synced (1 away)");
  expect(page(hub({ mba: AWAY }))).toContain("All in. Machines: 1 away, searchable to");
  const stale = m({ state: "stale", sync: OLD, sync_stale: true }, 3);
  expect(page(hub({ m5: m({ state: "ok" }, 0), white: stale, mba: AWAY }))).toContain("All in. 1 of 1 machines synced (1 check stale, 1 away)");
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
  expect(page(s)).toContain("3 things need you: mba, Backup, Disk on m6.");
  expect(page(s)).toContain("3 warnings<");           // the two that are late, and the recap that nobody has to act on
  expect(untold(warnings, [])).toEqual(warnings);   // no check says it: the hub's warning stands
  // an old backup is one thing, one that failed or a month without its backup's recap is another
  const others = ["last backup failed at 2026-12-23T01:00:00Z: no space left", "config: 1 file(s) refused as key-shaped, not indexed: x@m5:backup.sh"];
  expect(untold(others, [{ key: "backup", level: "warning" }])).toEqual(others);
  const none = "no BM25 index published: search answers by substring";
  expect(untold(["seal: mba 2026-09 text: gone", "seal day 2026-12: still sealing", none], [{ key: "seals", level: "failed" }, { key: "index", level: "failed" }]))
    .toEqual(["seal day 2026-12: still sealing"]);
  expect(untold([none], [{ key: "index", level: "warning" }])).toEqual([none]);   // an old index in the bucket, and none here
  // the jobs check knows the failures of one day
  const failed = [`last push failed at ${ago(0.5)}: machine white`, `last push failed at ${ago(3)}: machine mba`];
  expect(untold(failed, [{ key: "jobs", level: "failed" }])).toEqual([failed[1]]);
});

test("no all-clear for a machine that nobody can judge", () => {
  const both = (white: MachineFresh) => { const s = hub({ m5: m({ state: "ok" }, 0), white }); return [page(s), shell(s)] as const; };
  for (const white of [m({}, 11.9), m({ state: "asleep" as never }, 0), { state: "unknown" as const }]) {   // an older hub, a later one, no push seen
    const [html, words] = both(white);
    expect(html).toContain("Nothing needs you. 1 of 1 machines synced (1 unknown)");
    expect(words).toEqual({ state: "unknown", short: "1 unknown", long: "Nothing needs you (1 unknown)." });
  }
  const none = hub({ "old-import": {} });
  expect(page(none)).toContain("Nothing needs you. No machine pushes here, searchable to");
  expect(shell(none)).toEqual({ state: "ok", short: "Nothing needs you", long: "Nothing needs you." });
});

test("a copy says what is wrong with it, and only that", () => {
  const copy = { of: "m5", snapshot: "x", at: "2026-12-23T03:00:00Z" }, words = "A copy of m5&#x27;s hub";
  const old = hub({ m5: m({ state: "late" }, 9) }, { copy, backup: null, freshness: { machines: { m5: m({ state: "late" }, 9) }, fts: { at: "x", age_s: 9 * DAY } } });
  expect(page(old)).toContain("Search works; nothing new arrives here.");   // its index is as old as the copy
  expect(shell(old)).toMatchObject({ state: "ok", short: "A copy" });
  const torn = { ...old, warnings: ["index table text is missing (text-1): run relic5 index"] };
  expect(page(torn)).toContain(words);
  expect(page(torn)).toContain("1 thing needs you: see the hub&#x27;s warnings.");
  expect(page(torn)).not.toContain("Search works");
  expect(shell(torn)).toMatchObject({ state: "warning", short: "1 needs you" });
});

test("a hub that stops answering, and one that has not answered yet", () => {
  const s = hub({ m5: m({ state: "ok" }, 0) });
  expect(page(s, "500")).toContain("1 thing needs you: The hub did not answer.");
  const view = (s: Status | null) => renderToStaticMarkup(<IncidentsView items={[]} s={s} />);
  expect(view(null)).toContain("Reading the hub…");
  expect(view(null)).not.toContain("Nothing open");
  expect(view(s)).toContain("Nothing open: every check passes");
});

test("the table's badge has the word of its machine", () => {
  const html = page(hub({ mini: m({ state: "stale", sync: OLD, sync_stale: true }, 2), pico: { state: "unknown" } }));
  expect(html).toContain('aria-label="Check stale"');
  expect(html).toContain('aria-label="Unknown"');
});

test("the shell says what Home says", async () => {
  const answers: Record<string, unknown> = {
    "/api/log?n=300": [] as JobEvent[],
    // a late machine and an old index: no warning of the hub's, and the shell said "All in" beside Home's "2 things need you"
    "/api/status": hub({ m5: m({ state: "late" }, 9), mba: AWAY }, { freshness: { machines: { m5: m({ state: "late" }, 9), mba: AWAY }, fts: { at: "x", age_s: 2 * DAY } } }),
  };
  const real = g.fetch;
  g.fetch = async (path: string) => new Response(JSON.stringify(answers[path]));
  try {
    for (const p of Object.keys(answers)) prefetch(p);
    await Bun.sleep(20);
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain("2 things need you: m5, Search index.");
    expect(html).toContain("2 need you ·");             // the phone's top bar
    expect(html).toContain("2 things need you, see Home.");
    expect(html).not.toContain("What failed");          // late is not failed: nothing floats over the page
    expect(html).not.toMatch(/All in|Every machine is in/);
  } finally { g.fetch = real; }
});

test("warnings are counted in their colour on every page and open by a click; only what failed opens by itself (#476, #495)", () => {
  const load = (n: number) => `load: ${n} over 15 min on 12 cpus`;
  const s = (warnings: string[], f: MachineFresh = m({ state: "ok" }, 0)) => hub({ m5: f }, { warnings });
  const corner = (x: Status, hidden = false) => renderToStaticMarkup(<Incidents items={openItems(x, [], null)} whole open={() => {}} hidden={hidden} />);
  // five notes stood on every page as "5 open incidents, needs a look", and then as a grey word on Home alone
  const noted = s([load(11.2), "month recap missing for 2026-11 (bin/relic5-month-recap 2026-11)"]);
  const shut = corner(noted);
  expect(shut).toContain("2 warnings");
  expect(shut).toContain("text-warning");
  expect(shut).toContain('aria-expanded="false"');
  expect(shut).not.toMatch(/load:|<aside/);           // closed: its text covers nothing
  expect(corner(noted, true)).toBe("");               // the Incidents page has the whole list
  expect(corner(s([]))).toBe("");
  // nobody has to act on them, so the shell stays green and Home's sentence does not count them
  expect(shell(noted)).toEqual({ state: "ok", short: "All in", long: "Every machine is in." });
  const home = page(noted);
  expect(home).toMatch(/text-warning[^>]*>2 warnings</);
  expect(home).not.toContain("need you");
  const list = renderToStaticMarkup(<IncidentsView items={openItems(noted, [], null)} s={noted} />);
  expect(list).toContain("Warnings · 2");
  expect(list.match(/bg-warning/g)!.length).toBe(2);
  // a failure opens the card with itself alone; the warnings wait behind their number, there too
  const line = stamp(5), bad = s([load(11.2)], m({ state: "mismatch", sync: `${line} SYNC MISMATCH  m5: text|2  hub: text|1` }, 5));
  const by = corner(bad);
  expect(by).toContain("<aside");
  expect(by).toContain("1 thing failed");
  expect(by).toContain("1 warning<");
  expect(by).not.toContain("load:");
  expect(shell(bad).short).toBe("1 needs you");
  // closed, it stays closed when the load is another one: it opened again at every change
  const before = g.localStorage;   // of this file or of another one that ran first
  g.localStorage = { getItem: (k: string) => k === "relic5-incidents" ? '{"m-m5":0}' : null, setItem: () => {} };
  try {
    for (const n of [11.2, 9.8]) {
      const again = corner(s([load(n)], bad.freshness.machines.m5));
      expect(again).toContain("1 failed");
      expect(again).toContain("1 warning<");
      expect(again).not.toContain("<aside");
    }
  } finally { g.localStorage = before; }
});

test("the shell with nothing to do, on a copy, and without a hub", () => {
  const well = (over: Partial<Status> = {}) => hub({ m5: m({ state: "ok" }, 0), "old-import": {} }, over);
  expect(shellWords(well(), null, [])).toEqual({ state: "ok", short: "All in", long: "Every machine is in." });
  expect(shellWords(hub({ m5: m({ state: "ok" }, 0), mba: AWAY }), null, []).long).toBe("All in (1 away).");
  expect(shellWords(well({ copy: { of: "m5", snapshot: "x", at: "2026-12-23T03:00:00Z" } }), null, [])).toMatchObject({ state: "ok", short: "A copy" });
  expect(shellWords(null, null, []).state).toBe("unknown");
  expect(shellWords(well(), "refused", []).short).toBe("Hub unreachable");
  const one = [{ key: "disk", title: "Disk", level: "failed" as const, text: "" }];
  expect(shellWords(well(), null, one)).toEqual({ state: "failed", short: "1 needs you", long: "1 thing needs you, see Home." });
});
