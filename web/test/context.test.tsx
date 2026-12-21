// #353: the reader marks the target message (aria-current) and shows every message's #seq.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { ShowResult } from "../src/types";

// report.ts reads the page's script tag when it loads; no page here, so a document with none
(globalThis as unknown as { document?: unknown }).document ??= { querySelector: () => null };
const { Context } = await import("../src/views/SearchView");

const msg = (seq: number, role = "user") =>
  ({ ts: `2026-12-21T10:0${seq}:00Z`, role, text: `message ${seq}`, machines: ["m5"], seq, seq_link: `relic5://session/s1#${seq}` });

test("the target is marked and every message shows its seq", () => {
  const r: ShowResult = { before: [msg(1), msg(2, "assistant")], target: msg(3), after: [msg(4, "assistant")], link: "relic5://2026-12/x", seq_link: "relic5://session/s1#3" };
  const html = renderToStaticMarkup(<Context r={r} q="" />);
  const marked = [...html.matchAll(/<div[^>]*aria-current="true"[^>]*>/g)];
  expect(marked.length).toBe(1);
  expect(marked[0][0]).toContain('data-seq="3"');
  for (const n of [1, 2, 3, 4]) expect(html).toContain(`>#${n}</span>`);
  expect(html.indexOf("message 2")).toBeLessThan(html.indexOf("message 3"));
});

test("a message with no seq (a tool row) shows none", () => {
  const r: ShowResult = { before: [], target: { ts: "2026-12-21T10:00:00Z", role: "assistant", text: "a tool call", seq: null }, after: [], link: "relic5://2026-12/y" };
  const html = renderToStaticMarkup(<Context r={r} q="" />);
  expect(html).toContain('aria-current="true"');
  expect(html).not.toMatch(/>#\d+<\/span>/);
});
