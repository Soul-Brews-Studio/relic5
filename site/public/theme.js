// The look of the page: the system's, until somebody chooses. The choice stays in this browser and goes nowhere.
(() => {
  const root = document.documentElement, light = matchMedia("(prefers-color-scheme: light)");
  let kept = null;
  try { kept = localStorage.getItem("look"); } catch {}
  if (kept === "paper" || kept === "night") root.dataset.theme = kept;
  const now = () => root.dataset.theme || (light.matches ? "paper" : "night");
  const show = () => {
    const paper = now() === "paper", b = document.querySelector(".look");
    const m = document.querySelector('meta[name="theme-color"]');
    if (m) m.content = paper ? "#f6f1e6" : "#0a0a0f";
    if (b) { b.hidden = false; b.querySelector("span").textContent = paper ? b.dataset.night : b.dataset.paper; }
  };
  addEventListener("DOMContentLoaded", () => {
    show();
    document.querySelector(".look")?.addEventListener("click", () => {
      root.dataset.theme = now() === "paper" ? "night" : "paper";
      try { localStorage.setItem("look", root.dataset.theme); } catch {}
      show();
    });
  });
  light.addEventListener("change", show);
})();
