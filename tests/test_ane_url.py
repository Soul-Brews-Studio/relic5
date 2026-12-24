"""Where the ANE service is, and what is said when nothing answers there."""
import urllib.error, urllib.request

import pytest

from relic5 import encode as E, worker as W

MODEL = "unsloth--embeddinggemma-300m@806f5f90"


def test_the_address_comes_from_the_config_and_the_variable_wins(tmp_path, monkeypatch):
    conf = tmp_path / "config.toml"
    monkeypatch.setattr(W, "CONFIG", str(conf))
    monkeypatch.delenv("RELIC5_ANE_URL", raising=False)
    assert E.ane_url() == "http://127.0.0.1:11435"
    conf.write_text('[embed]\nbig = "ane"\nane_url = "http://127.0.0.1:11445/"\n')
    assert E.ane_url() == "http://127.0.0.1:11445" and W.policy()["small"] == "ane"
    monkeypatch.setenv("RELIC5_ANE_URL", "http://127.0.0.1:11455")
    assert E.ane_url() == "http://127.0.0.1:11455"


def test_no_ane_service_is_not_called_an_unreachable_hub(tmp_path, monkeypatch, capsys):
    """An import said "hub unreachable" when the hub was up and the ANE service was at another port."""
    from relic5 import cli
    monkeypatch.setattr(W, "CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.delenv("RELIC5_ANE_URL", raising=False)
    notes = []
    monkeypatch.setattr(W, "note", lambda state, message, **kw: notes.append((state, message)))
    monkeypatch.setattr(W, "parity_fresh", lambda model, engine: True)
    monkeypatch.setattr(W, "_get", lambda url, path, **kw: {"pending": 1, "rows": [{"key": "k", "text": "hello"}]})

    def refused(req, timeout=0):
        raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
    monkeypatch.setattr(urllib.request, "urlopen", refused)
    with pytest.raises(SystemExit) as ex:
        cli.main(["embed"])
    said = str(ex.value.code)
    assert "ANE service does not answer at http://127.0.0.1:11435" in said and "ane_url" in said and "hub" not in said
    assert notes[-1][0] == "error" and "AneUnreachable" in notes[-1][1]
    assert "hub unreachable" not in capsys.readouterr().err
