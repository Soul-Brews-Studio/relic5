"""bin/relic5-discord-export: a manifest row's optional `also` folders are unioned by message id (newest wins)."""
import gzip, json, os, sqlite3, subprocess, sys

EXPORT = os.path.join(os.path.dirname(__file__), "..", "bin", "relic5-discord-export")
G = "1500665320501940267"


def backup(root, name, rows):
    d = os.path.join(root, name)
    os.makedirs(d)
    con = sqlite3.connect(os.path.join(d, "server.sqlite"))
    con.executescript("""CREATE TABLE channels (id TEXT PRIMARY KEY, name TEXT, kind TEXT, type INT, parent_id TEXT, position INT, messages INT, file TEXT);
      CREATE TABLE discord_messages (message_id TEXT PRIMARY KEY, channel_id TEXT, thread_id TEXT, guild_id TEXT, author_id TEXT,
        author_name TEXT, author_is_bot INT, content TEXT, attachments_json TEXT, ts TEXT, created_at TEXT, raw_json TEXT);
      INSERT INTO channels VALUES ('c1','general','channel',0,NULL,0,0,'x'),('c2','camera-catlab','channel',0,NULL,0,0,'x');""")
    for mid, ch, text, ts in rows:
        con.execute("INSERT INTO discord_messages VALUES (?,?,NULL,?,'u','nazt',0,?, '[]', ?, '', '{}')", (mid, ch, G, text, ts))
    con.commit()
    con.close()
    return d


def test_also_folder_adds_messages_the_newest_backup_lost(tmp_path):
    root = str(tmp_path / "blobs")
    os.makedirs(root)
    old = backup(root, "old", [("1", "c1", "hello", "2026-09-01T00:00:00Z"), ("2", "c2", "camera frame", "2026-09-02T00:00:00Z")])
    new = backup(root, "new", [("1", "c1", "hello", "2026-09-01T00:00:00Z"), ("3", "c1", "later", "2026-11-03T00:00:00Z")])
    row = {"guild_id": G, "name": "ARRA", "folder": new, "verified": True, "also": [old]}
    json.dump({"guilds": [row]}, open(os.path.join(root, "manifest.json"), "w"))
    out = str(tmp_path / "out")
    env = dict(os.environ, ATLAS_BLOBS=root, RELIC5_DISCORD_CACHE=out)
    r = subprocess.run([sys.executable, EXPORT], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(l) for l in gzip.open(os.path.join(out, f"{G}.jsonl.gz"), "rt")]
    assert sorted(m["id"] for m in rows) == ["1", "2", "3"]  # 2 only exists in the old backup, 1 is not doubled
    assert {m["id"]: m["channel_name"] for m in rows}["2"] == "camera-catlab"
    # without `also` the lost channel is gone (the old behaviour)
    row.pop("also")
    json.dump({"guilds": [row]}, open(os.path.join(root, "manifest.json"), "w"))
    os.remove(os.path.join(out, f"{G}.jsonl.gz.stamp"))
    subprocess.run([sys.executable, EXPORT], env=env, check=True, capture_output=True)
    rows = [json.loads(l) for l in gzip.open(os.path.join(out, f"{G}.jsonl.gz"), "rt")]
    assert sorted(m["id"] for m in rows) == ["1", "3"]
