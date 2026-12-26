// When a failure in the job log is over, and what to read about a job: one rule for Home and the Jobs page. The menu bar app has
// the same one (tray/Sources/AmmiCore/Needs.swift).
import type { JobEvent } from "./types";

// these work on the whole hub, not on one machine's data or on one month: a clean run on any host makes an earlier failure good
// (2026-11-13: white's gb300 embed failed, m5's ANE then embedded everything; the card stayed red), also one whose message names a
// month, for that is only in the path of the file that the index could not read
const HUBWIDE = new Set(["embed", "index", "index-vectors", "backup"]);

/** What a job is about: the month that its message names (a recap's "written" never repeats its "no file naming …"), else its
 *  machine ("machine m5", in a push and in a sync), else its host. */
const subject = (e: JobEvent) => HUBWIDE.has(e.verb) ? "" :
  e.message?.match(/\b\d{4}-\d{2}\b(?!-\d)/)?.[0] ?? e.message?.match(/^machine (\S+)/)?.[1] ?? e.host ?? "";

/** The job in words that stay the same when it fails again: "index", "push mba". */
export const about = (e: JobEvent) => [e.verb, subject(e)].filter(Boolean).join(" ");

/** Whether the same thing ran fine after this failure. A sync is an import on its machine, so a push of that machine counts too. */
export const over = (f: JobEvent, evs: JobEvent[]) => evs.some(e => e.state === "done" && Date.parse(e.at) > Date.parse(f.at) &&
  subject(e) === subject(f) && (e.verb === f.verb || (f.verb === "sync" && e.verb === "push")));

/** What it was about, and how it ended where the job says that. */
export const said = (e: JobEvent) => [e.message, e.line].filter(Boolean).join(": ");
