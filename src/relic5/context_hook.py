"""context_hook.py: `relic5 context install-hook` (#370): add the SessionStart hook (bin/relic5-session-start) to a Claude
Code settings file. Without --settings it only prints the JSON to merge by hand; with --settings PATH it merges it into
that file (other hooks and keys kept, running it twice adds nothing, a file that is not JSON is left as it is). It never
picks a settings file itself: the caller names one."""
import json, os, stat, sys
from pathlib import Path

MATCHER, TIMEOUT = "startup|clear", 30


def default_script() -> str:
    """The hook script: the copy packaged beside this module (an installed relic5), else bin/ of this checkout."""
    here = Path(__file__).resolve()
    for p in (here.parent / "hooks" / "relic5-session-start", here.parents[2] / "bin" / "relic5-session-start"):
        if p.is_file():
            return str(p)
    return ""


def entry(script: str) -> dict[str, object]:
    return {"matcher": MATCHER, "hooks": [{"type": "command", "command": script, "timeout": TIMEOUT}]}


def _same(cmd: object, script: str) -> bool:
    if not isinstance(cmd, str):
        return False
    parts = cmd.split()
    if len(parts) == 2 and parts[0] in ("sh", "bash"):   # 'sh /path/relic5-session-start'
        cmd = parts[1]
    return os.path.realpath(cmd) == os.path.realpath(script)


def _covers(matcher: object) -> bool:
    """A group runs on both startup and clear: no matcher, '*', or a list of names that has both."""
    if matcher in (None, "", "*"):
        return True
    return isinstance(matcher, str) and {"startup", "clear"} <= set(matcher.split("|"))


def merge(settings: dict[str, object], script: str) -> str:
    """Add the hook to settings in place. Returns "added", "upgraded" (the entry was there with a timeout under 30, now
    30) or "present". Raises ValueError when hooks / SessionStart / a group has the wrong shape."""
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' is not an object")
    groups = hooks.setdefault("SessionStart", [])
    if not isinstance(groups, list) or not all(isinstance(g, dict) and isinstance(g.get("hooks", []), list) for g in groups):
        raise ValueError("'hooks.SessionStart' is not a list of groups with a hooks list")
    found = [h for g in groups if _covers(g.get("matcher")) for h in g.get("hooks", [])
             if isinstance(h, dict) and _same(h.get("command"), script)]
    if not found:
        groups.append(entry(script))
        return "added"
    low = [h for h in found if not isinstance(h.get("timeout"), (int, float)) or h["timeout"] < TIMEOUT]
    for h in low:
        h["timeout"] = TIMEOUT
    return "upgraded" if low else "present"


def _write(p: Path, settings: dict[str, object]) -> None:
    """Atomic write to the file p resolves to (a symlink stays a symlink), keeping its mode (0600 for a new file)."""
    real = Path(os.path.realpath(p))
    real.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(real.stat().st_mode) if real.exists() else 0o600
    tmp = real.with_name(real.name + ".relic5-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, real)


def _try_write(p: Path, settings: dict[str, object]) -> bool:
    try:
        _write(p, settings)
    except OSError as ex:
        print(f"relic5 context install-hook: cannot write {p} ({ex}); left as it was", file=sys.stderr)
        return False
    return True


def install(args: list[str]) -> int:
    """args after `install-hook`: [--settings PATH] [--script PATH]. Exit code."""
    opts: dict[str, str | None] = {"--settings": None, "--script": None}
    it = iter(args)
    for a in it:
        if a not in opts:
            print(f"relic5 context install-hook: unknown argument {a}", file=sys.stderr)
            return 2
        opts[a] = next(it, None)
        if opts[a] is None:
            print(f"relic5: {a} needs a value", file=sys.stderr)
            return 2
    script = opts["--script"] or default_script()
    if not script or not os.path.isfile(script):
        print("relic5 context install-hook: bin/relic5-session-start not found; pass --script PATH", file=sys.stderr)
        return 1
    script = os.path.abspath(script)
    path = opts["--settings"]
    if not path:
        print(json.dumps({"hooks": {"SessionStart": [entry(script)]}}, indent=2))
        print("# merge into ~/.claude/settings.json, or: relic5 context install-hook --settings ~/.claude/settings.json", file=sys.stderr)
        return 0
    p = Path(path).expanduser()
    try:
        settings = json.loads(p.read_text()) if p.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as ex:
        print(f"relic5 context install-hook: {p} is not a JSON object ({ex}); left as it was", file=sys.stderr)
        return 1
    try:
        how = merge(settings, script)
    except ValueError as ex:
        print(f"relic5 context install-hook: {p}: {ex}; left as it was", file=sys.stderr)
        return 1
    if how == "present":
        print(f"already installed in {p}")
        return 0
    if not _try_write(p, settings):
        return 1
    print(f"installed the SessionStart hook ({MATCHER}, {TIMEOUT} s) in {p}" if how == "added"
          else f"raised the timeout of the SessionStart hook to {TIMEOUT} s in {p}")
    return 0
