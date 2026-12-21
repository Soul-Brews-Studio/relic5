/** Bring the marked message to the middle of the box that scrolls it (the reader pane, a drawer), never the page itself
 *  (#353, Wake's jump_seq). A box not on screen yet (a drawer about to open) waits until it has a size. -> a cleanup. */
export function center(el: HTMLElement): () => void {
  let box = el.parentElement;
  while (box && !/(auto|scroll)/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
  if (!box || box.id === "main") return () => {};
  const go = (b: HTMLElement) => {
    const a = el.getBoundingClientRect(), c = b.getBoundingClientRect();
    b.scrollTop += a.top - c.top - Math.max(0, (c.height - a.height) / 2);
  };
  if (box.clientHeight) { go(box); return () => {}; }
  const b = box, ro = new ResizeObserver(() => { if (b.clientHeight) { go(b); ro.disconnect(); } });
  ro.observe(b);
  return () => ro.disconnect();
}
