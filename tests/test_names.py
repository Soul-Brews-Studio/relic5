import duckdb

from relic5 import names
from relic5.parts import Parts
from relic5.query import Relic5


def test_name_rule():
    assert names.name_of("/dig --deep find about wispr flow") == "/dig --deep find about wispr flow"
    assert names.name_of("# AGENTS.md instructions for /x") == "(untitled)"
    assert names.name_of("<image src=x> fix   the\n\nbutton") == "fix the button"
    assert names.name_of("") == "(untitled)"
    assert len(names.name_of("x" * 200)) == 70


def test_names_reach_sessions(root):
    con = duckdb.connect()
    assert names.build(root, con, Parts(root)) >= 2
    r = Relic5(root, duckdb.connect())
    s = {x["uuid"]: x["name"] for x in r.sessions()["sessions"]}
    assert s["s1-aaaa"] == "hub shared by two machines"        # the session's first user message
    assert r.session("s1")["name"] == "hub shared by two machines"


def test_names_are_written_in_one_go(root):
    """Row by row (executemany) took 16.5 s for 94,467 sessions, half of an import's index step."""
    class Con:
        def __init__(self, con):
            self.con = con

        def __getattr__(self, k):
            assert k != "executemany", "one statement per session"
            return getattr(self.con, k)
    con = duckdb.connect()
    n = names.build(root, Con(con), Parts(root))
    got = con.execute(f"SELECT * FROM read_parquet('{names.path(root)}')")
    assert [(d[0], str(d[1])) for d in got.description] == [("sid", "VARCHAR"), ("name", "VARCHAR"), ("first_ts", "VARCHAR")]
    rows = got.fetchall()
    assert len(rows) == n and all(s and name and ts for s, name, ts in rows)


def test_a_hub_without_a_users_word_has_an_empty_names_table(root, monkeypatch):
    con = duckdb.connect()
    parts = Parts(root)
    p = str(root) + "/no-user.parquet"
    con.execute(f"""COPY (SELECT * FROM read_parquet({[f for _, _, f in parts.files("text")]}, union_by_name = true)
                          WHERE role <> 'user') TO '{p}' (FORMAT parquet)""")
    monkeypatch.setattr(parts, "files", lambda s: [("m5", "2026-10", p)])
    monkeypatch.setattr(names, "build_homes", lambda *a: 0)
    assert names.build(root, con, parts) == 0
    assert con.execute(f"SELECT count(*) FROM read_parquet('{names.path(root)}')").fetchone() == (0,)
