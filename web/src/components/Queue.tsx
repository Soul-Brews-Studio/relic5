import type { ReactNode } from "react";
import { ago, bkk, num, secs } from "../format";
import type { JobEvent, QueueLane, Status } from "../types";
import { cx } from "./ui";

/** What the hub still has to do by itself (/api/status `queue`, #447): the parts that no index has seen, and the texts without
 *  a vector. A card while something waits, runs or failed; one quiet line when nothing does. */

// the job lines of each lane; a run by hand is one too
const VERBS = { index: ["index"], embed: ["embed", "index-vectors"] };

// what waits beside the months (`also`), in a reader's words
const NOTES: Record<string, string> = { memory: "memory notes", config: "settings", git: "git history", discord: "Discord messages", vault: "vault notes" };

const Cmd = ({ children }: { children: ReactNode }) => <code className="rounded-md bg-deep px-1.5 py-0.5 font-mono text-xs whitespace-nowrap text-soft">{children}</code>;

const took = (l: NonNullable<QueueLane["last"]>) => `${l.rc ? "failed after" : "took"} ${secs(l.seconds)}`;

/** The job's last progress line: its words, else its count. */
const progress = (j: JobEvent | undefined) => j?.message || (j?.done != null ? `${num(j.done)}${j.total != null ? ` of ${num(j.total)}` : ""} ${j.unit ?? ""}`.trim() : "started");

/** When a lane that waits goes on. The time in the file is of a loop that ran: without one nobody keeps it. */
function goesOn(next: string | null): string {
  const s = next ? (Date.parse(next) - Date.now()) / 1000 : 0;
  return s > 0 ? `goes on in ${secs(s)}` : "goes on in a moment";   // no time = at once
}

function Row({ name, what, lane, job, waits, on, byHand, note }: {
  name: string; what: string; lane: QueueLane; job?: JobEvent; waits: ReactNode; on: boolean; byHand: string; note?: string;
}) {
  const running = lane.running || !!job;
  const [word, color, dot] = running ? ["Running", "text-accent", "bg-accent"] : lane.error ? ["Failed", "text-danger", "bg-danger"] :
    !waits ? ["Idle", "text-muted", "bg-ok"] : on ? ["Waiting", "text-soft", "bg-muted"] : ["Waiting", "text-warning", "bg-warning"];   // its turn comes: no problem
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-1 border-t border-line py-3 md:grid-cols-[13rem_6rem_minmax(0,1fr)]">
      <span className="text-sm font-semibold text-text">{name}<span className="ml-2 text-xs font-normal text-muted">{what}</span></span>
      <span className={cx("text-sm font-semibold", color)}><i className={cx("mr-2 inline-block size-2 rounded-full align-[1px]", dot)} />{word}</span>
      <div className="col-span-2 min-w-0 text-sm text-soft md:col-span-1">
        {running ? <p className="m-0 truncate font-mono text-xs leading-[21px]" title={progress(job)}>{progress(job)}</p> :
          waits && <p className="m-0">{waits}; {on ? <span title={lane.next_at ? bkk(lane.next_at) : undefined}>{goesOn(lane.next_at)}</span> : <>it does not start by itself: <Cmd>{byHand}</Cmd></>}</p>}
        {!running && waits && lane.held && <p className="m-0">{lane.held}</p>}
        {lane.error && <p className="m-0 [overflow-wrap:anywhere] text-danger">{lane.error}</p>}
        {note && <p className="m-0">{note}</p>}
        <p className="m-0 text-xs text-muted" title={lane.last ? bkk(lane.last.at) : undefined}>
          {lane.last ? `Last run ${ago(lane.last.at)}, ${took(lane.last)}${lane.last.texts != null ? `, ${num(lane.last.texts)} texts` : ""}` : "No run by the hub itself yet"}</p>
      </div>
    </li>
  );
}

export function QueueCard({ s }: { s: Status }) {
  const q = s.queue;
  if (!q || s.copy) return null;   // an older hub does not say; to a copy nothing comes
  const job = (verbs: string[]) => s.jobs.running.find(j => verbs.includes(j.verb));
  const index = job(VERBS.index), embed = job(VERBS.embed), months = q.index.months, pending = q.embed.pending ?? 0;
  const parts = [...months.slice(0, 3), ...(months.length > 3 ? [`${months.length - 3} more`] : []), ...(q.index.also ?? []).map(k => NOTES[k] ?? k)];
  const busy = [q.index, q.embed].some(l => l.running || l.error) || index || embed || parts.length || pending;
  const failed = q.embed.failed ? `${num(q.embed.failed)} ${q.embed.failed === 1 ? "text stays" : "texts stay"} without a vector: the embedder fails on ${q.embed.failed === 1 ? "it" : "them"}.` : "";
  if (!busy) {
    const last = ([["index", q.index.last], ["vectors", q.embed.last]] as const).flatMap(([k, l]) => l ? [`${k} ${ago(l.at)} (${took(l)})`] : []).join(", ");
    return <p className="m-0 mt-4 text-sm text-muted">Queue: nothing waits.{last && ` Last runs: ${last}.`}{failed && ` ${failed}`}{!q.auto && " The hub does not index by itself: its loop is off."}</p>;
  }
  const named = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0];
  return (
    <section aria-labelledby="queue-title" className="mt-6 rounded-2xl border border-line bg-panel px-6 pt-5 pb-2">
      <div className="mb-4 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h2 id="queue-title" className="m-0 text-base font-bold text-text">Queue</h2>
        <span className="text-sm text-muted">{q.auto ? "what the hub still does by itself" : "the hub does not index by itself: its loop is off"}</span>
      </div>
      <ul className="m-0 list-none p-0">
        <Row name="Index" what="search by words" lane={q.index} job={index} on={q.auto} byHand="relic5 index"
          waits={parts.length > 0 && <>New {months.length ? "parts in " : ""}{named}{q.index.since && <span title={bkk(q.index.since)}>, waiting {secs((Date.now() - Date.parse(q.index.since)) / 1000)}</span>}</>} />
        <Row name="Embed" what="search by meaning" lane={q.embed} job={embed} byHand="relic5 embed" note={failed}
          // a hub that indexes by itself need not embed by itself: without an embedder it only does when it says so
          on={q.auto && !!(q.embed.embedder || q.embed.next_at || q.embed.error)}
          waits={pending > 0 && <>{num(pending)} {pending === 1 ? "text has" : "texts have"} no vector yet{q.embed.embedder && `, for ${q.embed.embedder}`}</>} />
      </ul>
    </section>
  );
}
