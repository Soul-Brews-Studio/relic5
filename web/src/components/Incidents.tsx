// What is open at the hub: failing and late checks (the same checks as Home's), the hub's own notes that no check already
// says, a failed poll. Each one with its severity and the command that fixes it. A badge in the corner of every page counts
// them in their colour and stays closed until somebody clicks it (Nat, 2026-12-26: "make warning back to color, collapse by
// default and can click"). Only what FAILED opens the card by itself, once: the warnings did too (2026-10-25), covered what
// was being read for things nobody had to do, and came back whenever the load in one of them changed (Nat, 2026-12-25: "the
// right yellow very annoying"). It sits bottom-right, above the phone's tab bar.
import { useEffect, useMemo, useRef, useState } from "react";
import { usePoll } from "../api";
import { read, settle, write, type Closed } from "../closed";
import { bkk, copyText } from "../format";
import { checks, isNote, rank, untold } from "../views/GlancePage";
import type { JobEvent, Status } from "../types";
import type { Level } from "./HealthCard";
import { Alert, Chevron, Close, Cross } from "./Icons";
import type { HubState } from "./Shell";
import { allIn, apart, unclear } from "./sync";
import { cx } from "./ui";

export interface Incident { key: string; title: string; level: Level; text: string; command?: string; what?: string[]; note?: boolean }

/** What an incident is called when somebody closes it: two failed jobs are two things, though one check tells of both. */
export const names = (i: Incident) => i.what?.length ? i.what.map(w => `${i.key} ${w}`) : [i.key];

/** The open incidents, each once: a poll without an answer, the failing and late checks, then the hub's warnings that none of
 *  them says. Of a copy only its index and its disk count: its other checks speak of the live hub. */
export function openItems(s: Status | null, evs: JobEvent[], error: string | null): Incident[] {
  const out: Incident[] = [];
  if (error) out.push(error.startsWith("signed out") ? { key: "signed out", title: "You are signed out", level: "failed", text: error } :
    { key: "poll", title: "The hub did not answer", level: "failed", text: error });
  if (!s) return out;
  const bad = checks(s, evs).filter(c => (c.level === "failed" || c.level === "warning") && (!s.copy || c.key === "index" || c.key === "disk"))
    .sort((a, b) => rank[a.level] - rank[b.level]);
  for (const c of bad) out.push({ key: c.key, title: c.title, level: c.level, text: c.text, command: c.command, what: c.what });
  for (const w of untold(s.warnings, bad)) out.push({ key: "w:" + w, title: isNote(w) ? "The hub noticed" : "The hub warns", level: "warning", text: w, note: isNote(w) });
  return out;
}

/** The one list that Home's sentence, the shell, the floating card and the Incidents page read; `whole` when the hub has told all that is in it. */
export function useIncidents(s: Status | null, error: string | null): { items: Incident[]; whole: boolean } {
  const log = usePoll<JobEvent[]>("/api/log?n=300", 30000);
  return useMemo(() => ({ items: openItems(s, log.data ?? [], error), whole: !!s && !!log.data && !error }), [s, error, log.data]);
}

/** What the shell says of the hub on every page: its dot, `short` in the phone's top bar, `long` in the menus. From the open
 *  incidents, not from the hub's warnings: a late machine or an old index is no warning, and the shell said "All in". */
export function shellWords(s: Status | null, error: string | null, items: Incident[]): { state: HubState; short: string; long: string } {
  if (error) return { state: "failed", short: "Hub unreachable", long: "The hub did not answer." };
  if (!s) return { state: "unknown", short: "Reading", long: "Reading the hub…" };
  const n = items.filter(i => !i.note).length, copy = s.copy ? `A copy of ${s.copy.of}'s hub, as of ${bkk(s.copy.at)}.` : "";
  if (n) return { state: items.some(i => i.level === "failed") ? "failed" : "warning", short: `${n} need${n === 1 ? "s" : ""} you`,
    long: `${n} ${n === 1 ? "thing needs" : "things need"} you, see Home.${copy && " " + copy}` };
  if (copy) return { state: "ok", short: "A copy", long: copy };
  const all = Object.entries(s.freshness.machines).filter(([m]) => !m.endsWith("-import")).map(([, f]) => f), but = apart(all);
  const lost = all.filter(unclear).length;   // no all-clear for a machine nobody can judge
  return { state: lost ? "unknown" : "ok", short: lost ? `${lost} unknown` : allIn(all), long: but ? `${allIn(all)} (${but}).` : all.length ? "Every machine is in." : "Nothing needs you." };
}

