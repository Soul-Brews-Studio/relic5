"""hubssh: one place names the hub; a target that names this machine is used without ssh."""
import os, socket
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
    me = socket.gethostname().split(".")[0]
    assert hubssh.is_local("local")
    assert hubssh.is_local(f"x@{me}.example.ts.net")
    assert hubssh.is_local("x@box9.example.ts.net", machine="box9")
    assert not hubssh.is_local("x@elsewhere-zz.example.ts.net", machine="box9")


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
