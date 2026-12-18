"""hubssh.py: the hub's ssh target, from one place. bin/relic5-push and cli/src/hub.rs keep the same rules.

RELIC5_HUB_SSH, else the first line of ~/.config/relic5/hub-ssh (RELIC5_HUB_SSH_FILE; beside hub-url): `user@host`,
or `local` on the hub itself. There is no built-in hub: with neither, a command that needs the hub stops and says so
(2026-12-18: an unset variable sent one machine's push to a hub that had been retired).
"""
import os, socket


def file() -> str:
    return os.path.expanduser(os.environ.get("RELIC5_HUB_SSH_FILE", "~/.config/relic5/hub-ssh"))


def target() -> str:
    """The target, or "" when none is set."""
    t = os.environ.get("RELIC5_HUB_SSH", "").strip()
    if t:
        return t
    try:
        with open(file()) as f:
            return f.readline().strip()
    except OSError:
        return ""


def need() -> str:
    t = target()
    if not t:
        raise SystemExit(f"relic5: no hub ssh target. Write it (user@host, or 'local' on the hub itself) to {file()}")
    return t


def is_local(t: str, machine: str = "") -> bool:
    """Does the target name this machine: `local`, or a host whose short name is the machine name or the hostname."""
    if t == "local":
        return True
    short = t.rsplit("@", 1)[-1].split(".")[0].lower()
    return bool(short) and short in {machine.lower(), socket.gethostname().split(".")[0].lower()} - {""}
