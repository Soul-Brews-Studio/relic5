// relic5.buildwithoracle.com. /mcp and /helper/ws are the helper (helper.js). Everything else: the pages come from GitHub Pages, which publishes site/public at every merge to alpha. This only hands them on,
// so a change of the site needs no deploy here. It keeps nothing, sends no cookie on and logs nothing.
import { mcp, socket } from "./helper.js";
export { HelperRoom } from "./helper.js";

const PAGES = "https://soul-brews-studio.github.io/relic5";

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname, FROM = env?.PAGES ?? PAGES;       // env.PAGES: another source, to try it at home
    if (path === "/mcp") return mcp(request, env);
    if (path === "/helper/ws") return socket(request, env);
    if (request.method !== "GET" && request.method !== "HEAD") return new Response("only GET\n", { status: 405, headers: { allow: "GET, HEAD" } });
    const { pathname, search } = new URL(request.url);
    const headers = new Headers();
    for (const h of ["accept", "if-none-match", "if-modified-since", "range"]) if (request.headers.has(h)) headers.set(h, request.headers.get(h));
    const got = await fetch(FROM + pathname + search, { method: request.method, headers, redirect: "manual" });
    const out = new Response(got.body, got);
    const to = got.headers.get("location");
    if (to) {                                                    // /th -> /th/ : stay on this name
      const url = new URL(to, FROM + "/");
      out.headers.set("location", url.host === new URL(FROM).host ? url.pathname.replace(/^\/relic5(?=\/)/, "") + url.search : to);
    }
    out.headers.set("x-content-type-options", "nosniff");
    return out;
  },
};