/** One incident: its severity dot, title, the whole text (the card clamps it to three lines), the fixing command. */
export function IncidentRow({ i, full }: { i: Incident; full?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <li className={cx("flex gap-3 border-b border-line last:border-b-0", full ? "px-5 py-4" : "px-4 py-3")}>
      <span className={cx("mt-1.5 size-2.5 flex-none rounded-full", i.level === "failed" ? "bg-danger" : "bg-warning")} role="img" aria-label={i.level === "failed" ? "failed" : "warning"} />
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-text">{i.title}</div>
        <p className={cx("m-0 mt-0.5 text-sm break-words text-soft", !full && "line-clamp-3")} title={full ? undefined : i.text}>{i.text}</p>
        {i.command && (
          <button type="button" onClick={() => { copyText(i.command!); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
            className="mt-2 flex w-full min-w-0 items-center gap-2 rounded-lg bg-deep px-2.5 py-2 text-left font-mono text-xs text-soft hover:text-text" title="Copy the command">
            <span className="text-faint">$</span><span className={cx("min-w-0 flex-1", full ? "break-all" : "truncate")}>{i.command}</span>
            <span className="flex-none font-sans font-semibold text-accent">{copied ? "copied" : "copy"}</span>
          </button>
        )}
      </div>
    </li>
  );
}

/** How many warnings there are, in the same words wherever they are named: all that is open and did not fail. */
export const warnings = (n: number) => `${n} ${n === 1 ? "warning" : "warnings"}`;

export function Incidents({ items, whole, open: all, hidden }: { items: Incident[]; whole: boolean; open: () => void; hidden?: boolean }) {
  const failed = items.filter(i => i.level === "failed"), rest = items.filter(i => i.level !== "failed"), n = failed.length;
  const failing = failed.flatMap(names), what = `${n} ${n === 1 ? "thing" : "things"} failed`;
  const [turn, setTurn] = useState(0);
  const closed = useMemo(read, [items, turn]);   // read again with every answer of the hub: another tab may have closed it
  const [asked, setAsked] = useState(false);     // somebody clicked, so the card is theirs: it stays until they close it
  const [more, setMore] = useState(false);       // the warnings below what failed
  const card = useRef<HTMLElement>(null), badge = useRef<HTMLButtonElement>(null);
  const open = asked || failing.some(f => !(f in closed));
  const away = hidden || !items.length;
  const show = (on: boolean) => { setAsked(on); setMore(on); };
  const keep = (c: Closed) => { write(c); setTurn(t => t + 1); };
  const seen = () => keep({ ...read(), ...Object.fromEntries(failing.map(f => [f, 0])) });
  const close = () => {
    const inside = card.current?.contains(document.activeElement);
    if (n) seen();
    show(false);
    if (inside) badge.current?.focus();   // else the field in use keeps the keyboard
  };
  useEffect(() => {
    const was = read(), c = settle(was, failing, whole);
    if (JSON.stringify(c) !== JSON.stringify(was)) keep(c);
    if (hidden && failing.some(f => !(f in c))) seen();   // the Incidents page has it in full
  }, [items, whole, hidden]);
  useEffect(() => { if (away) show(false); }, [away]);   // the next warning finds it closed
  useEffect(() => {
    if (away || !open) return;
    const esc = (e: KeyboardEvent) => {
      const at = e.target as Element, mine = card.current?.contains(at) || badge.current === at;
      // the key belongs to what has the keyboard: a field, a menu, a dialog over the page. And a card that nobody asked for takes none
      if (e.key !== "Escape" || !mine && (!asked || document.querySelector("dialog:modal, [role=menu]") || at.closest?.("input, textarea, select, [contenteditable]"))) return;
      e.stopPropagation();   // and before the page: this Escape must not leave a note as well
      close();
    };
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  });
  if (away) return null;
  return (   // the badge comes first for the keyboard and stands below: from there Tab goes into the card
    <div className="fixed right-4 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-40 flex max-w-[calc(100vw-2rem)] flex-col-reverse items-end gap-2 sm:bottom-4">
      <button ref={badge} type="button" aria-expanded={open} aria-controls={open ? "incidents-card" : undefined} onClick={() => open ? close() : show(true)}
        className={cx("inline-flex min-h-11 items-center gap-3 rounded-full border bg-panel px-4 text-sm font-semibold shadow-[var(--shadow-pop)] hover:bg-raised sm:min-h-10", n ? "border-danger" : "border-warning")}>
        {n > 0 && <span className="inline-flex items-center gap-2 text-danger"><Cross size={16} /> {n} failed</span>}
        {rest.length > 0 && <span className="inline-flex items-center gap-2 text-warning"><Alert size={16} /> {warnings(rest.length)}</span>}
      </button>
      {open && (
        <aside ref={card} id="incidents-card" aria-label={n ? what : warnings(rest.length)} role={asked ? undefined : "status"}
          className={cx("flex max-h-[min(calc(100dvh-10rem),560px)] w-[380px] max-w-full flex-col overflow-hidden rounded-2xl border bg-panel shadow-[var(--shadow-pop)]", n ? "border-danger" : "border-warning")}>
          <header className="flex items-center gap-3 border-b border-line px-4 py-3">
            <b className={cx("text-sm", n ? "text-danger" : "text-warning")}>{n ? what : warnings(rest.length)}</b>
            <a href="#tab=incidents" onClick={e => { e.preventDefault(); all(); }} className="ml-auto inline-flex min-h-9 items-center rounded-lg px-2 text-xs font-semibold text-accent hover:bg-raised" title="Each of them in full, on its own page">See all</a>
            <button type="button" onClick={close} aria-label="Close" className="grid size-9 place-items-center rounded-lg text-muted hover:bg-raised hover:text-text"><Close size={16} /></button>
          </header>
          <div className="overflow-y-auto">
            <ol className="m-0 list-none p-0">{failed.map(i => <IncidentRow key={i.key} i={i} />)}</ol>
            {n > 0 && rest.length > 0 && (
              <button type="button" aria-expanded={more} onClick={() => { setAsked(true); setMore(!more); }}
                className="flex min-h-11 w-full items-center gap-2 border-t border-line px-4 text-left text-sm font-semibold text-warning hover:bg-raised">
                <Alert size={16} /> {warnings(rest.length)} <span className={cx("ml-auto text-muted transition-transform", more && "rotate-90")}><Chevron size={16} /></span>
              </button>
            )}
            {(!n || more) && <ol className="m-0 list-none p-0">{rest.map(i => <IncidentRow key={i.key} i={i} />)}</ol>}
          </div>
        </aside>
      )}
    </div>
  );
}
