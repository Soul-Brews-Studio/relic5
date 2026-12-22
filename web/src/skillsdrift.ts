// #374: the shape GET /api/skills?drift=1 answers with, and the filter and holders line the Skills page uses.
export interface SkillVersion { hash: string; machines: string[]; paths: string[]; homes?: string[]; sections: number; chars: number }
export interface SkillCopy { skill: string; copies: number; versions: SkillVersion[]; drifted: boolean; machines_missing: string[] }
export interface SkillDrift { skills: SkillCopy[]; total_skills: number; drifted: number; machines: string[] }

/** "m5, white" for a version's holders. */
export const holders = (v: SkillVersion): string => v.machines.join(", ");

/** The skills a filter keeps: a substring of the name, or of a machine that holds one of its versions. */
export function filterSkills(all: SkillCopy[], q: string): SkillCopy[] {
  const w = q.trim().toLowerCase();
  return w ? all.filter(s => s.skill.includes(w) || s.versions.some(v => v.machines.some(m => m.toLowerCase().includes(w)))) : all;
}
