import { expect, test } from "bun:test";
import { cutByMarks } from "../src/marks";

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
