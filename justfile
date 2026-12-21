# relic5. On Linux (white) the hub runs in Docker; on a Mac everything runs natively (uv run relic5 ...).
set dotenv-load := false

default:
    @just --list

# tests (any machine)
test:
    uv run pytest -q

# the next version by the /calver scheme (v{yy}.{m}.{d}-alpha.{HMM}, Bangkok): `just calver` shows it, `just calver --apply`
# writes pyproject.toml, uv.lock and the site page, and stops. A bump is its own PR, never mixed with code.
calver *args:
    bin/relic5-calver {{args}}

# Linux: build the image with this user's uid/gid
build:
    UID=$(id -u) GID=$(id -g) docker compose build

# Linux: start the hub (restart: unless-stopped), then wait for the healthcheck
up: build
    UID=$(id -u) GID=$(id -g) docker compose up -d serve
    @for i in $(seq 1 30); do s=$(docker inspect -f '{{"{{"}}.State.Health.Status{{"}}"}}' $(docker compose ps -q serve)); [ "$s" = healthy ] && { echo "serve healthy"; just prune-old; exit 0; }; sleep 2; done; echo "serve not healthy" >&2; exit 1

# Remove the relic5 images an earlier build left untagged (each `just up` leaves one, ~0.9 GB: 31 had piled up on
# white by 2026-10-24). Only dangling images whose command is `relic5 serve`; docker refuses one a container still uses.
prune-old:
    @n=0; for id in $(docker images -f dangling=true -q); do case "$(docker image inspect -f '{{"{{"}}json .Config.Cmd{{"}}"}}' $id 2>/dev/null)" in *'"relic5","serve"'*) docker rmi $id >/dev/null 2>&1 && n=$((n+1));; esac; done; echo "removed $n old relic5 image(s)"

down:
    docker compose down

logs:
    docker compose logs -f --tail=100 serve

# month manifests + BM25 tables (Linux: in the image; Mac: native)
index:
    if [ "$(uname)" = Linux ]; then docker compose run --rm index; else uv run relic5 index; fi

# what the hub says about itself, from this machine
status:
    curl -s "${RELIC5_URL:-http://m5.follow-rankine.ts.net:8795}/api/status" | python3 -m json.tool | head -60

# push this machine's parts (Mac native; white uses RELIC5_HUB=local)
push:
    bin/relic5-push

# Rebuild the web UI (web/, React + Tailwind) into src/relic5/web; commit the result so white needs no Node.
web:
    cd web && bun install --frozen-lockfile && bun run build

# The web UI's tests (web/test, bun's own runner, no DOM): the #seq hash, the reader's scroll and mark (#353).
web-test:
    cd web && bun install --frozen-lockfile && bun test

# The UI with hot reload, its /api proxied to a hub (default: the hub on m5, since 2026-11-13).
web-dev hub="http://m5.follow-rankine.ts.net:8795":
    cd web && RELIC5_DEV_HUB={{hub}} bun run dev

# Pet Studio (pet-studio/, from esp32-oracle): the desk-pet designer + its MCP, on the Mac that holds the pets.
pet-studio:
    cd pet-studio && bun install && bun run build && bun server/index.ts

# The Rust CLI (cli/) on a client machine: the Python core as relic5-core (uv tool), then the Rust binary at
# ~/.local/bin/relic5 (the uv tool writes a Python `relic5` there too; the Rust one replaces it). Rerun after
# `uv tool upgrade relic5`, which puts the Python one back. A Mac gets the `embed` extra (torch): without it
# `relic5 embed` dies at `import torch` (m5, 2026-10-29).
[arg("engine", long="engine", pattern="py|rs")]
cli engine="rs":
    @PATH="$HOME/.cargo/bin:$PATH" command -v cargo >/dev/null || { echo "cargo not found: nothing installed (uv would replace the Rust relic5 and cli-bin could not put it back)" >&2; exit 1; }
    if [ "$(uname)" = Darwin ]; then uv tool install --force --reinstall "$(pwd)[embed,ane2]"; else uv tool install --force --reinstall "$(pwd)"; fi
    just cli-bin --engine {{engine}}
    @command -v relic5-core && relic5-core --version

