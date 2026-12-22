// Skills (#374): the skills whose SKILL.md differs between machines, from GET /api/skills?drift=1 (a hash of each
// file's config-layer sections). Per skill, its versions and which machines hold each. Read-only: nothing is changed
// or copied from here, and the hub sends hashes, never the file text.
import { useState } from "react";
import { usePoll } from "../api";
import { filterSkills, holders, type SkillDrift } from "../skillsdrift";
import { Hint, PageHead, State } from "../components/ui";

export function SkillsView() {
  const p = usePoll<SkillDrift>("/api/skills?drift=1&top=500", 300000);
  const [q, setQ] = useState("");
  const d = p.data;
  const rows = filterSkills(d?.skills ?? [], q);
  return (
    <>
      <PageHead title="Skills" sub="Skills whose SKILL.md differs between machines: each version is one hash of the file, with the machines that hold it. Read-only.">
        <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder="Filter by skill or machine" aria-label="Filter skills"
          className="min-h-11 rounded-lg border border-line bg-panel px-3 text-sm text-text" />
      </PageHead>
      {p.error && <State error>{p.error}</State>}
      {!d && !p.error && <State>Reading the config layer…</State>}
      {d && <p className="m-0 mb-6 text-sm text-soft"><b className="text-text tabular-nums">{d.drifted}</b> of <b className="text-text tabular-nums">{d.total_skills}</b> skills differ across {d.machines.join(", ") || "no machines"}.</p>}
      {d && !rows.length && <State>{d.drifted ? "No skill matches the filter." : "No skill differs between machines."}</State>}
      <div className="grid gap-4">
        {rows.map(s => (
          <section key={s.skill} className="rounded-xl border border-line bg-panel p-4">
            <h2 className="m-0 mb-3 font-mono text-base font-bold text-text">/{s.skill} <span className="font-sans text-sm font-normal text-muted">{s.copies} versions</span></h2>
            <ul className="m-0 grid list-none gap-1.5 p-0">
              {s.versions.map((v, i) => (
                <li key={v.hash} className="flex flex-wrap items-baseline gap-x-4 text-sm">
                  <code className="font-mono text-accent">{v.hash}</code>
                  <span className="text-text">{holders(v)}</span>
                  <span className="text-xs text-muted tabular-nums">{v.chars.toLocaleString("en")} chars · {v.sections} {v.sections === 1 ? "section" : "sections"}{i === 0 ? " · most machines" : ""}</span>
                </li>))}
            </ul>
            {s.machines_missing.length > 0 && <p className="m-0 mt-2 text-xs text-muted">not on {s.machines_missing.join(", ")}</p>}
          </section>))}
      </div>
      <Hint>GET /api/skills?drift=1 · relic5 skills --drift</Hint>
    </>
  );
}
