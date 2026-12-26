"""encode.py: embed text on a client (a Mac: MPS; anything else: CPU). The hub never runs this.

The settings must be the vectors' own, or the cosine means nothing: for gemma-300m@806f5f90 they are relic4's
(agent-relic-v4 src/relic4/embed.py MODELS, PR #6 @b399119): doc_prompt "document", query_prompt "query",
max_seq 2048, L2-normalised. Query encoding is relic4's core.Relic.encode: SentenceTransformer, prompt_name "query" when
the model has it, normalize_embeddings=True. Needs the `embed` extra (sentence-transformers, torch); the model comes
from the local Hugging Face cache (HF_HUB_OFFLINE=1, as relic4).
"""
import os
from typing import TYPE_CHECKING, Iterable, TypedDict

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


class ModelSettings(TypedDict):
    name: str
    doc_prompt: str
    query_prompt: str
    max_seq: int


MODELS: dict[str, ModelSettings] = {"unsloth--embeddinggemma-300m@806f5f90": dict(name="unsloth/embeddinggemma-300m", doc_prompt="document",
                                                       query_prompt="query", max_seq=2048)}
_cache: dict[str, "SentenceTransformer"] = {}


def _model(model: str) -> "SentenceTransformer":
    if model not in MODELS:
        raise SystemExit(f"no local settings for {model} (have {', '.join(MODELS)})")
    if model not in _cache:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from sentence_transformers import SentenceTransformer
        dev = "mps" if torch.backends.mps.is_available() else "cpu"
        m = SentenceTransformer(MODELS[model]["name"], device=dev)
        m.max_seq_length = MODELS[model]["max_seq"]
        _cache[model] = m
    return _cache[model]


ANE_MODEL = {"unsloth--embeddinggemma-300m@806f5f90": "embeddinggemma:ane-w8a16"}
PROMPT = {"query": "task: search result | query: ", "document": "title: none | text: "}   # gemma's own prompt strings


class AneUnreachable(RuntimeError):
    """Nothing answers at the ANE service's address."""


def ane_url() -> str:
    """Where the ANE service answers: RELIC5_ANE_URL, else `ane_url` under [embed] in ~/.config/relic5/config.toml, so that
    every command finds it, not only a shell that has the variable; else ANEEmbedBar's own port."""
    from .worker import policy
    return (os.environ.get("RELIC5_ANE_URL") or policy()["ane_url"]).rstrip("/")


def encode_ane(texts: list[str], model: str, kind: str = "query", batch: int = 64) -> list[list[float]]:
    """The same model on the Neural Engine, over ANEEmbedBar's /api/embed. The prompt is sent in the text (the engine
    takes raw input); w8a16 weights, so whether these vectors may share model@hash is decided by `relic5 embed --probe
    --engine ane`, never assumed."""
    import json, math, urllib.error, urllib.request
    out: list[list[float]] = []
    url = ane_url()
    for i in range(0, len(texts), batch):
        body = {"model": ANE_MODEL[model], "input": [PROMPT[kind] + t for t in texts[i:i + batch]]}
        req = urllib.request.Request(f"{url}/api/embed", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            got = json.load(urllib.request.urlopen(req, timeout=300))["embeddings"]
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError as ex:   # as it is, the command line would call it "hub unreachable"
            raise AneUnreachable(f"the ANE service does not answer at {url} ({ex.reason}); its address is ane_url under [embed] "
                                 "in ~/.config/relic5/config.toml, or RELIC5_ANE_URL") from None
        for v in got:
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
    return out


# What an embedder's /health calls the space of its vectors, when they may be compared with the hub's (parity p05 0.997)
ANE_SPACE = {"unsloth--embeddinggemma-300m@806f5f90": "embeddinggemma:coreml-w16-49b46b09799cb9f2530243ccf833799336790fedb034c32df5c5b09b361ea302"}


def encode_running(texts: list[str], model: str) -> list[list[float]]:
    """Queries, by the embedder that runs on this Mac already (#538, #541): it has the model in memory, and nothing is loaded
    here. The address that is set comes first, then the two ports that ANEEmbedBar and ane-embed use. Only one whose /health
    names the vector space of the stored vectors is asked; RuntimeError says why there was none."""
    import json, math, urllib.request
    open_ = urllib.request.build_opener(urllib.request.ProxyHandler({})).open   # the words of a search go through no proxy
    why: list[str] = []
    for url in dict.fromkeys((ane_url(), "http://127.0.0.1:11435", "http://127.0.0.1:11445")):
        try:
            with open_(f"{url}/health", timeout=3) as r:
                space = json.load(r).get("vector_space_identity")
            if space != ANE_SPACE.get(model):
                why.append(f"{url} makes other vectors ({str(space)[:60]})")
                continue
            body = {"model": ANE_MODEL[model], "input": [PROMPT["query"] + t for t in texts]}
            with open_(urllib.request.Request(f"{url}/api/embed", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}), timeout=20) as r:
                got = json.load(r)["embeddings"]
            sizes = [math.sqrt(math.sumprod(v, v)) for v in got]
            if len(got) != len(texts) or not all(0 < n < math.inf for n in sizes):
                raise ValueError("no vector for each text")
            return [[x / n for x in v] for v, n in zip(got, sizes)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as ex:
            why.append(f"{url}: {getattr(ex, 'reason', None) or ex}")
    raise RuntimeError("no embedder on this Mac answers: " + "; ".join(why))


def encode(texts: Iterable[str], model: str, kind: str = "query", engine: str | None = None) -> list[list[float]]:
    """-> list of unit vectors (lists of float). kind = query | document; engine = mps (sentence-transformers here,
    the default) | ane (ANEEmbedBar on this Mac) | ane2 (Neural Engine + GPU in-process, ane2.py; its mode from
    RELIC5_ANE2_MODE, split by default) | ane2-ane, ane2-gpu, ane2-split, ane2-queue (ane2 with that mode: ane2-ane =
    ANEEmbedBar's packages on the Neural Engine in this process, no app, no port, no GPU; ane2-queue = both engines take
    the next batch from one shared counter) | running (queries only: whichever embedder is up on this Mac). RELIC5_ENGINE sets the default."""
    engine = engine or os.environ.get("RELIC5_ENGINE", "mps")
    if engine == "ane2" or engine.startswith("ane2-"):
        from . import ane2
        return ane2.encode(list(texts), model, kind, mode=engine[5:] or None)
    if engine == "running":
        if kind != "query":
            raise ValueError("engine running is for queries: `relic5 embed` compares an engine with the stored vectors first")
        return encode_running(list(texts), model)
    if engine == "ane":
        return encode_ane(list(texts), model, kind)
    m = _model(model)
    p = MODELS[model]["query_prompt" if kind == "query" else "doc_prompt"]
    # prompt_name=None is encode's own default (its default prompt), the same as not passing it
    return [v.tolist() for v in m.encode(list(texts), normalize_embeddings=True, batch_size=64,
                                         prompt_name=p if p in (m.prompts or {}) else None)]
