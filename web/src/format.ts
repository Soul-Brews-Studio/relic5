// Formatting. Every helper returns "unknown" for a missing value, never 0 (relic3 app/PRODUCT.md).

export const UNKNOWN = "unknown";

export const num = (v: number | null | undefined) => (v == null ? UNKNOWN : Number(v).toLocaleString());

export const bytes = (b: number | null | undefined) =>
  b == null ? UNKNOWN : b > 1e9 ? (b / 1e9).toFixed(2) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : (b / 1e3).toFixed(0) + " kB";

/** An age, never rounded up: the hub's warnings and `relic5 doctor` (doctor.py `_age`) say the same figure. */
export const secs = (v: number | null | undefined) =>
  v == null ? UNKNOWN : v < 120 ? `${Math.round(v)} s` : v < 7200 ? `${Math.floor(v / 60)} min` : v < 172800 ? `${Math.floor(v / 3600)} h` : `${Math.floor(v / 86400)} d`;

export const ago = (iso: string | null | undefined) => {
  if (!iso) return UNKNOWN;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? UNKNOWN : secs((Date.now() - t) / 1000) + " ago";
};

/** Under 3 hours: "12 min ago"; older: the Bangkok time, "10-24 08:07" (Nat, 2026-10-25: "show ... ago if less than 3h"). */
export const recent = (iso: string | null | undefined) => {
  const t = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(t)) return iso ? iso.slice(5, 16).replace("T", " ") : UNKNOWN;
  const s = (Date.now() - t) / 1000;
  return s >= 0 && s < 3 * 3600 ? (s < 60 ? "just now" : secs(s) + " ago") : new Date(t + 7 * 3600e3).toISOString().slice(5, 16).replace("T", " ");
};

/** "2026-10-24T01:07:47Z" -> "10-24 08:07" in Bangkok time, the fleet's clock. */
export const bkk = (iso: string | null | undefined) => {
  if (!iso) return UNKNOWN;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  return new Date(t + 7 * 3600e3).toISOString().slice(5, 16).replace("T", " ");
};

export const sum = (o: Record<string, number> | undefined) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

/** 2002706 -> "2.00M", 869323 -> "869k": for big numerals in narrow cards; the exact number goes in a title. */
export const compact = (v: number | null | undefined) =>
  v == null ? UNKNOWN : v >= 1e6 ? (v / 1e6).toFixed(2) + "M" : v >= 1e4 ? Math.round(v / 1e3) + "k" : Number(v).toLocaleString();

/** One clock for the whole hub: 24-hour Bangkok-style "22:10", the same as the tables (Panel A: "10:18:18 PM" vs "22:10"). */
export const clock = (d: Date | null | undefined) => (d ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : UNKNOWN);

/** Each repo keeps one colour everywhere (Nat loves colour-coded decks, one accent per project: memory design-deck-style,
 *  2026-06-27). Ten hues on the dark ground, all readable as text; the same name always lands on the same hue. */
const REPO_HUES = ["#64b5f6", "#f5b73b", "#6fd6a0", "#c792ea", "#ff8a65", "#4dd0e1", "#f48fb1", "#aed581", "#ffd54f", "#9fa8da"];
export const repoColor = (name: string | null | undefined) => {
  let h = 0;
  for (const c of name ?? "") h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return REPO_HUES[h % REPO_HUES.length];
};

/** "-opt-Code-github-com-laris-co-neo-oracle-wt-x" -> "laris-co-neo-oracle": a repo key as people say it. */
export const shortRepo = (k?: string | null) => (k ?? "").replace(/^-(opt-Code|Users-[^-]+(-Code)?|home-[^-]+(-Code)?)-github-com-/, "")
  .replace(/^git:github\.com\//, "").replace(/-wt-.*$/, "").replace(/--claude-worktrees-.*$/, "") || "(no repo)";

/** Copy text. navigator.clipboard exists only on a secure origin (https or localhost); the hub is mostly opened as
 *  http://<host>.ts.net:8795, where it is undefined ("Cannot read properties of undefined (reading 'writeText')",
 *  Incidents 2026-11-12). Fall back to a hidden textarea + execCommand there. */
export function copyText(text: string): void {
  if (navigator.clipboard?.writeText) { navigator.clipboard.writeText(text).catch(() => copyFallback(text)); return; }
  copyFallback(text);
}

/** Copy text that is still on its way (a fetch). Call it from the click itself, before any await: Safari allows a
 *  clipboard write only while the click's user activation lasts, and a ClipboardItem may hold a promise of its text,
 *  so the write starts now and the text fills in when it arrives (#373 review). Where that is missing, copy after. */
export async function copyLater(text: Promise<string>): Promise<void> {
  if (navigator.clipboard?.write && typeof ClipboardItem !== "undefined") {
    try {
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": text.then(t => new Blob([t], { type: "text/plain" })) })]);
      return;
    } catch { /* fall through: copy the text once it is here */ }
  }
  copyText(await text);
}

function copyFallback(text: string): void {
  const t = document.createElement("textarea");
  t.value = text; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
  // inside an open dialog (the reader drawer), so its focus trap does not pull focus back before the copy
  const host = (document.activeElement?.closest?.("dialog,[role=dialog]") as HTMLElement | null) ?? document.body;
  host.appendChild(t); t.select();
  try { document.execCommand("copy"); } finally { t.remove(); }
}
