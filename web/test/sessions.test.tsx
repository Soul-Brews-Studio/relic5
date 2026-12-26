// #355: the Sessions view groups per repo and machine, nests sub-agents under their parent, and asks for its filters.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { group, nest, sessionsPath, type SessionRow } from "../src/sessionsTree";

(globalThis as unknown as { document?: unknown }).document ??= { querySelector: () => null };
const { AutomaticLine, GroupCard } = await import("../src/views/SessionsView");
const short = (r?: string | null) => (r ?? "").replace(/^-x-/, "") || "(no repo)";
const s = (uuid: string, o: Partial<SessionRow> = {}): SessionRow => ({ uuid, name: uuid, repo: "-x-relic5", home: "m5", source: "claude", endedAt: "2026-12-21T10:00:00Z", events: 3, ...o });

test("groups per repo and machine, newest group first, newest session first", () => {
  const g = group([s("a", { endedAt: "2026-12-20T10:00:00Z" }), s("b", { home: "white", endedAt: "2026-12-21T10:00:00Z" }), s("c", { endedAt: "2026-12-19T10:00:00Z" })], short);
  expect(g.map(x => `${x.repo}@${x.machine}`)).toEqual(["relic5@white", "relic5@m5"]);
  expect(g[1].sessions.map(x => x.uuid)).toEqual(["a", "c"]);
});

test("a flat sub-agent row nests under its parent; an orphan stays top-level", () => {
  const n = nest([s("p"), s("k", { parent: "p" }), s("o", { parent: "gone" })]);
  expect(n.map(x => x.uuid)).toEqual(["p", "o"]);
  expect(n[0].subagents?.map(x => x.uuid)).toEqual(["k"]);
});

test("the rendered group shows the sub-agent inside its parent's list and every row opens the reader", () => {
  const [g] = group([s("p", { subagents: [s("k", { parent: "p", name: "explorer" })] })], short);
  const html = renderToStaticMarkup(<GroupCard g={g} open={() => {}} />);
  expect(html).toContain('aria-label="sub-agents of p"');
  expect(html.indexOf('data-sid="p"')).toBeLessThan(html.indexOf('data-sid="k"'));
  expect(html.indexOf('aria-label="sub-agents of p"')).toBeLessThan(html.indexOf('data-sid="k"'));
  expect(html).toContain("relic5");
});

test("only the set filters go to the hub", () => {
  expect(sessionsPath({ engine: "", machine: "", repo: "" })).toBe("/api/sessions?limit=300&with_children=1");
  expect(sessionsPath({ engine: "codex", machine: "m5", repo: " relic5 " })).toBe("/api/sessions?limit=300&with_children=1&engine=codex&machine=m5&repo=relic5");
});

test("the list is valid: li is the direct child of ul, sub-agent list inside its parent's li", () => {
  const [g] = group([s("p", { subagents: [s("k", { parent: "p" })] })], short);
  const html = renderToStaticMarkup(<GroupCard g={g} open={() => {}} />);
  expect(html).not.toContain("<div>");
  expect(html).toMatch(/<li><button[^>]*data-sid="p"[\s\S]*<ul[^>]*sub-agents of p[^>]*><li><button[^>]*data-sid="k"/);
});

test("polls of one path overlap and still apply; a stopped poller (path change) drops late answers", async () => {
  const { makePoller } = await import("../src/latest");
  const slow = (ms: number, fail = false) => () => new Promise<string>((res, rej) => setTimeout(() => (fail ? rej(new Error("down")) : res("ok")), ms));
  const seen: string[] = [];
  const down = makePoller(slow(30, true), "/x", d => seen.push("data"), e => seen.push(e.message));
  down.load(); await new Promise(r => setTimeout(r, 10)); down.load(); await new Promise(r => setTimeout(r, 10)); down.load();
  await new Promise(r => setTimeout(r, 60));
  expect(seen).toEqual(["down", "down", "down"]);   // the error lands although a newer poll started meanwhile
  const old = makePoller(slow(20), "/old", d => seen.push("old"), () => {});
  old.load(); old.stop();
  await new Promise(r => setTimeout(r, 50));
  expect(seen).not.toContain("old");
});

test("typing is passed on once, after it stood still", async () => {
  const { settle } = await import("../src/latest");
  const seen: string[] = [], d = settle<string>(v => seen.push(v), 20);
  for (const v of ["r", "re", "rel"]) d.push(v);
  expect(seen).toEqual([]);
  await new Promise(r => setTimeout(r, 60));
  expect(seen).toEqual(["rel"]);
  d.push("x"); d.cancel();
  await new Promise(r => setTimeout(r, 60));
  expect(seen).toEqual(["rel"]);
});

test("automatic checks: a line only when some are hidden or shown, and the hub is asked for them only then (#559)", () => {
  const line = (hidden: number, shown: boolean) => renderToStaticMarkup(<AutomaticLine hidden={hidden} shown={shown} toggle={() => {}} />);
  expect(line(0, false)).toBe("");
  expect(line(54, false)).toContain("54 automatic checks hidden");
  expect(line(1, false)).toContain("1 automatic check hidden");
  expect(line(0, true)).toContain(">hide</button>");
  expect(sessionsPath({ engine: "", machine: "", repo: "", automatic: true })).toBe("/api/sessions?limit=300&with_children=1&automatic=1");
});
