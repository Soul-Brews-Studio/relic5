# relic5's website

https://relic5.buildwithoracle.com/ : `public/` as it is, on GitHub Pages. `.github/workflows/pages.yml` publishes it when a change
reaches alpha. One small script for the look, no calls to other sites, fonts in `public/fonts` (SIL OFL).

The name belongs to a small Cloudflare Worker, `worker/`, which hands on what GitHub Pages has (https://soul-brews-studio.github.io/relic5/). So a merge
to alpha is the whole way to the web. The Worker is deployed by hand, only when `worker/` changes: `npx wrangler deploy` in that folder.

| file | what |
|---|---|
| `public/index.html` | the tour, in English |
| `public/th/index.html` | how to install and use it, in Thai |
| `public/theme.css`, `public/theme.js` | the two looks, paper and night: the system's until somebody presses the button; both pages use them |
| `public/llms.txt` | for an agent that was given only the address |
| `public/skill.md` | made while publishing, from `.agents/skills/relic5-setup/SKILL.md` |

**Everybody can read it.** So it has no real counts, machine names, session titles or addresses. The pictures are drawings, or taken of a
hub with made-up sessions. Look at it: `cd site/public && python3 -m http.server 8000 --bind 127.0.0.1`.

Until 28 November 2026 it was a Cloudflare Worker on two domains; its settings are in `attic/site/`.
