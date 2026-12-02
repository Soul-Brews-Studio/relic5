"""docs/PARTS.md as a test (issues #277, #286): a hub built from only the documented columns, by a writer that is not
relic-extract, indexes and answers. If the hub starts needing a column the page does not list, this fails first."""
import hashlib, os, re

import duckdb

from relic5 import fts
from relic5.parts import Parts
from relic5.query import Relic5

DOC = os.path.join(os.path.dirname(__file__), "..", "docs", "PARTS.md")


def documented(section):
    """The column names of one table of the page (a row may name several: `first_ts`, `last_ts`)."""
    body = open(DOC).read().split(f"## {section}", 1)[1].split("\n## ", 1)[0]
    return [c for line in body.splitlines() if line.startswith("| `") for c in re.findall(r"`(\w+)`", line.split("|")[1])]


def test_a_part_with_only_the_documented_columns_is_searchable(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIC5_NOW", "2026-12-02T03:00:00Z")
    cols = documented("Columns of a stream file")
    assert cols == ["msgkey", "chunk", "key", "month", "sid", "ts", "ts_th", "engine", "role", "type", "kind", "name", "cat", "text"]
    text = "the adopter wrote this part without relic-extract"
    row = {"msgkey": hashlib.md5(b"record-1").hexdigest(), "chunk": 0, "key": hashlib.blake2b(text.encode(), digest_size=16).hexdigest(),
           "month": None, "sid": "0c1d2e3f-aaaa", "ts": "2026-12-01T18:30:00.000Z", "ts_th": "2026-12-02T01:30:00.000+07:00",
           "engine": "claude", "role": "user", "type": None, "kind": None, "name": None, "cat": None, "text": text}
    p = tmp_path / "parts/mymac/text/2026-12.parquet"
    os.makedirs(p.parent)
    con = duckdb.connect()
    con.execute("CREATE TABLE t(" + ", ".join(f"{c} {'BIGINT' if c == 'chunk' else 'VARCHAR'}" for c in cols) + ")")
    con.execute(f"INSERT INTO t VALUES ({', '.join('?' * len(cols))})", [row[c] for c in cols])
    con.execute(f"COPY t TO '{p}' (FORMAT parquet)")
    (tmp_path / "parts/mymac/text/.2026-11.parquet.tmp").write_text("half written")   # hidden: never read

    root = str(tmp_path)
    assert Parts(root).index(duckdb.connect(), log=lambda s: None) == ["2026-12"]     # month: null -> from ts_th (Bangkok)
    fts.build(root, duckdb.connect(), log=lambda s: None)
    relic = Relic5(root, duckdb.connect())
    hit = relic.search("adopter relic-extract")["hits"][0]
    assert hit["session_uuid"] == "0c1d2e3f-aaaa" and hit["partition"] == "2026-12" and hit["machines"] == ["mymac"]
    assert text in str(relic.show(hit["link"]))


def test_the_session_table_of_the_page_is_the_one_the_tests_feed():
    from conftest import META_COLS
    assert sorted(documented("`meta/sessions.parquet` (optional)")) == sorted(META_COLS)
