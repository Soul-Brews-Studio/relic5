import { lazy, type ComponentType } from "react";

/** What a part of the page exports under `name`, once its file is there. When the file is gone (the hub was updated) Vite's import gives
 *  undefined, and report.ts loads the page anew: wait for that. Without the wait React stumbles over the undefined, and one missing file
 *  is two lines in the list of errors, the second one in red (#516). */
export const partOf = <M, K extends keyof M>(load: () => Promise<M | undefined>, name: K) =>
  load().then(m => m ? { default: m[name] as Extract<M[K], ComponentType<any>> } : new Promise<never>(() => {}));

/** A part of the page in a file of its own, loaded when it is first shown. */
export const later = <M, K extends keyof M>(load: () => Promise<M | undefined>, name: K) => lazy(() => partOf(load, name));
