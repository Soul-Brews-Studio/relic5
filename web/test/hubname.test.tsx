// #509: every page says which hub it shows, in the header, the menu on the left, the drawer and the title of the tab.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { Status } from "../src/types";

const g = globalThis as unknown as Record<string, unknown>;
g.document ??= { querySelector: () => null };
g.localStorage ??= { getItem: () => null, setItem: () => {} };
g.location ??= { hash: "", pathname: "/" };
const { hubName, NavDrawer, Sidebar, TopNav } = await import("../src/components/Shell");

const words = (html: string) => html.replace(/<[^>]+>/g, "|").replace(/\|+/g, "|");
const no = () => {}, props = { view: "home" as const, go: no, state: "ok" as const, foot: "", theme: "dark" as const, setTheme: no, onPalette: no, onLayout: no, onDrawer: no };
const top = (name?: string, version?: string) => words(renderToStaticMarkup(<TopNav {...props} name={name} version={version} />));
const side = (name?: string) => words(renderToStaticMarkup(<Sidebar {...props} name={name} />));
const drawer = (name?: string) => words(renderToStaticMarkup(<NavDrawer {...props} open={false} onClose={no} name={name} />));

test("its name: the machine it runs on; a copy says whose", () => {
  const of = (s: Partial<Status>) => hubName(s as Status);
  expect([hubName(null), of({}), of({ hub_machine: "m6" })]).toEqual([undefined, undefined, "hub m6"]);
  expect(of({ hub_machine: "m5", copy: { of: "white", snapshot: "2026-12-25", at: "x" } })).toBe("copy of white");
});

test("it stands in the header, the menu on the left and the drawer", () => {
  expect(top("hub m6", "26.12.26-alpha.104")).toContain("|relic5|hub |m6| · 26.12.26-alpha.104|");
  expect(side("hub m6")).toContain("|relic5|hub |m6|");
  expect(side("copy of white")).toContain("|relic5|copy of |white|");
  expect(drawer("hub m6")).toContain("|relic5|hub |m6|");
});

test("before the hub has answered, and with an older one that does not say its name", () => {
  expect(top()).toContain("|relic5|Home|");
  expect(top(undefined, "26.10.1")).toContain("|relic5|hub| · 26.10.1|");
  expect([side(), drawer()].every(x => x.includes("|relic5|hub|"))).toBe(true);
});

test("the links share a row that hides what has no room; More and the buttons stand outside it", () => {
  const html = renderToStaticMarkup(<TopNav {...props} name="hub m6" version="1" />);
  const row = html.match(/<div class="[^"]*flex-wrap[^"]*overflow-hidden[^"]*">(.*?)<\/div>/)![1];
  expect(words(row)).toBe("|Home|Search|Live|Sessions|Hours|Knowledge|Oracles|Map|");
});
