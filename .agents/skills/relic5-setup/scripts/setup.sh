#!/bin/sh
# setup.sh: put relic5 on this machine. Without --go it only says what it would do.
#
#   sh setup.sh look                              what is here already; changes nothing
#   sh setup.sh tools [--go] [--update]           the four programs, into ~/.local/bin
#   sh setup.sh one <name> [--go]                 one machine: it is the hub and sends to itself
#   sh setup.sh join <name> <user@hub> <url> [--go]    this machine sends to a hub that runs elsewhere, and reads it
#   sh setup.sh service [--go]                    (only for `one`) start the hub at login: launchd on a Mac, systemd --user on Linux
#
# <name>: what the hub calls this machine: a-z, 0-9 and "-".
# It never replaces a program that is there (--update does, and keeps the old one as .bak-<version>), never changes a hub that is
# already set, never asks for a password, never uses sudo, and sends nothing: the first import is a step of its own.
# Exit: 0 fine, 1 a step failed, 2 used wrongly, 3 refused because something of yours would be lost.
set -eu
umask 077
REPO=$(cd "$(dirname "$0")/../../../.." 2>/dev/null && pwd -P)
[ -f "$REPO/bin/relic5-push" ] || REPO=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
[ -f "$REPO/bin/relic5-push" ] || { echo "setup.sh: run it from a relic5 checkout" >&2; exit 2; }
BIN=$HOME/.local/bin CONF=$HOME/.config/relic5 PORT=${RELIC5_PORT:-8795} LABEL=${RELIC5_LABEL:-relic5.hub}
PATH_BEFORE=$PATH; PATH="$BIN:$HOME/.cargo/bin:/opt/homebrew/bin:$PATH"; export PATH
go="" update="" words=""
for a in "$@"; do case $a in --go) go=1 ;; --update) update=1 ;; -*) echo "setup.sh: unknown option $a" >&2; exit 2 ;; *) words="$words $a" ;; esac; done
# shellcheck disable=SC2086
set -- $words
say() { printf '%s\n' "$*"; }
step() { if [ -n "$go" ]; then say "  + $*"; else say "  would: $*"; fi; }
have() { command -v "$1" 2>/dev/null; }
first() { [ -s "$1" ] && head -1 "$1" | tr -d ' \r\n' || true; }
system=$(uname -sm)

look() {
  say "system      $system"
  for t in git uv cargo swift tailscale; do say "$(printf '%-11s' "$t") $(have "$t" || echo '-')"; done
  for t in relic5 relic5-core relic-scan relic-extract; do say "$(printf '%-13s' "$t") $( (have "$t" >/dev/null && "$t" --version 2>/dev/null | head -1) || echo 'not here')"; done
  old_extract && say "              ^ too old: an import cannot compare its counts with the hub (SYNC MISMATCH). setup.sh tools --go renews it" || true
  say "$(printf '%-13s' relic5-push) $(have relic5-push || echo 'not here')"
  for f in machine hub-ssh hub-url; do say "$(printf '%-13s' "$f") $(first "$CONF/$f")"; done
  [ -s "$CONF/token" ] && say "token         there (never print it)" || say "token         none"
  [ -d "$HOME/relic5/parts" ] && say "store         ~/relic5 holds: $(ls "$HOME/relic5/parts" | tr '\n' ' ')" || say "store         none"
  for d in "$HOME/.claude/projects" "$HOME/.codex/sessions"; do [ -d "$d" ] && say "sessions      $d: $(find "$d" -name '*.jsonl' ! -name '._*' | wc -l | tr -d ' ') files" || true; done
}

old_extract() { have relic-extract >/dev/null && ! relic-extract status --help 2>/dev/null | grep -q -- --json; }   # its version number did not change with this
keep() { [ -z "$update" ] && have "$1" >/dev/null && say "  $1: there already ($("$1" --version 2>/dev/null | head -1)), left as it is"; }
need() { have "$1" >/dev/null || { say "setup.sh: $1 is missing. $2" >&2; exit 1; }; }
put() { # put <file> <name>: into ~/.local/bin in one move; what was there stays beside it
  if [ -e "$BIN/$2" ]; then v=$("$BIN/$2" --version 2>/dev/null | awk 'NR==1{print $NF}'); cp -p "$BIN/$2" "$BIN/$2.bak-${v:-old}"; fi
  cp "$1" "$BIN/.$2.new" && chmod 755 "$BIN/.$2.new" && mv -f "$BIN/.$2.new" "$BIN/$2"
}

