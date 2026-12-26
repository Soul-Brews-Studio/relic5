// #516: an update takes the files of the old build away. A page that is still open waits for its reload, and does not break before it.
import { expect, test } from "bun:test";
import { readdirSync, readFileSync } from "node:fs";
import { partOf } from "../src/later";

const src = new URL("../src/", import.meta.url).pathname;
const within = <T,>(p: Promise<T>) => Promise.race([p, new Promise<string>(r => setTimeout(r, 25, "still waiting"))]);

test("a file that is there gives its part, by name or as the default", async () => {
  const View = () => null;
  expect(await within(partOf(async () => ({ View, other: 1 }), "View"))).toEqual({ default: View });
  expect(await within(partOf(async () => ({ default: View }), "default"))).toEqual({ default: View });
});

test("a file that is gone: it waits, for the page is about to be loaded anew", async () => {
  expect(await within(partOf(async () => undefined as { View: () => null } | undefined, "View"))).toBe("still waiting");
});

test("an error in the file itself stays an error", async () => {
  expect(partOf(async () => { throw new TypeError("broken"); }, "x" as never)).rejects.toThrow("broken");
});

test("every part of the page that is loaded later goes that way", () => {
  const bare = readdirSync(src, { recursive: true, encoding: "utf8" }).filter(f => /\.tsx?$/.test(f) && f !== "later.ts")
    .filter(f => /\blazy\(/.test(readFileSync(src + f, "utf8")));
  expect(bare).toEqual([]);
});
