// #447: what the hub still has to index and embed by itself: a card while something waits, runs or failed, else one line.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { JobEvent, Queue, Status } from "../src/types";

const g = globalThis as unknown as Record<string, unknown>;
g.document ??= { querySelector: () => null };
g.localStorage ??= { getItem: () => null, setItem: () => {} };
g.location ??= { hash: "", pathname: "/" };
const { GlancePage, checks } = await import("../src/views/GlancePage");
const { QueueCard } = await import("../src/components/Queue");
const { openItems } = await import("../src/components/Incidents");

const at = (min: number) => new Date(Date.now() + min * 60e3).toISOString();
const queue = (index: Partial<Queue["index"]> = {}, embed: Partial<Queue["embed"]> = {}, auto = true): Queue => ({ auto,
  index: { months: [], since: null, running: false, next_at: null, last: { at: at(-12.5), seconds: 18.4, rc: 0 }, error: null, ...index },
  embed: { pending: 0, embedder: "m6-ane", running: false, next_at: null, last: { at: at(-11.5), seconds: 2, rc: 0, texts: 25 }, error: null, ...embed } });
const hub = (q?: Queue, over: Partial<Status> = {}, running: JobEvent[] = []) => ({
  you: "loopback", home: "/x", code: { name: "relic5", version: "1" }, hub_machine: "m6", warnings: [], queue: q,
  watermarks: { index: { at: "x", rows: 10 }, fts: { at: "x", rows: {} }, vectors: { at: "x", pending: q?.embed.pending ?? 0, tables: {} } },
  months: { total: 1, sealed: 0, open: "2026-12", list: [] }, freshness: { machines: { m5: { state: "ok" } }, fts: { at: "x", age_s: 60 } },
  store: { parts: {}, search: {}, vectors: {}, logs: 0, search_total: 0, total: 1, manifests: 0, disk: { total: 2e12, used: 1e12, free: 1e12, free_pct: 50 } },
  resources: { load: [0, 0, 0], cpus: 8 }, machines: { m5: {} }, versions: {}, rows: { text: 10 },
  jobs: { running, recent: [], last_error: null }, backup: { at: at(-1), bytes: 1, message: null, age_s: 60, host: "m5" },
  seals: { machines: {}, verify: { at: "x", checked: 3, problems: [] } }, ...over,
}) as unknown as Status;
const words = (html: string) => html.replace(/<[^>]+>/g, "|").replace(/\|+/g, "|");
const card = (s: Status) => words(renderToStaticMarkup(<QueueCard s={s} />));
const page = (s: Status) => renderToStaticMarkup(<GlancePage s={s} items={openItems(s, [], null)} error={null} at={new Date()} openHub={() => {}} search={() => {}} />);
const job = (verb: string, over: Partial<JobEvent> = {}): JobEvent => ({ job: verb + "-1", verb, state: "progress", at: at(0), ...over });
const waiting = { months: ["2026-12"], since: at(-5.5), next_at: at(43.5) };

test("waiting: since when, and when it goes on", () => {
  const s = card(hub(queue(waiting, { pending: 31 })));
  expect(s).toContain("Index|search by words|Waiting|New parts in 2026-12|, waiting 5 min|; |goes on in 43 min|Last run 12 min ago, took 18 s|");
  expect(s).toContain("Embed|search by meaning|Waiting|31 texts have no vector yet, for m6-ane; |goes on in a moment|Last run 11 min ago, took 2 s, 25 texts|");
  expect(card(hub(queue({ ...waiting, next_at: at(-3) }, { pending: 1 })))).toContain("|goes on in a moment|");
  expect(card(hub(queue({ ...waiting, months: ["2026-08", "2026-09", "2026-10", "2026-11", "2026-12"] })))).toContain("New parts in 2026-08, 2026-09, 2026-10 and 2 more");
  expect(card(hub(queue({ ...waiting, also: ["memory", "git"] })))).toContain("New parts in 2026-12, memory notes and git history|, waiting 5 min|");
  expect(card(hub(queue({ ...waiting, next_at: null, held: "it waits for memory" })))).toContain("|goes on in a moment|it waits for memory|Last run");
  expect(card(hub(queue({ since: at(-5.5), also: ["config"], next_at: at(43.5) })))).toContain("|Waiting|New settings|, waiting 5 min|; |goes on in 43 min|");
  expect(card(hub(queue({ ...waiting, since: null, last: null })))).toContain("|New parts in 2026-12; |goes on in 43 min|No run by the hub itself yet|");
});