scan_tool() {
  keep relic-scan && return 0
  if [ "$system" = "Darwin arm64" ]; then
    step "download relic-scan from its release and compare its sha256"
    [ -n "$go" ] || return 0
    rel=https://github.com/Soul-Brews-Studio/relic4-scan/releases
    tag=$(curl -fsSL "https://api.github.com/repos/Soul-Brews-Studio/relic4-scan/releases?per_page=1" | sed -n 's/^ *"tag_name": *"\([^"]*\)".*/\1/p' | head -1)
    if [ -n "$tag" ]; then
      f=relic-scan_${tag#v}_macos-arm64.tar.gz
      if curl -fsSL -o "$tmp/$f" "$rel/download/$tag/$f" && curl -fsSL -o "$tmp/SUMS" "$rel/download/$tag/SHA256SUMS" &&
        [ "$(shasum -a 256 "$tmp/$f" | cut -c1-64)" = "$(awk -v f="$f" '$2==f{print $1}' "$tmp/SUMS")" ]; then
        mkdir "$tmp/scan" && tar -xzf "$tmp/$f" -C "$tmp/scan" && put "$(find "$tmp/scan" -name relic-scan -type f | head -1)" relic-scan
        say "    $("$BIN/relic-scan" --version)"; return 0
      fi
    fi
    say "    the download did not work or its sha256 is wrong: building it instead"
  fi
  cargo_tool relic4-scan relic-scan
}

cargo_tool() { # cargo_tool <repo> <program>
  step "build $2 with cargo (some minutes)"
  [ -n "$go" ] || return 0
  need cargo "Rust is needed to build it: https://rustup.rs"
  cargo install --quiet --locked --git "https://github.com/Soul-Brews-Studio/$1" --branch alpha --root "$tmp/cargo" "$2"
  put "$tmp/cargo/bin/$2" "$2"; say "    $("$BIN/$2" --version)"
}

tools() {
  need git "" ; need uv "https://docs.astral.sh/uv/"
  if [ -n "$go" ]; then mkdir -p "$BIN"; tmp=$(mktemp -d); trap 'rm -r "$tmp"' EXIT; fi
  say "programs, into ~/.local/bin:"
  scan_tool
  if old_extract; then say "  relic-extract: there already, but too old to compare counts with the hub"; cargo_tool relic-extract relic-extract
  else keep relic-extract || cargo_tool relic-extract relic-extract; fi
  if [ -n "$update" ] || ! have relic5 >/dev/null || ! have relic5-core >/dev/null; then
    # Rust engine as a ready download on Apple-silicon Macs. Elsewhere the small one: it is built in a minute, not in 25, and gives the same answers
    engine=py; [ "$system" != "Darwin arm64" ] || engine=rs
    step "relic5 and relic5-core (bin/relic5-install-cli --core --engine $engine)"
    if [ -n "$go" ]; then
      [ $engine = rs ] || need cargo "Rust is needed to build it: https://rustup.rs"
      (cd "$REPO" && sh bin/relic5-install-cli --core --engine $engine)
    fi
  else say "  relic5: there already ($(relic5 --version 2>/dev/null | head -1)), left as it is"; fi
  if [ -n "$update" ] || ! have relic5-push >/dev/null; then step "relic5-push"; [ -z "$go" ] || put "$REPO/bin/relic5-push" relic5-push
  else say "  relic5-push: there already, left as it is"; fi
  case ":$PATH_BEFORE:" in *":$BIN:"*) ;; *) say "  note: ~/.local/bin is not on your PATH; add it to your shell's settings" ;; esac
}

write() { # write <file> <line>: never over another value
  was=$(first "$CONF/$1")
  if [ "$was" = "$2" ]; then say "  $1: $2 (already so)"; return 0; fi
  if [ -n "$was" ]; then say "setup.sh: $CONF/$1 says \"$was\", not \"$2\". This machine belongs to a hub already: ask its person, nothing was changed there" >&2; exit 3; fi
  step "$CONF/$1 = $2"; [ -z "$go" ] || { mkdir -p "$CONF"; printf '%s\n' "$2" > "$CONF/$1"; }
}
free() { # may this value be written? asked for all files before the first is
  was=$(first "$CONF/$1"); [ -z "$was" ] || [ "$was" = "$2" ] || { say "setup.sh: $CONF/$1 says \"$was\", not \"$2\". This machine belongs to a hub already: ask its person. Nothing was changed" >&2; exit 3; }
}
named() { printf '%s' "$1" | LC_ALL=C grep -Eq '^[a-z0-9][a-z0-9-]*$' || { say "setup.sh: a machine's name has a-z, 0-9 and \"-\" only, not \"$1\"" >&2; exit 2; }; }

