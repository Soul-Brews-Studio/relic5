// #353: the hash that opens one message (#...&open=<sid>&at=<n>) is read and written apart from the search's filters.
import { expect, test } from "bun:test";
import { landed, readOpen, writeOpen } from "../src/openlink";

test("reads the session and the seq", () => {
  expect(readOpen(new URLSearchParams("tab=search&open=sess-1&at=25"))).toEqual({ sid: "sess-1", seq: 25 });
  expect(readOpen(new URLSearchParams("tab=map&open=sess-1&at=0"))).toEqual({ sid: "sess-1", seq: 0 });
});

test("no open message without a whole-number seq", () => {
  for (const h of ["tab=search", "open=sess-1", "at=3", "open=&at=3", "open=s&at=-1", "open=s&at=1.5", "open=s&at=x"])
    expect(readOpen(new URLSearchParams(h))).toBeNull();
});

test("the search's session filter is not an open message, and stays when one is opened or closed", () => {
  expect(readOpen(new URLSearchParams("tab=search&session=abcd&seq=3"))).toBeNull();
  const h = new URLSearchParams("tab=search&q=deploy&session=abcd");
  writeOpen(h, { sid: "sess-2", seq: 7 });
  expect(h.get("session")).toBe("abcd");
  expect(readOpen(h)).toEqual({ sid: "sess-2", seq: 7 });
  writeOpen(h, null);
  expect(h.toString()).toBe("tab=search&q=deploy&session=abcd");
});

test("a link that names a seq past the end opens at the nearest real message (#372)", () => {
  expect(landed(99, { seq: 41 })).toBe(41);
  expect(landed(5, { seq: 5 })).toBe(5);
  expect(landed(0, { seq: 0 })).toBe(0);
  for (const t of [{}, { seq: null }, { seq: -1 }, { seq: 1.5 }]) expect(landed(7, t)).toBe(7);
});
