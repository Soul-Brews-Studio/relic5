"""`relic5 embed` on a new hub: there are no vectors to compare an engine with, and that is no reason to stop."""
from relic5 import worker


def test_a_hub_without_vectors_has_nothing_to_compare(monkeypatch, capsys):
    monkeypatch.setattr(worker, "_get", lambda *a, **k: {"rows": []})
    monkeypatch.setattr(worker, "encode", lambda texts, *a, **k: [])
    assert worker.probe("http://hub", "m@1")["n"] == 0
    worker.main(["--probe"])
    assert "nothing to compare with" in capsys.readouterr().out


def test_the_first_embed_of_a_new_hub_goes_through(monkeypatch):
    said = []
    monkeypatch.setattr(worker, "_get", lambda url, path, **k: {"rows": []} if path == "/api/probe" else {"pending": 1, "rows": [{"key": "k", "text": "t"}]})
    monkeypatch.setattr(worker, "encode", lambda texts, *a, **k: [])
    monkeypatch.setattr(worker, "parity_fresh", lambda *a: False)
    monkeypatch.setattr(worker, "parity_ok", lambda *a: said.append("remembered as compared"))
    monkeypatch.setattr(worker, "note", lambda state, *a, **k: said.append(state))
    monkeypatch.setattr(worker, "run", lambda *a, **k: 1)
    worker.main(["--engine", "ane"])
    assert said == ["start", "done"]