test("running: the job's last progress line", () => {
  const s = card(hub(queue({ ...waiting, running: true }), {}, [job("push", { message: "machine m5" }), job("index", { message: "fts: text" })]));
  expect(s).toContain("|Running|fts: text|Last run 12 min ago");
  expect(s).toContain("Embed|search by meaning|Idle|Last run 11 min ago");
  expect(s).not.toContain("machine m5");
  expect(card(hub(queue({ running: true })))).toContain("|Running|started|");   // the job's line is not there yet
  expect(card(hub(queue({}, { running: true }), {}, [job("index-vectors", { message: null, done: 2, total: 3, unit: "tables" })]))).toContain("Embed|search by meaning|Running|2 of 3 tables|");
  expect(card(hub(queue({}, {}, false), {}, [job("index", { message: "by hand" })]))).toContain("|Running|by hand|");
});

test("failed: the error in the hub's words, beside what still waits", () => {
  const s = card(hub(queue({ ...waiting, next_at: at(4.5), error: "no space left on m6" }, { error: "m6-ane does not answer", last: { at: at(-1.5), seconds: 3, rc: 1 } })));
  expect(s).toContain("|Failed|New parts in 2026-12|, waiting 5 min|; |goes on in 4 min|no space left on m6|");
  expect(s).toContain("|Failed|m6-ane does not answer|Last run 90 s ago, failed after 3 s|");
});

test("nothing waits: one quiet line and no card", () => {
  const html = renderToStaticMarkup(<QueueCard s={hub(queue())} />);
  expect(words(html)).toBe("|Queue: nothing waits. Last runs: index 12 min ago (took 18 s), vectors 11 min ago (took 2 s).|");
  expect(html).not.toMatch(/<section|<h2|<li/);
  expect(card(hub(queue({ last: null }, { last: null })))).toBe("|Queue: nothing waits.|");
  expect(card(hub(queue({ last: null }, { last: null, failed: 1 })))).toBe("|Queue: nothing waits. 1 text stays without a vector: the embedder fails on it.|");
  expect(card(hub(queue(waiting, { failed: 2 })))).toContain("|Idle|2 texts stay without a vector: the embedder fails on them.|Last run 11 min ago");
});

test("turned off: nobody goes on by itself, whatever the file says", () => {
  const s = card(hub(queue(waiting, { pending: 31, next_at: at(5) }, false)));
  expect(s).toContain("the hub does not index by itself: its loop is off");
  expect(s).toContain("; it does not start by itself: |relic5 index|");
  expect(s).toContain("; it does not start by itself: |relic5 embed|");
  expect(s).not.toContain("goes on");
  expect(card(hub(queue({}, {}, false)))).toContain("The hub does not index by itself: its loop is off.");
  // it indexes, and has no embedder to call
  const half = card(hub(queue(waiting, { pending: 31, embedder: null })));
  expect(half).toContain("goes on in 43 min");
  expect(half).toContain("|relic5 embed|");
});

test("an older hub and a copy have no queue, and Home still shows", () => {
  expect(renderToStaticMarkup(<QueueCard s={hub()} />)).toBe("");
  expect(page(hub())).toContain("All in. 1 of 1 machines synced");
  expect(page(hub(queue()))).toContain("Queue: nothing waits.");
  expect(renderToStaticMarkup(<QueueCard s={hub(queue(waiting), { copy: { of: "m5", snapshot: "x", at: at(-60) } })} />)).toBe("");
});

