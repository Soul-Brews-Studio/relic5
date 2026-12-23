// #373: what the session reader needs that is not a component: which images a turn may show, and how a turn is drawn.
// An image shows only when its bytes come with the page: a data: URL, or a path on this origin (the hub serves it).
// A remote URL is never loaded, so a transcript cannot make the page call out (and a tracking pixel stays a link).

export interface Turn { role: string; kind: string; ts?: string; ts_th?: string; name?: string; text: string }
export interface Conversation { uuid: string; name?: string | null; repo?: string | null; total: number; turns: Turn[]; next_offset: number | null }

const DATA_IMAGE = /^data:image\/(png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=]+$/i;

/** The URL itself when the page may show it as an image, else null. `origin` is the page's own (location.origin). */
export function safeImage(url: string, origin = ""): string | null {
  const u = url.trim();
  if (DATA_IMAGE.test(u)) return u;
  // a path the hub serves (/api/...): a transcript's own [Image: source: /tmp/x.png] is a file on another machine, not a page path
  if (/^\/api\/[^\\]*$/.test(u)) return u;
  if (origin && u.startsWith(origin + "/api/")) return u;
  return null;
}

/** The images a turn's text carries: Markdown ![alt](url) and Claude Code's `[Image: source: url]`, shown ones only.
 *  `skipped` counts those left out (a local file path or a remote URL), so the reader can say so. */
export function imagesIn(text: string, origin = ""): { shown: { url: string; alt: string }[]; skipped: number } {
  const shown: { url: string; alt: string }[] = [];
  let skipped = 0;
  const take = (url: string, alt: string) => { const s = safeImage(url, origin); if (s) shown.push({ url: s, alt }); else skipped++; };
  for (const m of text.matchAll(/!\[([^\]]*)\]\(([^)\s]+)\)/g)) take(m[2], m[1]);
  for (const m of text.matchAll(/^\[Image: source: ([^\]]*)\]$/gm)) take(m[1], "image");
  return { shown, skipped };
}

/** The text with the image markup taken out (the images are drawn apart, a data: URL is not for reading). */
export const withoutImages = (text: string) =>
  text.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, "").replace(/^\[Image: source: [^\]]*\]$/gm, "").replace(/\n{3,}/g, "\n\n").trim();

/** A channel message (Discord, …) as a person reads it: `**nat:** words`, not the tag of eight ids it stands in. The rule
 *  is src/relic5/channel.py said(): only a text that begins with the tag, a paragraph per message. */
export const channelWords = (text: string) =>
  !text.trimStart().startsWith("<channel ") ? text
    : text.replace(/(<channel(?:[ \t\r\n]+[A-Za-z0-9_:-]+="[^"]*")*[ \t\r\n]*>)\s*|<\/channel>\s*/g, (_, tag?: string) => {
      if (!tag) return "\n\n";
      const who = /[ \t\r\n]user="([^"]*)"/.exec(tag)?.[1].trim();
      return who ? `**${who}:** ` : "";
    }).trim();

/** How a turn is drawn: a bubble for the people, a fold for what the agent did on the way. */
export const turnShape = (t: Pick<Turn, "role" | "kind">): "user" | "assistant" | "thinking" | "tool" =>
  t.kind === "thinking" ? "thinking" : t.kind === "call" ? "tool" : t.role === "user" ? "user" : "assistant";

/** Hand a text to the browser as a file. */
export function download(filename: string, text: string, type = "text/markdown;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
