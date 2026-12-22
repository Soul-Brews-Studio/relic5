// #374: the Skills page's words and filter.
import { expect, test } from "bun:test";
import { filterSkills, holders, type SkillCopy } from "../src/skillsdrift";

const v = (hash: string, machines: string[]) => ({ hash, machines, paths: [], sections: 1, chars: 10 });
const rrr: SkillCopy = { skill: "rrr", copies: 2, drifted: true, machines_missing: [], versions: [v("5a1f0000aaaa", ["m5", "white"]), v("91c000000000", ["m6"])] };
const press: SkillCopy = { skill: "press-run", copies: 2, drifted: true, machines_missing: ["m6"], versions: [v("aaaa11112222", ["m5"]), v("bbbb33334444", ["white"])] };

test("a version names its holders", () => {
  expect(holders(rrr.versions[0])).toBe("m5, white");
});

test("the filter matches a skill name or a machine, case blind, and an empty filter keeps all", () => {
  expect(filterSkills([rrr, press], "").length).toBe(2);
  expect(filterSkills([rrr, press], " PRESS ").map(s => s.skill)).toEqual(["press-run"]);
  expect(filterSkills([rrr, press], "m6").map(s => s.skill)).toEqual(["rrr"]);
  expect(filterSkills([rrr, press], "nothing")).toEqual([]);
});
