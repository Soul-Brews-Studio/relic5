import { useState } from "react";
import { get, usePoll } from "../api";
import { bkk, copyLater } from "../format";
import { channelWords, download, imagesIn, turnShape, withoutImages, type Conversation, type Turn } from "../reader";
import { Markdown } from "./Markdown";
import { Btn, cx, Loading, State } from "./ui";

/** One session read whole (GET /api/conversation with tools and thinking): the people in bubbles, the agent's thinking and
 *  tool calls folded (#373). Text only; images appear where a turn carries one the page may show (reader.ts). */
export function Reader({ sid }: { sid: string }) {
  const c = usePoll<Conversation>(`/api/conversation?id=${encodeURIComponent(sid)}&tools=1&thinking=1&limit=1000`);
  if (c.error && !c.data) return <State error>{c.error}</State>;
  if (!c.data) return <div className="p-5"><Loading label="Reading the session" /></div>;
  if (!c.data.turns.length) return <State>The hub holds no text, thinking or tool call of this session.</State>;
  return <Turns turns={c.data.turns} more={c.data.next_offset !== null ? c.data.total - c.data.turns.length : 0} />;
}

export function Turns({ turns, more = 0, origin = typeof location === "undefined" ? "" : location.origin }: { turns: Turn[]; more?: number; origin?: string }) {
  return (
    <div className="flex flex-col gap-3 px-4 py-4" data-reader>
      {turns.map((t, i) => <Bubble key={i} t={t} origin={origin} />)}
      {more > 0 && <p className="m-0 text-xs text-muted">{more} more turns: Download Markdown has them all.</p>}
    </div>
  );
}

function Bubble({ t, origin }: { t: Turn; origin: string }) {
  const shape = turnShape(t);
  const when = <time className="tabular-nums">{bkk(t.ts)}</time>;
  if (shape === "thinking" || shape === "tool")
    return (
      <details className="max-w-[80ch] rounded-lg border border-line bg-raised px-3 py-1.5 text-xs text-muted" data-fold={shape}>
        <summary className="cursor-pointer select-none">{shape === "thinking" ? "Thinking" : `Tool · ${t.name ?? "?"}`} <span className="ml-2">{when}</span></summary>
        <pre className="m-0 mt-2 overflow-x-auto font-mono leading-relaxed whitespace-pre-wrap break-words text-soft">{t.text}</pre>
      </details>
    );
  const { shown, skipped } = imagesIn(t.text, origin);
  const mine = shape === "user";
  const said = mine ? channelWords(t.text) : t.text;
  const body = shown.length || skipped ? withoutImages(said) : said;
  return (
    <div data-role={shape} className={cx("flex max-w-[88%] flex-col gap-1.5 rounded-2xl px-4 py-2.5", mine ? "self-end bg-accent-wash" : "self-start border border-line bg-panel")}>
      <div className="flex gap-3 text-xs text-muted">{when}<span className={cx("font-semibold", mine ? "text-user" : "text-assistant")}>{mine ? "human" : "assistant"}</span></div>
      {body && <Markdown text={body} compact />}
      {shown.map((im, i) => <img key={i} src={im.url} alt={im.alt} loading="lazy" referrerPolicy="no-referrer" className="max-h-96 max-w-full rounded-lg border border-line" />)}
      {skipped > 0 && <div className="text-xs text-muted">{skipped} image{skipped === 1 ? "" : "s"} not shown: the file is not on the hub.</div>}
    </div>
  );
}

/** The two things to take away from a session: the block to start the next one with, and the whole of it as a file. */
export function ReaderActions({ sid }: { sid: string }) {
  const [state, setState] = useState<"" | "handoff" | "copied" | "download" | "error">("");
  const run = async (what: "handoff" | "download") => {
    setState(what);   // no await before copyLater: the clipboard write must start inside the click
    try {
      if (what === "handoff") { await copyLater(get<{ text: string }>(`/api/handoff?id=${encodeURIComponent(sid)}`).then(r => r.text)); setState("copied"); }
      else { const e = await get<{ filename: string; text: string }>(`/api/export?id=${encodeURIComponent(sid)}`); download(e.filename, e.text); setState(""); }
    } catch { setState("error"); }
    setTimeout(() => setState(s => (s === "copied" || s === "error" ? "" : s)), 2500);
  };
  return (
    <span className="flex shrink-0 gap-2">
      <Btn type="button" onClick={() => run("handoff")} disabled={state === "handoff"}>{state === "copied" ? "Copied" : state === "error" ? "Failed" : "Copy handoff"}</Btn>
      <Btn type="button" onClick={() => run("download")} disabled={state === "download"}>Download Markdown</Btn>
    </span>
  );
}
