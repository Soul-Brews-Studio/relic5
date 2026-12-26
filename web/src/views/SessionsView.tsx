import { useState } from "react";
import { useDebounced, usePoll } from "../api";
import { ago, bkk, num, repoColor, shortRepo } from "../format";
import { Chip, inputCls, Loading, MachinePick, PageHead, Seg, State } from "../components/ui";
import { group, sessionsPath, type SessionGroup, type SessionRow } from "../sessionsTree";

export type OpenSession = (sid: string, name: string, repo: string) => void;
const label = (r: SessionRow) => r.name || (r.uuid ?? "").slice(0, 8);

/** One row; a click or Enter opens the reader (the same drawer as the Map and the palette). */
function Row({ r, open, child }: { r: SessionRow; open: OpenSession; child?: boolean }) {
  const go = () => r.uuid && open(r.uuid, label(r), shortRepo(r.repo));
  return (
      <button type="button" onClick={go} disabled={!r.uuid} data-sid={r.uuid ?? ""}
        className={`flex min-h-11 w-full items-baseline gap-3 rounded-lg px-3 py-2 text-left hover:bg-raised ${child ? "text-soft" : ""}`}>
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-text">{label(r)}</span>
        {r.source && <Chip tone={r.source === "codex" ? "warn" : "dim"}>{r.source}</Chip>}
        <span className="w-14 flex-none text-right text-xs text-muted tabular-nums">{num(r.events)}</span>
        <time className="w-28 flex-none text-right text-xs text-muted" title={bkk(r.endedAt)}>{ago(r.endedAt)}</time>
      </button>
  );
}

export function GroupCard({ g, open }: { g: SessionGroup; open: OpenSession }) {
  return (
    <section className="mb-4 rounded-xl border border-line bg-panel p-2" aria-label={`${g.repo} on ${g.machine}`}>
      <h3 className="m-0 flex items-baseline gap-2 px-3 py-2 text-sm">
        <span className="size-2 flex-none rounded-full" style={{ background: repoColor(g.repo) }} />
        <b>{g.repo}</b><Chip>{g.machine || "unknown machine"}</Chip>
        <span className="ml-auto text-xs font-normal text-muted">{g.sessions.length} session{g.sessions.length === 1 ? "" : "s"}</span>
      </h3>
      <ul className="m-0 list-none p-0">
        {g.sessions.map(s => (
          <li key={s.uuid ?? label(s)}>
            <Row r={s} open={open} />
            {!!s.subagents?.length && (
              <ul className="m-0 mb-1 ml-5 list-none border-l border-line pl-2" aria-label={`sub-agents of ${label(s)}`}>
                {s.subagents.map(k => <li key={k.uuid ?? label(k)}><Row r={k} open={open} child /></li>)}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Sessions of automatic checks stay out of the list until asked for (#559): how many, and the way to them and back. */
export function AutomaticLine({ hidden, shown, toggle }: { hidden: number; shown: boolean; toggle: () => void }) {
  if (!hidden && !shown) return null;
  return (
    <p className="mb-4 text-xs text-muted">
      {shown ? "automatic checks are in the list" : `${num(hidden)} automatic check${hidden === 1 ? "" : "s"} hidden`} ·{" "}
      <button type="button" onClick={toggle} className="min-h-6 cursor-pointer underline hover:text-text">{shown ? "hide" : "show"}</button>
    </p>
  );
}

export function SessionsView({ machine, machines, setMachine, open }: { machine: string; machines: string[]; setMachine: (m: string) => void; open: OpenSession }) {
  const [engine, setEngine] = useState("");
  const [repo, setRepo] = useState("");
  const [automatic, setAutomatic] = useState(false);
  const q = useDebounced(repo.trim());   // one request per pause in typing, not one per key
  const r = usePoll<{ total: number; sessions: SessionRow[]; hidden?: { sessions: number } }>(sessionsPath({ engine, machine, repo: q, automatic }), 60000);
  const groups = group(r.data?.sessions ?? [], shortRepo);
  return (
    <>
      <PageHead title="Sessions" sub="Recent sessions per repo and machine. A sub-agent sits under the session that spawned it; a row opens the reader." />
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <Seg label="Engine" value={engine} onChange={setEngine} options={[{ value: "", label: "all engines" }, { value: "claude", label: "claude" }, { value: "codex", label: "codex" }]} />
        <MachinePick machine={machine} machines={machines} onChange={setMachine} />
        <input className={inputCls} value={repo} onChange={e => setRepo(e.target.value)} placeholder="repo, e.g. relic5" aria-label="Repo" />
      </div>
      {r.error && <State error>{r.error}</State>}
      {!r.data && !r.error && <Loading label="Reading the sessions" />}
      {r.data && <AutomaticLine hidden={r.data.hidden?.sessions ?? 0} shown={automatic} toggle={() => setAutomatic(v => !v)} />}
      {r.data && !groups.length && <State>no sessions match these filters</State>}
      {groups.map(g => <GroupCard key={g.key} g={g} open={open} />)}
      {r.data && r.data.total > r.data.sessions.length && <State>the newest {r.data.sessions.length} of {num(r.data.total)} sessions · narrow with a filter for the rest</State>}
    </>
  );
}