test("the checks leave to the hub what the hub does by itself, and only that", () => {
  const three = { freshness: { machines: { m5: { state: "ok" as const } }, fts: { at: "x", age_s: 3 * 3600 } } };
  const levels = (q?: Queue, over: Partial<Status> = {}) => {
    const c = checks(hub(q, { ...three, ...over }), []), of = (k: string) => c.find(x => x.key === k)!;
    return [of("index").level, of("index").command, of("vectors").level, of("vectors").command];
  };
  const byHand = ["warning", "relic5 index --wait", "warning", "relic5 embed"], fine = ["ok", undefined, "ok", undefined];
  const p = { pending: 31 };
  expect(levels(queue(waiting, p))).toEqual(fine);
  expect(levels(queue({}, p))).toEqual(fine);
  expect(page(hub(queue(waiting, p), three))).toContain("All in.");
  expect(levels(queue(waiting, p, false))).toEqual(byHand);
  expect(levels(queue({ ...waiting, error: "x" }, { ...p, error: "y" }))).toEqual(byHand);
  expect(levels(queue({ ...waiting, since: null }, { ...p, embedder: null }))).toEqual(["ok", undefined, "warning", "relic5 embed"]);   // pushed a moment ago
  expect(levels(queue(waiting, p), { warnings: ["month 2026-12: parts newer than its manifest; it waits since x"] }).slice(0, 2)).toEqual(byHand.slice(0, 2));
  expect(levels()).toEqual(["warning", "relic5 index --wait", "ok", undefined]);   // an older hub
});

const jobs = (...e: JobEvent[]) => checks(hub(queue()), e).find(c => c.key === "jobs")!.level;

test("a machine that was called and did not come is no failure, and a call that failed is one until that machine sent", () => {
  const of = (verb: string, m: string, state: JobEvent["state"], min: number, line?: string) => job(verb, { job: verb + min, state, at: at(min), host: verb === "push" ? "m6" : m, message: `machine ${m}`, line });
  const failed = of("sync", "mba", "error", -600, "push failed: ssh: Operation timed out");
  expect(jobs(of("sync", "mba", "missed", -600, "nobody took it within 60 s"))).toBe("ok");
  expect(jobs(failed)).toBe("failed");
  expect(checks(hub(queue()), [failed]).find(c => c.key === "jobs")!.text).toContain("machine mba: push failed: ssh: Operation timed out");
  expect(jobs(failed, of("sync", "m5", "done", -60), of("push", "m5", "done", -60))).toBe("failed");
  for (const verb of ["sync", "push"]) expect(jobs(failed, of(verb, "mba", "done", -60))).toBe("ok");
  expect(jobs(of("push", "mba", "error", -600), of("sync", "mba", "done", -60))).toBe("failed");   // a push that failed needs a push
});

test("a failed index is over when the next one ran fine, also when its message names a month", () => {
  const boom = job("index", { job: "i1", state: "error", at: at(-600), host: "m6", message: 'IO Error: Could not read file "/r/parts/m5/text/2026-12/part-0.parquet"' });
  expect(jobs(boom)).toBe("failed");
  expect(jobs(boom, job("index", { job: "i2", state: "done", at: at(-60), host: "m5" }))).toBe("ok");
  const recap = (id: string, state: string, min: number, message: string) => job("recap", { job: id, state, at: at(min), message } as Partial<JobEvent>);   // a recap is about one month
  expect(jobs(recap("r1", "error", -600, "no file naming 2026-11"), recap("r2", "done", -60, "2026-10 written"))).toBe("failed");
  expect(jobs(recap("r1", "error", -600, "no file naming 2026-11"), recap("r2", "done", -60, "2026-11 written"))).toBe("ok");
});
