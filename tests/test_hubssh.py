"""hubssh: one place names the hub; a target that names this machine is used without ssh."""
import os, socket, subprocess
from pathlib import Path

import pytest

from relic5 import hubssh


def test_target_from_the_setting_then_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "hub-ssh"
    monkeypatch.setenv("RELIC5_HUB_SSH_FILE", str(f))
    monkeypatch.delenv("RELIC5_HUB_SSH", raising=False)
    assert hubssh.target() == ""
    with pytest.raises(SystemExit):
        hubssh.need()
    f.write_text("me@hub.example.ts.net\n")
    assert hubssh.need() == "me@hub.example.ts.net"
    monkeypatch.setenv("RELIC5_HUB_SSH", "other@box")
    assert hubssh.need() == "other@box"


def test_is_local() -> None:
    """This machine and this account (#500): the hub may run in an account of its own on this machine, and its store is there."""
    host, me = socket.gethostname().split(".")[0], subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    assert hubssh.account() == me   # as bin/relic5-push asks for it
    assert hubssh.is_local("local") and hubssh.is_local("box9", machine="box9")   # no account in it: ssh takes this one
    assert hubssh.is_local(f"{me}@{host}.example.ts.net")
    assert hubssh.is_local(f"{me}@Box9.example.ts.net", machine="box9")
    assert not hubssh.is_local(f"{me}@elsewhere-zz.example.ts.net", machine="box9")
    assert not hubssh.is_local(f"not-{me}@{host}.example.ts.net") and not hubssh.is_local(f"not-{me}@box9.example.ts.net", machine="box9")
    assert not hubssh.is_local("") and not hubssh.is_local(f"{me}@")


def test_on_the_hub_itself_nothing_goes_over_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELIC5_HUB_SSH", "local")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    src = tmp_path / "shard.parquet"
    src.write_bytes(b"v")
    hubssh.put(str(src), "relic5/vectors/m/.shard.parquet")
    assert (tmp_path / "relic5/vectors/m/.shard.parquet").read_bytes() == b"v"
    r = hubssh.sh("mv ~/relic5/vectors/m/.shard.parquet ~/relic5/vectors/m/shard.parquet && echo ok", capture_output=True, text=True)
    assert r.stdout.strip() == "ok" and (tmp_path / "relic5/vectors/m/shard.parquet").exists()


def test_the_embed_worker_sends_this_machines_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A hub on another tailnet has no tokenless door: the worker's hub calls carry the client token."""
    import io, urllib.request
    from relic5 import worker
    tok = tmp_path / "token"
    tok.write_text("http://hub.example:8795 s3cret\n")
    monkeypatch.setenv("RELIC5_TOKEN_FILE", str(tok))
    seen: list[str | None] = []

    def fake(req: urllib.request.Request, timeout: int = 0) -> io.BytesIO:
        seen.append(req.get_header("Authorization"))
        return io.BytesIO(b'{"ok": 1}')

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert worker._get("http://hub.example:8795", "/api/x", n=1) == {"ok": 1}
    assert worker._get("http://other.example:8795", "/api/x", n=1) == {"ok": 1}
    assert seen == ["Bearer s3cret", None]     # only to the hub the token belongs to
