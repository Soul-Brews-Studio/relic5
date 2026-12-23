"""cli/src/snip.rs is a port of search.py's snippet_marks() for the rs engine (#394). Both sides read the same cases:
cli/testdata/snippet_marks.json holds texts, query words and what the Python function answers; this test keeps the
file true to Python (CI), and the Rust unit test (snip.rs) holds the port to the file (any cargo test, no native
build needed). Regenerate after a change to snippet_marks: RELIC5_WRITE_SNIPPET_CASES=1 uv run pytest tests/test_snippet_port.py"""
import json, os, random
from pathlib import Path

from relic5.search import snippet_marks

FILE = Path(__file__).parent.parent / "cli" / "testdata" / "snippet_marks.json"
PIECES = ["we", "were", "We", "the", "The", "parquet", "Parquet", "PARQUET", "hub", "hubs", "white", "deploy", "a", "I", "x" * 30,
          "k" * 90, "y" * 130, "ระบบค้นหาข้อความ", "ค้นหา", "ภาษาไทย", "İstanbul", "ΣΑΣ", "straße", "café", "naïve", "🎉🎉", "we_were",
          "hub-shared", "hub.", "(hub)", "/tmp/hub/x.py", "42", "4242", "_", "é"]
SPACES = [" ", " ", " ", "  ", "\n", "\n\n  ", "\t", " \t ", "\u00a0", "\u3000", "\x1c", "\r\n", ""]
WORDS = ["we", "the", "parquet", "hub", "HUB", '"hub', 'shared"', "ค้นหา", "ไทย", "i", "İ", "σ", "42", "x", "é", "cafe", "white",
         "deploy", "/tmp/hub", "hub.", "_", '""', "a", "🎉", "straße"]
FIXED = [("deploy the hub on white, then the hub again", ["hub", "white"]), ("", ["hub"]), ("hub", []), ("   ", ["hub"]),
         ("w" * 100 + " we " + "k" * 20 + " parquet " + "z" * 100, ["we", "parquet"]), ("we were told we could", ["we"]),
         ("  a\n\n  parquet \t  and\nparquet", ["parquet"]), ("Use the " + "x" * 150 + " parquet writer", ["the", "parquet"]),
         ("no hit here at all " * 20, ["zebra"]), ("hubhub hub", ["hub"]), ("ค้นหาค้นหา", ["ค้นหา"]), ("a" * 39 + " hub", ["hub"]),
         ("a" * 40 + " hub " + "b" * 76, ["hub"]), ("a" * 41 + " hub " + "b" * 74 + " hub", ["hub"])]
ATTRS = ['source="plugin:discord:discord"', 'chat_id="4242"', 'user="hub"', 'user="นัท 🎉"', 'user=""', 'user=" x "', 'ts="2026-12-01T10:11:00.000Z"',
         'channel="deploy > the"', 'a:b-c_1="\n"', 'é="1"', "x='1'", "tagged", '="1"', 'user="cut']
"""What stands in a channel's tag: right attributes, and wrong ones that make it no tag"""


def channel_text(rnd: random.Random) -> str:
    """A channel message or something near one: tags with right and wrong attributes, closed or not, one or more"""
    def tag() -> str:
        good = rnd.random() < 0.8
        return "<channel" + "".join(rnd.choice([" ", " ", "  ", "\n", "\t"]) + a for a in rnd.sample(ATTRS[:9] if good else ATTRS, rnd.randint(1, 6))) \
            + rnd.choice([">", ">", " >", "\n>"])

    def words() -> str:
        return "".join(rnd.choice(PIECES) + rnd.choice(SPACES) for _ in range(rnd.choice([0, 1, 3, 20])))
    return rnd.choice(["", "", "", "\n ", "\x1c", "so "]) + "".join(tag() + words() + rnd.choice(["</channel>", "\n</channel>\n", ""])
                                                                 for _ in range(rnd.choice([1, 1, 1, 2, 3])))


def cases() -> list[dict[str, object]]:
    rnd = random.Random(394)
    out = [(t, w) for t, w in FIXED]
    for _ in range(400):
        text = "".join(rnd.choice(PIECES) + rnd.choice(SPACES) for _ in range(rnd.choice([1, 3, 8, 20, 60])))
        out.append((text, rnd.sample(WORDS, rnd.choice([0, 1, 1, 2, 3, 5]))))
    out += [(channel_text(rnd), rnd.sample([*WORDS, "discord", "10"], rnd.choice([0, 1, 1, 2, 3]))) for _ in range(300)]
    res = []
    for text, words in out:
        snip, marks = snippet_marks(text, words)
        res.append({"text": text, "words": words, "snippet": snip, "marks": marks})
    return res


def test_the_shared_cases_are_what_python_answers() -> None:
    now = cases()
    if os.environ.get("RELIC5_WRITE_SNIPPET_CASES"):
        FILE.write_text(json.dumps(now, ensure_ascii=True, indent=0) + "\n")
    assert json.loads(FILE.read_text()) == now, "snippet_marks changed: port it to cli/src/snip.rs, then regenerate the file"
    assert sum(1 for c in now if c["marks"]) > 150 and sum(1 for c in now if len(c["marks"]) > 1) > 50   # the cases do exercise marks
