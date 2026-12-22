/** A snippet cut at the hub's marks (#354): [start, end) offsets of every query term, as relic_search sends them in
 *  `snippet_marks`. Returns text pieces, odd indexes being the marked ones, or null when the marks do not fit the text
 *  (the text was changed after the hub cut it), so the caller falls back to matching the query itself. */
export function cutByMarks(text: string, marks: number[][] | null | undefined): string[] | null {
  if (!marks?.length) return null;
  const out: string[] = [];
  let at = 0;
  for (const [a, b] of marks) {
    if (!(a >= at && b > a && b <= text.length)) return null;
    out.push(text.slice(at, a), text.slice(a, b));
    at = b;
  }
  out.push(text.slice(at));
  return out;
}