# The Rust binary only (the hub: its core is ~/relic5/app/.venv/bin/relic5-core). cargo install, not a copy of
# cli/target: a machine may build elsewhere (white sets build.target-dir in ~/.cargo/config.toml). The replaced file
# is kept as relic5.bak-<its version>.
# --engine rs (#311, `just cli`'s default): the same relic5 with a Rust engine for a no-hub `search` (no Python, ~4x
# faster to start); the binary is ~200 MB and the first build takes ~25 min (lance + datafusion). py (cli-bin's
# default, the hub's): every no-hub read goes to relic5-core. Either way `relic5 --version` says which, and RELIC5_LOCAL_ENGINE=py sends search to the core.
[arg("engine", long="engine", pattern="py|rs")]
cli-bin engine="py":
    @PATH="$HOME/.cargo/bin:$PATH" command -v cargo >/dev/null || { echo "cargo not found (not in ~/.cargo/bin nor on PATH)" >&2; exit 1; }
    @f="$HOME/.local/bin/relic5"; [ -e "$f" ] && cp -p "$f" "$f.bak-$("$f" --version 2>/dev/null | awk '{print $2}')"; rm -f "$f"
    if [ "{{engine}}" = rs ]; then PATH="$HOME/.cargo/bin:$PATH" cargo install --quiet --locked --force --path cli --profile native --features native --root "$HOME/.local"; else PATH="$HOME/.cargo/bin:$PATH" cargo install --quiet --locked --force --path cli --root "$HOME/.local"; fi
    @"$HOME/.local/bin/relic5" --version

# Rust CLI against the Python CLI on a test hub (same output, same exit codes)
cli-test:
    cd cli && cargo test --release && cargo build --release
    uv run pytest -q tests/test_rust_cli.py

# ── embedding benchmark: the same script and the same texts on m5 and on gb300 (embed/bench_embed.py) ──
# TEXTS: a parquet with a `text` column. Results and vectors go to /tmp/bench-embed (outside the repo: they hold text).
bench-embed TEXTS:
    uv run --quiet --extra embed --extra ane2 python -W ignore embed/bench_embed.py --machine m5 --texts {{TEXTS}} --out /tmp/bench-embed

# gb300 runs the same file locally (uv run --script: its own torch + CUDA), then the results come back and the copies go
bench-embed-gb300 TEXTS:
    ssh gb300 'mkdir -p ~/relic5-bench'
    scp -q embed/bench_embed.py {{TEXTS}} gb300:relic5-bench/
    ssh gb300 'cd ~/relic5-bench && HF_HUB_OFFLINE=1 ~/.local/bin/uv run --quiet --script bench_embed.py --machine gb300 --texts $(basename {{TEXTS}}) --out out'
    mkdir -p /tmp/bench-embed && scp -q 'gb300:relic5-bench/out/*' /tmp/bench-embed/
    ssh gb300 'rm -rf ~/relic5-bench'

bench-embed-compare IDLE="":
    uv run --quiet --with numpy python embed/bench_embed.py --compare /tmp/bench-embed {{ if IDLE != "" { "--idle-watts " + IDLE } else { "" } }}

# mirror hub: a second, read-only copy of this hub on another machine (docs/SELF-HOSTING.md). host = an ssh name
# copy the store to the mirror; run again any time, only changes move. prune=prune also removes what the hub dropped
mirror-sync host prune="":
    bin/relic5-mirror sync {{host}} {{prune}}

# put the mirror on this hub's code version and start its serve (launchd); rev overrides the version tag
mirror-serve host rev="":
    bin/relic5-mirror serve {{host}} {{rev}}

mirror-stop host:
    bin/relic5-mirror stop {{host}}

# compare row and month counts of both hubs; fails when they differ
mirror-status host:
    bin/relic5-mirror status {{host}}

# point THIS machine at another hub (hub-url + hub-ssh). Dry unless the last word is apply: just hub-switch user@host apply
hub-switch host *args:
    bin/relic5-hub-to {{host}} {{args}}
