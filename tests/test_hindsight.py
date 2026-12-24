"""#402: embed/hindsight-source.py vault makes one item per different text of a note, and embed/hindsight-import.py --upgrade
--recheck repairs a bank that was filled before that."""
import hashlib, importlib.util, json, os, subprocess, sys, urllib.error, urllib.parse
from types import SimpleNamespace

import pytest

from conftest import COLS, row, write_parquet

EMBED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "embed")


def note(path, *chunks, name="neo", kind="own", ts="2026-10-20T00:00:00.000Z", folder="/a", title="Plan"):
    """The rows of one copy of a note, its last chunk first. The msgkey is made as relic-extract makes it: folder and path."""
    mk = hashlib.md5(f"{folder}/{name}/{path}".encode()).hexdigest()
    return [row(c, ts, sid="vault:1", role="note", chunk=i, msgkey=mk) | {"vault": kind, "cat": name, "path": path, "title": title}
            for i, c in enumerate(chunks)][::-1]


def feed(tmp_path, **machines):
    """What the vault feed prints for the notes of these machines, in its order."""
    for m, rows in machines.items():
        write_parquet(str(tmp_path / "parts" / m / "vault/notes.parquet"), COLS + ["vault", "path", "title"], rows)
    r = subprocess.run([sys.executable, os.path.join(EMBED, "hindsight-source.py"), "vault", "--parts", str(tmp_path / "parts")],
                       capture_output=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return [json.loads(l) for l in r.stdout.split("\n") if l]


def texts(items):
    """{id: text}, and no id comes twice"""
    assert len({i["document_id"] for i in items}) == len(items)
    return {i["document_id"]: i["content"] for i in items}


def test_a_note_with_one_copy_is_the_item_it_always_was(tmp_path):
    rows = note("inbox/plan.md", "# Plan\n", "\nfirst ", "second\n\n") + note("b/log.md", "newer", ts="2026-10-21T00:00:00.000Z", name="zoo")
    bare = [r | {"ts": None, "title": None, "cat": None} for r in note("a/bare.md", "no time, no title, no name")]
    tags = ["relic5", "source:vault"]
    assert feed(tmp_path, m5=bare + rows) == [
        {"document_id": "vault:own:b/log.md", "content": "newer", "timestamp": "2026-10-21T00:00:00.000Z",
         "context": "ψ vault note Plan · b/log.md · vault own", "tags": tags},
        {"document_id": "vault:own:inbox/plan.md", "content": "# Plan\n\nfirst second", "timestamp": "2026-10-20T00:00:00.000Z",
         "context": "ψ vault note Plan · inbox/plan.md · vault own", "tags": tags},
        {"document_id": "vault:own:a/bare.md", "content": "no time, no title, no name", "timestamp": None,
         "context": "ψ vault note bare.md · a/bare.md · vault own", "tags": tags}]


def test_two_vaults_with_a_note_at_one_path_are_two_items(tmp_path):
    items = feed(tmp_path, m5=note("README.md", "beta one. ", "beta two.", name="beta") + note("README.md", "alpha one. ", "alpha two.", name="alpha"))
    assert texts(items) == {"vault:own:README.md": "alpha one. alpha two.", "vault:own/beta:README.md": "beta one. beta two."}
    assert {i["document_id"]: i["context"].split(" · ")[-1] for i in items} == {"vault:own:README.md": "vault own", "vault:own/beta:README.md": "vault own/beta"}


def test_the_same_text_in_three_vaults_is_one_item(tmp_path):
    same = [r for n in ("gamma", "alpha", "beta") for r in note("README.md", "one. ", "two.", name=n)]
    assert texts(feed(tmp_path, m5=same)) == {"vault:own:README.md": "one. two."}
    other = [r for n in ("zeta", "eta") for r in note("README.md", "three.", name=n)]      # another text has the first name that holds it
    assert texts(feed(tmp_path, m5=same + other)) == {"vault:own:README.md": "one. two.", "vault:own/eta:README.md": "three."}


def test_the_newest_copy_counts(tmp_path):
    """One folder on three machines: the msgkey is the same in all three files."""
    new = "2026-10-21T00:00:00.000Z"
    items = feed(tmp_path, m5=note("a.md", "older ", "text"), mba=note("a.md", "newer ", "text", ts=new),
                 white=[r | {"ts": None} for r in note("a.md", "nobody knows ", "when")])
    assert texts(items) == {"vault:own:a.md": "newer text"} and items[0]["timestamp"] == new


def test_two_checkouts_of_a_vault_have_the_text_once(tmp_path):
    chunks = ("one. ", "two. ", "three.")
    items = feed(tmp_path, m5=note("a.md", *chunks) + note("a.md", *chunks, folder="/b"))
    assert texts(items) == {"vault:own:a.md": "one. two. three."}


def test_a_note_of_both_kinds_is_two_items(tmp_path):
    items = feed(tmp_path, m5=note("a.md", "own one. ", "own two.") + note("a.md", "plain one. ", "plain two.", kind="plain"))
    assert texts(items) == {"vault:own:a.md": "own one. own two.", "vault:plain:a.md": "plain one. plain two."}


def test_a_path_with_quotes_and_thai_letters(tmp_path):
    path = "inbox/แผน 'พรุ่งนี้' \"2\".md"
    items = feed(tmp_path, m5=note(path, "หนึ่ง ", "สอง", name="alpha") + note(path, "it's another", name="o'beta"))
    assert texts(items) == {f"vault:own:{path}": "หนึ่ง สอง", f"vault:own/o'beta:{path}": "it's another"}


def test_what_a_skip_list_put_aside_counts_only_without_the_machines_own(tmp_path):
    """<machine>-kept-import (skiplist.py) can have an older cut of a note with the same time."""
    items = feed(tmp_path, **{"m5": note("a.md", "now"), "m5-kept-import": note("a.md", "put ", "aside") + note("b.md", "only there")})
    assert texts(items) == {"vault:own:a.md": "now", "vault:own:b.md": "only there"}


CHANGED, SAME, DELETED, NEW = "vault:own:changed.md", "vault:own:same.md", "vault:own:deleted.md", "vault:own/beta:changed.md"


@pytest.fixture
def importer(tmp_path, monkeypatch):
    """embed/hindsight-import.py with a made-up feed, ledger and bank: run(*args) -> (ids looked up, {id: text sent}). The first
    three are in the ledger; the bank has another text of CHANGED, the text of SAME, and DELETED no longer."""
    items = {CHANGED: "new text", SAME: "same text", DELETED: "deleted text", NEW: "beta's text"}
    bank = {CHANGED: "old text", SAME: "same text"}
    cache = tmp_path / ".cache/relic5"
    cache.mkdir(parents=True)
    (cache / "hindsight-vault.jsonl").write_text("".join(json.dumps({"document_id": k, "content": v}) + "\n" for k, v in items.items()))
    (cache / "hindsight-relic5-vault.upgrade.done").write_text(f"{CHANGED}\n{SAME}\n{DELETED}\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    spec = importlib.util.spec_from_file_location("hindsight_import", os.path.join(EMBED, "hindsight-import.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    looked, sent = [], {}

    def call(method, path, body=None, timeout=60):
        if method == "POST":
            assert path == "/v1/default/banks/relic5/memories" and body["async"] is True      # a full retain, no reprocess
            for i in body["items"]:
                sent[i["document_id"]] = bank[i["document_id"]] = i["content"]
            return {}
        doc = urllib.parse.unquote(path.rsplit("/", 1)[1])
        looked.append(doc)
        if doc not in bank:
            raise urllib.error.HTTPError(path, 404, "not found", None, None)
        return {"content_hash": hashlib.sha256(bank[doc].encode()).hexdigest(), "retain_params": {}}

    def no_terminal(path, *a, **k):
        if path == "/dev/tty":
            raise OSError("no terminal in a test")
        return open(path, *a, **k)

    m.call, m.stats, m.queued, m.open = call, lambda bank: {}, lambda bank: 0, no_terminal
    m.subprocess = SimpleNamespace(run=lambda *a, **k: SimpleNamespace(returncode=0))      # ssh and rsync: the feed is here already

    def run(*args):
        looked.clear()
        sent.clear()
        monkeypatch.setattr(sys, "argv", ["hindsight-import.py", *args])
        m.main()
        return sorted(looked), dict(sent)
    return run


def test_recheck_sends_again_what_has_changed(importer, capsys):
    looked, sent = importer("vault", "--upgrade", "--recheck")
    assert looked == sorted([CHANGED, SAME, DELETED, NEW]) and sent == {CHANGED: "new text", NEW: "beta's text"}
    assert "1 new · 1 changed · 0 already full · 2 done before" in capsys.readouterr().out
    assert importer("vault", "--upgrade", "--recheck")[1] == {}      # the bank is right now


def test_without_recheck_nothing_in_the_ledger_is_looked_up(importer):
    assert importer("vault", "--upgrade") == ([NEW], {NEW: "beta's text"})


def test_recheck_needs_upgrade(importer, capsys):
    with pytest.raises(SystemExit) as e:
        importer("vault", "--recheck")
    assert e.value.code == 2 and "--recheck needs --upgrade" in capsys.readouterr().err
