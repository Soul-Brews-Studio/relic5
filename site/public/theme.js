// The look of the page: paper, until somebody chooses night. The choice stays in this browser and goes nowhere.
(() => {
  const root = document.documentElement;
  try { if (localStorage.getItem("look") === "night") root.dataset.theme = "night"; } catch {}
  const show = () => {
    const night = root.dataset.theme === "night", b = document.querySelector(".look");
    const m = document.querySelector('meta[name="theme-color"]');
    if (m) m.content = night ? "#0a0a0f" : "#f6f1e6";
    if (b) { b.hidden = false; b.querySelector("span").textContent = night ? b.dataset.paper : b.dataset.night; }
  };
  addEventListener("DOMContentLoaded", () => {
    show();
    document.querySelector(".look")?.addEventListener("click", () => {
      root.dataset.theme = root.dataset.theme === "night" ? "paper" : "night";
      try { localStorage.setItem("look", root.dataset.theme); } catch {}
      show();
    });
  });
})();
