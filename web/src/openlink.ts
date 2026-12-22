/** One message to open over any view (#353): #...&open=<sid>&at=<n> is relic5://session/<sid>#<n>. Its own keys, so
 *  opening a message never touches the search's `session` filter, and closing it leaves the filter as it was. */
export interface OpenMsg { sid: string; seq: number }

/** The message the hash opens, or null (no `open`, or an `at` that is not a whole number). */
export function readOpen(h: URLSearchParams): OpenMsg | null {
  const sid = h.get("open") ?? "", at = h.get("at") ?? "";
  return sid && /^\d{1,9}$/.test(at) ? { sid, seq: Number(at) } : null;
}

/** Put the open message in the hash, or take it out; every other key stays. */
export function writeOpen(h: URLSearchParams, open: OpenMsg | null): URLSearchParams {
  h.delete("open"); h.delete("at");
  if (open) { h.set("open", open.sid); h.set("at", String(open.seq)); }
  return h;
}

/** The seq a link really opened at (#372): the message the hub answered with, which is the nearest real one when the
 *  link named a seq that is not a message (past the session's end). Without a seq in the answer, the one asked for. */
export function landed(asked: number, target: { seq?: number | null }): number {
  return typeof target.seq === "number" && Number.isInteger(target.seq) && target.seq >= 0 ? target.seq : asked;
}
