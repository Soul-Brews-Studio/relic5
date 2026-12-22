import { expect, test } from "bun:test";
import { cleanWithMarks, cutByMarks } from "../src/marks";

test("pieces alternate plain and marked", () => {
  expect(cutByMarks("deploy the hub on white", [[11, 14], [18, 23]])).toEqual(["deploy the ", "hub", " on ", "white", ""]);
});

test("no marks, or marks that do not fit the text, give null", () => {
  expect(cutByMarks("abc", [])).toBeNull();
  expect(cutByMarks("abc", undefined)).toBeNull();
  expect(cutByMarks("abc", [[2, 9]])).toBeNull();
  expect(cutByMarks("abcdef", [[3, 5], [1, 2]])).toBeNull();
});

test("offsets are code points: an emoji before a mark does not shift it", () => {
  expect(cutByMarks("🎉🎉 deploy the parquet file", [[14, 21]])).toEqual(["🎉🎉 deploy the ", "parquet", " file"]);
});

test("marks survive a cleaner that strips backticks and bold", () => {
  const strip = (t: string) => t.replace(/\*\*|`+/g, "");
  const r = cleanWithMarks("run `just web` now and **ship** it", [[5, 9], [10, 13], [25, 29]], strip);
  expect(r.text).toBe("run just web now and ship it");
  expect(r.marks!.map(([a, b]) => Array.from(r.text).slice(a, b).join(""))).toEqual(["just", "web", "ship"]);
});

test("no marks gives the cleaned text and null", () => {
  expect(cleanWithMarks("a `b`", undefined, t => t.replace(/`/g, ""))).toEqual({ text: "a b", marks: null });
});
