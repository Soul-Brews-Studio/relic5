"""hubssh.py: the hub's ssh target, from one place. bin/relic5-push and cli/src/hub.rs keep the same rules.

RELIC5_HUB_SSH, else the first line of ~/.config/relic5/hub-ssh (RELIC5_HUB_SSH_FILE; beside hub-url): `user@host`,
or `local` on the hub itself. There is no built-in hub: with neither, a command that needs the hub stops and says so
(2026-12-18: an unset variable sent one machine's push to a hub that had been retired).
"""
import os, pwd, shutil, socket, subprocess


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


def account() -> str:
    """This account's name, by its number: USER is what somebody wrote there (sudo, a cron line)."""
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:   # a number without a name, as in a container
        return os.environ.get("USER", "")


def is_local(t: str, machine: str = "") -> bool:
    """Is the target this very place: `local`, or this machine (by its machine name or its hostname) and this account? A hub in an account
    of its own on this machine is reached over ssh, as on any other one: its store is there, and what lies in ours is an old one, or
    nobody's (#500)."""
    if t == "local":
        return True
    user, at, host = t.rpartition("@")
    short = host.split(".")[0].lower()
    return (not at or user == account()) and bool(short) and short in {machine.lower(), socket.gethostname().split(".")[0].lower()} - {""}


def _here() -> bool:
    return is_local(need(), os.environ.get("RELIC5_MACHINE", ""))


def sh(cmd: str, **kw: object) -> "subprocess.CompletedProcess[str]":
    """Run a shell command on the hub: here when the target names this machine, else over ssh."""
    argv = ["sh", "-c", cmd] if _here() else ["ssh", "-o", "BatchMode=yes", need(), cmd]
    return subprocess.run(argv, **kw)   # type: ignore[call-overload,no-any-return]


def put(src: str, rel: str) -> None:
    """Copy a file to <hub home>/<rel>: a plain copy here, rsync over ssh elsewhere."""
    if _here():
        dst = os.path.join(os.path.expanduser("~"), rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    else:
        subprocess.run(["rsync", "-a", "--timeout=120", src, f"{need()}:{rel}"], check=True)
