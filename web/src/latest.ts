/** Two small guards for a view that asks the hub as the user types (#355). */

/** Polls of ONE path: every answer or error is applied until stop() (path change or unmount). Overlapping polls of
 *  the same path must not cancel each other, or a slow or down hub never gets its error shown. */
export function makePoller<T>(get: (path: string) => Promise<T>, path: string, onData: (d: T) => void, onError: (e: Error) => void) {
  let alive = true;
  return {
    load: () => { get(path).then(d => { if (alive) onData(d); }, e => { if (alive) onError(e); }); },
    stop: () => { alive = false; },
  };
}

/** Pass a value on only after it has stood still for `ms`; a newer push cancels the pending one. */
export function settle<T>(emit: (v: T) => void, ms: number) {
  let t: ReturnType<typeof setTimeout> | undefined;
  return { push: (v: T) => { clearTimeout(t); t = setTimeout(() => emit(v), ms); }, cancel: () => clearTimeout(t) };
}