settings() { # settings <name> <hub-ssh> <hub-url>
  named "$1"; free machine "$1"; free hub-ssh "$2"; free hub-url "$3"
  say "settings:"
  write machine "$1"; write hub-ssh "$2"; write hub-url "$3"
  if [ -e "$HOME/.arra/relic.toml" ]; then say "  ~/.arra/relic.toml: there already, left as it is"
  else
    step "$HOME/.arra/relic.toml: also send thinking and tool calls, not only the talk"
    [ -z "$go" ] || { mkdir -p "$HOME/.arra"; printf '[extract.streams.thinking]\nenabled = true\n\n[extract.streams.tools]\nenabled = true\n' > "$HOME/.arra/relic.toml"; }
  fi
}

service() {
  [ "$(first "$CONF/hub-ssh")" = local ] || [ -z "$go" ] || { say "setup.sh: this machine is not a hub (hub-ssh is not \"local\")" >&2; exit 3; }
  prog="$REPO/.venv/bin/relic5"
  case $system in
    Darwin*)
      p=$HOME/Library/LaunchAgents/$LABEL.plist
      [ ! -e "$p" ] || { say "  $p is there already, left as it is"; return 0; }
      step "write $p and start it with launchctl"
      [ -n "$go" ] || return 0
      mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
      cat > "$p" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$prog</string><string>serve</string><string>--root</string><string>$HOME/relic5</string><string>--host</string><string>127.0.0.1</string><string>--port</string><string>$PORT</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$BIN:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/$LABEL.log</string><key>StandardErrorPath</key><string>$HOME/Library/Logs/$LABEL.log</string>
</dict></plist>
PLIST
      launchctl bootstrap "gui/$(id -u)" "$p"
      say "  off again: launchctl bootout gui/$(id -u)/$LABEL && mv '$p' '$p.off'" ;;
    Linux*)
      p=$HOME/.config/systemd/user/$LABEL.service
      [ ! -e "$p" ] || { say "  $p is there already, left as it is"; return 0; }
      step "write $p and start it with systemctl --user"
      [ -n "$go" ] || return 0
      mkdir -p "$HOME/.config/systemd/user"
      printf '[Unit]\nDescription=relic5 hub\n\n[Service]\nExecStart=%s serve --root %s/relic5 --host 127.0.0.1 --port %s\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n' "$prog" "$HOME" "$PORT" > "$p"
      systemctl --user daemon-reload && systemctl --user enable --now "$LABEL.service"
      say "  off again: systemctl --user disable --now $LABEL.service" ;;
    *) say "setup.sh: no service file for $system; start it by hand" >&2; exit 1 ;;
  esac
}

cmd=${1:-look}
case $cmd in
  look) look ;;
  tools) tools ;;
  one)
    [ $# -eq 2 ] || { say "usage: setup.sh one <name> [--go]" >&2; exit 2; }
    settings "$2" local "http://127.0.0.1:$PORT"
    [ -d "$HOME/relic5" ] || { step "make the store ~/relic5, for you alone (mode 700)"; [ -z "$go" ] || mkdir -m 700 "$HOME/relic5"; }
    [ -x "$REPO/.venv/bin/relic5" ] || { step "uv sync in $REPO"; [ -z "$go" ] || (cd "$REPO" && uv sync --frozen --no-dev); }
    say "next, by hand:"
    say "  $REPO/.venv/bin/relic5 serve --root ~/relic5 --port $PORT      # or: setup.sh service --go"
    say "  RELIC5_NEW_MACHINE=1 relic5 import --wait                      # the first import: read SKILL.md, step 4, before it" ;;
  join)
    [ $# -eq 4 ] || { say "usage: setup.sh join <name> <user@hub> <url> [--go]" >&2; exit 2; }
    case $3 in *@*) ;; *) say "setup.sh: write the hub as user@host, not \"$3\"" >&2; exit 2 ;; esac
    case $4 in http://* | https://*) ;; *) say "setup.sh: the hub's address begins with http:// or https://, not \"$4\"" >&2; exit 2 ;; esac
    settings "$2" "$3" "${4%/}"
    say "next, by hand:"
    say "  the token: one line \"${4%/} <token>\" in $CONF/token, mode 600. The person types it; it never goes into a chat or a command"
    say "  relic5 status                                                 # does the hub answer?"
    say "  RELIC5_NEW_MACHINE=1 relic5 import --wait                      # the first import: read SKILL.md, step 4, before it" ;;
  service) service ;;
  *) sed -n '2,15p' "$0" >&2; exit 2 ;;
esac
[ "$cmd" = look ] || [ -n "$go" ] || say "Nothing was changed. The same line with --go does it."
