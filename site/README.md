# relic5's website

https://relic5.buildwithoracle.com/ : `public/` as it is, on GitHub Pages. `.github/workflows/pages.yml` publishes it when a change
reaches alpha. Two small scripts, no calls to other sites, fonts in `public/fonts` (SIL OFL).

The name belongs to a small Cloudflare Worker, `worker/`, which hands on what GitHub Pages has (https://soul-brews-studio.github.io/relic5/). So a merge
to alpha is the whole way to the web. The Worker is deployed by hand, only when `worker/` changes: `npx wrangler deploy` in that folder.

| file | what |
|---|---|
| `public/index.html` | the tour, in English |
| `public/th/index.html` | how to install and use it, in Thai |
| `public/theme.css`, `public/theme.js` | the two looks, paper and night: paper until somebody presses the button; both pages use them |
| `public/helper.js`, `public/helper.css` | "Let your AI help": the reader's own AI reads the page and points at things on it |
| `worker/helper.js`, `worker/SKILL.md` | the server side of it: the pairing's line, the MCP at `/mcp`, and what the AI is told |
| `public/llms.txt` | for an agent that was given only the address |
| `public/skill.md` | made while publishing, from `.agents/skills/relic5-setup/SKILL.md` |

**Everybody can read it.** So it has no real counts, machine names, session titles or addresses. The pictures are drawings, or taken of a
hub with made-up sessions. Look at it: `cd site/public && python3 -m http.server 8000 --bind 127.0.0.1`.

Until 28 November 2026 it was a Cloudflare Worker on two domains; its settings are in `attic/site/`.

## Let your AI help

The button makes a random pairing (a UUID) and opens a line from the page to the Worker, one Durable Object for each pairing. The reader copies a text
with the pairing to their AI; the AI calls the MCP tool `page_call`, the Worker hands the call to the page, and the page answers. The idea and the way it
is shown come from Jelly, our kit for live lessons; this is a small one of its own, without WebRTC.

- Before the button is pressed there is no line and no pairing. Stop, closing the tab, or an hour ends it. Nothing is stored or logged.
- The page decides what an AI may do, not the server: read, point, scroll, press what is on this website, talk in the box. No other sites, no typing for
  the reader, no code. The Stop button is out of its reach.
- The MCP holds public notes (`vault/`, README, the setup skill). It is not the MCP of a hub: nobody's sessions are behind it.

Try it at home: `python3 -m http.server 8000 --bind 127.0.0.1 --directory public`, and in `worker/` `npx wrangler dev --var PAGES:http://127.0.0.1:8000`.
