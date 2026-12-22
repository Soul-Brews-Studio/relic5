/** A snippet cut at the hub's marks (#354): [start, end) offsets of every query term, as relic_search sends them in
 *  `snippet_marks`. The hub counts code points (Python), JavaScript strings count UTF-16 units, so an emoji before a
 *  mark would shift it: the offsets are converted here. Returns text pieces, odd indexes being the marked ones, or
 *  null when the marks do not fit the text (the text was changed after the hub cut it), so the caller falls back to
 *  matching the query itself. */
export function cutByMarks(text: string, marks: number[][] | null | undefined): string[] | null {
  if (!marks?.length) return null;
  const at16: number[] = [];   // code point index -> UTF-16 index
  let u = 0;
  for (const c of text) {
    at16.push(u);
    u += c.length;
  }
  at16.push(u);
  const n = at16.length - 1;
  const out: string[] = [];
  let at = 0;
  for (const [a, b] of marks) {
    if (!(a >= at && b > a && b <= n)) return null;
    out.push(text.slice(at16[at], at16[a]), text.slice(at16[a], at16[b]));
    at = b;
  }
  out.push(text.slice(at16[at]));
  return out;
}
