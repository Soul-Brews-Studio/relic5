/** The Sessions page's data: /api/sessions?with_children=1 rows, grouped per repo and machine (#355). */
export interface SessionRow {
  uuid: string | null; name?: string | null; repo?: string | null; home?: string | null; source?: string | null; tenant?: string | null;
  startedAt?: string | null; endedAt?: string | null; events?: number | null; children?: number; parent?: string | null; subagents?: SessionRow[];
}
export interface SessionGroup { key: string; repo: string; machine: string; newest: string; sessions: SessionRow[] }

/** Wake's rule (PRODUCT.md): a sub-agent is a child of the session that spawned it, never a row of its own. Rows that
 *  arrive flat with a `parent` are nested here; rows that carry `subagents` keep them. Orphans (parent not listed) stay top-level. */
export function nest(rows: SessionRow[]): SessionRow[] {
  const ids = new Set(rows.map(r => r.uuid));
  const kids = new Map<string, SessionRow[]>();
  for (const r of rows) if (r.parent && ids.has(r.parent)) kids.set(r.parent, [...(kids.get(r.parent) ?? []), r]);
  return rows.filter(r => !(r.parent && ids.has(r.parent))).map(r => ({ ...r, subagents: [...(r.subagents ?? []), ...(kids.get(r.uuid ?? "") ?? [])] }));
}

/** One group per repo and machine, the group with the newest session first, each group's sessions newest first. */
export function group(rows: SessionRow[], short: (repo?: string | null) => string): SessionGroup[] {
  const by = new Map<string, SessionGroup>();
  for (const r of nest(rows)) {
    const repo = short(r.repo), machine = r.home ?? "", key = `${repo}\u0000${machine}`;
    const g = by.get(key) ?? { key, repo, machine, newest: "", sessions: [] };
    g.sessions.push(r);
    if ((r.endedAt ?? "") > g.newest) g.newest = r.endedAt ?? "";
    by.set(key, g);
  }
  const out = [...by.values()];
  for (const g of out) g.sessions.sort((a, b) => (b.endedAt ?? "").localeCompare(a.endedAt ?? ""));
  return out.sort((a, b) => b.newest.localeCompare(a.newest) || a.key.localeCompare(b.key));
}

/** The query for /api/sessions: only the filters that are set. */
export function sessionsPath(f: { engine: string; machine: string; repo: string; automatic?: boolean }, limit = 300): string {
  const q = new URLSearchParams({ limit: String(limit), with_children: "1" });
  for (const k of ["engine", "machine", "repo"] as const) if (f[k].trim()) q.set(k, f[k].trim());
  if (f.automatic) q.set("automatic", "1");
  return `/api/sessions?${q}`;
}
