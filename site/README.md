# relic5's website

https://relic5.buildwithoracle.com/ : `public/` as it is, on GitHub Pages. `.github/workflows/pages.yml` publishes it when a change
reaches alpha. No JavaScript, no calls to other sites, fonts in `public/fonts` (SIL OFL).

The name is a DNS-only `CNAME relic5` to `soul-brews-studio.github.io` in the zone buildwithoracle.com, and the custom domain in this repo's Pages
settings. The old github.io address forwards to it.

| file | what |
|---|---|
| `public/index.html` | the tour, in English |
| `public/th/index.html` | how to install and use it, in Thai |
| `public/llms.txt` | for an agent that was given only the address |
| `public/skill.md` | made while publishing, from `.agents/skills/relic5-setup/SKILL.md` |

**Everybody can read it.** So it has no real counts, machine names, session titles or addresses. The pictures are drawings, or taken of a
hub with made-up sessions. Look at it: `cd site/public && python3 -m http.server 8000 --bind 127.0.0.1`.

Until 28 November 2026 it was a Cloudflare Worker on two domains; its settings are in `attic/site/`.
