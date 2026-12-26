// Which failures somebody has closed in the corner of the page, by the name of each, in all tabs of this browser. A failure opens the
// card by itself once. Until #498 the whole list was remembered as one text: a closed failure opened the card again when another one went
// away, and one that was repaired and failed anew weeks later never did.

/** 0: it fails, as far as anybody knows. Else since when it is fine. */
export type Closed = Record<string, number>;

const KEY = "relic5-incidents", HOUR = 3600e3;

export function read(): Closed {
  try {
    const c = JSON.parse(localStorage.getItem(KEY) ?? "");
    return c && typeof c === "object" && !Array.isArray(c) ? c : {};
  } catch { return {}; }   // nothing yet, or the text of an older page
}

export const write = (c: Closed) => localStorage.setItem(KEY, JSON.stringify(c));

/** What is still remembered after a new reading of the hub. What was fine for an hour is forgotten, so its next failure is news; sooner it
 *  is not, for a disk around its limit goes back and forth. `whole`: the reading knows everything that can fail. Without the job log, or
 *  while the hub is away, a failure that is not in it may still be there. */
export function settle(c: Closed, failing: string[], whole: boolean, now = Date.now()): Closed {
  const out: Closed = {};
  for (const [name, fine] of Object.entries(c)) {
    const fails = failing.includes(name);
    if (fine && now - fine >= HOUR && (fails || whole)) continue;
    out[name] = fails ? 0 : fine || (whole ? now : 0);
  }
  return out;
}
