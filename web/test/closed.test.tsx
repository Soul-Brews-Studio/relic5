// #498: what somebody closed in the corner stays closed, each failure by its own name, and is news again once it was fine for an hour.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { JobEvent, MachineFresh, Status } from "../src/types";

const g = globalThis as unknown as Record<string, unknown>;
g.document ??= { querySelector: () => null };
g.localStorage ??= { getItem: () => null, setItem: () => {} };
g.location ??= { hash: "", pathname: "/" };
const { Incidents, names, openItems } = await import("../src/components/Incidents");
const { read, settle } = await import("../src/closed");

const now = Date.now(), at = (min: number) => new Date(now + min * 60e3).toISOString();
const bad = { state: "mismatch", push_age_s: 60, pushed_at: at(-1), sync: `${new Date(now + 7 * 3600e3).toISOString().slice(0, 19).replace("T", " ")} SYNC MISMATCH  x: text|2  hub: text|1` } as MachineFresh;
const good = { state: "ok", push_age_s: 60, pushed_at: at(-1) } as MachineFresh;
const hub = (machines: Record<string, MachineFresh>, over: Partial<Status> = {}) => ({
  you: "loopback", home: "/x", code: { name: "relic5", version: "1" }, hub_machine: "m6", warnings: [],
  watermarks: { index: { at: "x", rows: 10 }, fts: { at: "x", rows: {} }, vectors: { at: "x", pending: 0, tables: {} } },
  freshness: { machines, fts: { at: "x", age_s: 60 } }, store: { total: 1, disk: { total: 2e12, used: 1e12, free: 1e12, free_pct: 50 } },
  machines: Object.fromEntries(Object.keys(machines).map(k => [k, {}])), jobs: { running: [], recent: [], last_error: null },
  backup: { at: at(-1), bytes: 1, message: null, age_s: 60, host: "m5" }, seals: { machines: {}, verify: { at: "x", checked: 3, problems: [] } }, ...over,
}) as unknown as Status;
const FULL = { disk: { total: 5e11, used: 4.6e11, free: 4e10, free_pct: 8 }, total: 1 } as unknown as Status["store"];
const job = (verb: string, min: number, over: Partial<JobEvent> = {}) => ({ job: verb + min, verb, state: "error", at: at(min), host: "m6", message: "", ...over }) as JobEvent;

/** Whether the card opens by itself, for somebody who closed these before. */
const opens = (closed: Record<string, number>, s: Status | null, evs: JobEvent[] = [], error: string | null = null) => {
  const before = g.localStorage;
  g.localStorage = { getItem: () => JSON.stringify(closed), setItem: () => {} };
  try { return renderToStaticMarkup(<Incidents items={openItems(s, evs, error)} whole={!error} open={() => {}} />).includes("<aside"); } finally { g.localStorage = before; }
};
const failing = (s: Status | null, evs: JobEvent[] = [], error: string | null = null) => openItems(s, evs, error).filter(i => i.level === "failed").flatMap(names);

test("a closed failure stays closed when another one comes and goes, and a new one opens the card", () => {
  const both = hub({ mba: bad }, { store: FULL }), one = hub({ mba: bad });
  expect(failing(both).sort()).toEqual(["disk", "m-mba"]);
  expect(opens({}, one)).toBe(true);
  expect(opens({ "m-mba": 0 }, one)).toBe(false);
  expect(opens({ "m-mba": 0, disk: 0 }, one)).toBe(false);    // the disk is fine again: nothing new
  expect(opens({ "m-mba": 0 }, both)).toBe(true);             // the disk is new
  expect(opens({ "m-mba": 0 }, both, [], "refused")).toBe(true);
});

test("a second job and a second month are failures of their own, and signed out is no outage", () => {
  const s = hub({ m5: good }), index = job("index", -50), backup = job("backup", -5);
  expect(failing(s, [index])).toEqual(["jobs index"]);
  expect(opens({ "jobs index": 0 }, s, [index])).toBe(false);
  expect(opens({ "jobs index": 0 }, s, [job("index", -2), index])).toBe(false);      // the same one again
  expect(opens({ "jobs index": 0 }, s, [backup, index])).toBe(true);
  expect(failing(s, [job("push", -9, { host: "mba" }), job("push", -8, { host: "white" })]).sort()).toEqual(["jobs push mba", "jobs push white"]);
  const sealed = (...problems: string[]) => hub({ m5: good }, { seals: { machines: {}, verify: { at: "x", checked: 3, problems } } } as unknown as Partial<Status>);
  expect(failing(sealed("m5 2026-11 text: part missing"))).toEqual(["seals m5 2026-11 text"]);
  expect(opens({ "seals m5 2026-11 text": 0 }, sealed("m5 2026-11 text: 5 rows, sealed with 6"))).toBe(false);
  expect(opens({ "seals m5 2026-11 text": 0 }, sealed("m5 2026-11 text: part missing", "m5 2026-10 tools: part missing"))).toBe(true);
  expect(opens({ poll: 0 }, null, [], "the hub answered 502")).toBe(false);
  expect(opens({ poll: 0 }, null, [], "signed out: reload this page to sign in again")).toBe(true);
});

test("what was closed is news again when it was fine for an hour, not when it goes back and forth", () => {
  const min = (n: number) => now + n * 60e3;
  // it fails, was closed, and nothing changes
  expect(settle({ disk: 0 }, ["disk"], true, min(0))).toEqual({ disk: 0 });
  // around its limit: fine, failing, fine, failing …
  let c = settle({ disk: 0 }, [], true, min(0));
  expect(c).toEqual({ disk: min(0) });
  c = settle(c, ["disk"], true, min(20)); expect(c).toEqual({ disk: 0 });
  c = settle(c, [], true, min(40)); c = settle(c, [], true, min(99)); expect(c).toEqual({ disk: min(40) });   // since when, not when last
  c = settle(c, ["disk"], true, min(99)); expect(c).toEqual({ disk: 0 });
  // repaired: forgotten after an hour, also when nobody had the page open in between
  expect(settle({ disk: min(0) }, [], true, min(61))).toEqual({});
  expect(settle({ disk: min(0) }, ["disk"], true, min(61))).toEqual({});
});

test("nothing counts as repaired while the hub is away or its job log is not read yet", () => {
  const min = (n: number) => now + n * 60e3;
  expect(settle({ "jobs index": 0, "m-mba": 0 }, ["m-mba"], false, min(0))).toEqual({ "jobs index": 0, "m-mba": 0 });
  // a second outage within the hour: it fails now, whatever else is not known
  expect(settle({ poll: min(0), disk: 0 }, ["poll"], false, min(10))).toEqual({ poll: 0, disk: 0 });
});

test("what an older page wrote down is no reason to stumble", () => {
  const before = g.localStorage;
  try {
    for (const old of ["m-mba|disk", "", "null", "7", "[]"]) {
      g.localStorage = { getItem: () => old, setItem: () => {} };
      expect(Object.keys(read())).toEqual([]);
    }
  } finally { g.localStorage = before; }
});
