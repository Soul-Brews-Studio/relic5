// #353: center() scrolls the marked message to the middle of its own scroll box, never the page, and waits for a
// box that has no size yet (a drawer about to open). No DOM here: plain objects stand in for the elements.
import { afterAll, afterEach, expect, test } from "bun:test";
import { center } from "../src/center";

type Fake = { parentElement: Fake | null; id: string; overflowY: string; scrollTop: number; clientHeight: number; top: number; height: number;
  getBoundingClientRect(): { top: number; height: number } };
const fake = (o: Partial<Fake>): Fake => {
  const f = { parentElement: null, id: "", overflowY: "visible", scrollTop: 0, clientHeight: 0, top: 0, height: 0, ...o } as Fake;
  f.getBoundingClientRect = () => ({ top: f.top, height: f.height });
  return f;
};
const g = globalThis as unknown as Record<string, unknown>;
const saved = { getComputedStyle: g.getComputedStyle, ResizeObserver: g.ResizeObserver };
g.getComputedStyle = (e: Fake) => ({ overflowY: e.overflowY });
afterEach(() => { delete g.ResizeObserver; });
afterAll(() => { Object.assign(g, saved); });

test("the message lands in the middle of the box that scrolls it", () => {
  const box = fake({ overflowY: "auto", top: 100, height: 800, clientHeight: 800 });
  const wrap = fake({ parentElement: box });
  const msg = fake({ parentElement: wrap, top: 1500, height: 200 });
  center(msg as unknown as HTMLElement);
  // 1500 - 100 - (800 - 200) / 2 = 1100: the message's top is then 300 px into an 800 px box, 200 px tall
  expect(box.scrollTop).toBe(1100);
});

test("the page itself (#main) is never scrolled", () => {
  const main = fake({ id: "main", overflowY: "auto", top: 0, height: 900, clientHeight: 900 });
  const msg = fake({ parentElement: main, top: 2000, height: 100 });
  center(msg as unknown as HTMLElement);
  expect(main.scrollTop).toBe(0);
});

test("a box with no size yet waits for one, then scrolls once", () => {
  let fire = () => {}, observed = 0, stopped = 0;
  g.ResizeObserver = class { constructor(cb: () => void) { fire = cb; } observe() { observed++; } disconnect() { stopped++; } };
  const box = fake({ overflowY: "scroll", top: 0, height: 0, clientHeight: 0 });
  const msg = fake({ parentElement: box, top: 900, height: 100 });
  center(msg as unknown as HTMLElement);
  expect(observed).toBe(1);
  expect(box.scrollTop).toBe(0);
  Object.assign(box, { height: 600, clientHeight: 600 });
  fire();
  expect(box.scrollTop).toBe(650);   // 900 - 0 - (600 - 100) / 2
  expect(stopped).toBe(1);
});
