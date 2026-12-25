import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The build lands inside the Python package, so the hub serves plain static files and white needs no Node.
// `bun run dev` proxies /api to a hub (RELIC5_DEV_HUB, default the local one on 8795).
const hub = process.env.RELIC5_DEV_HUB || "http://127.0.0.1:8795";
// A hub with closed doors answers nobody without a token, so the proxy adds this machine's for that hub (#465). While the
// dev server runs, everybody on this machine who opens its port reads the hub with it.
function auth(): Record<string, string> {
  const line = execFileSync(fileURLToPath(new URL("../bin/relic5-hub-get", import.meta.url)), ["--header", hub], { encoding: "utf8" }).trim();
  return line ? { Authorization: line.slice("Authorization: ".length) } : {};
}

export default defineConfig(({ command }) => ({
  plugins: [react(), tailwindcss()],
  // Preact through its React-compatible layer: the same code, about a third of the JavaScript (a phone over tailscale).
  // react-dom/client is aliased too, so createRoot and flushSync resolve to preact/compat.
  resolve: { alias: { "react-dom/test-utils": "preact/test-utils", "react-dom/client": "preact/compat/client", "react-dom": "preact/compat", "react/jsx-runtime": "preact/jsx-runtime", "react/jsx-dev-runtime": "preact/jsx-dev-runtime", react: "preact/compat" } },
  base: "./",
  build: { outDir: "../src/relic5/web", emptyOutDir: true, assetsDir: "assets" },
  server: { host: "127.0.0.1", port: 5275, proxy: command === "serve" ? { "/api": { target: hub, changeOrigin: true, headers: auth() } } : undefined },
}));
