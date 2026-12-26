# Embed engines compared: m5 (ANE + GPU) vs gb300

Measured 2026-10-29 on m5 (Apple M5 Max) and gb300 (NVIDIA GB300). The model is embeddinggemma-300m
(`unsloth--embeddinggemma-300m@806f5f90`). The texts are 2,252 real chunks the hub was missing that morning (median
356 characters). The "×9" rows are the same chunks nine times over (20,268), to see how each engine scales.

## Answer

| backlog | fastest | why |
|---|---|---|
| up to ~2,500 chunks (a day's increment) | `ane2` on m5 | as fast as gb300 end to end, no network, the text stays on m5 |
| more than ~2,500 | `gb300` | 4× faster at 20k; its fixed cost (ssh, upload, model load) is spread over more texts |

The `auto` policy follows this: `backlog_gb300 = 2500` in `worker.py` (it was 50,000).

## The hub's own list (#444)

A hub that embeds by itself (docs/IMPORT.md, "After the push") calls only embedders that are registered on it:

```sh
relic5 embedders add m6-ane http://127.0.0.1:11445 --model embeddinggemma:ane-w8a16
relic5 embedders ls            # up or down, texts/s, last used, parity
relic5 embedders check [name]  # compare its vectors with the stored ones again
relic5 embedders rm m6-ane
```

- One is taken only when it answers `POST /api/embed` as Ollama does, and its vectors match those of the store (p05 > 0.99 of up to
  200 texts); exit 3 = refused. The hub compares again once a day.
- **The texts of messages are sent there**, so only this machine or the tailnet is allowed.
- The hub uses the first one of the list that is good and answers. The file is `~/.config/relic5/embedders.json`.
- `relic5 embed` by hand does not read this list; its engines are those of the policy above.

## Speed (texts/s)

| engine | 2,252 chunks | 20,268 chunks | what is timed |
|---|---|---|---|
| `mps`-style GPU alone, m5 | 83.7 | | model loaded, encode only |
| ANE alone, m5 (ANEEmbedBar packages) | 99.1 | | model loaded, encode only |
| `ane2` split, ANE share 0.7, m5 | 150.7 (151.6 / 151.9 / 151.1 earlier) | 146.2 | model loaded, encode only |
| `gb300` through `relic5 embed --engine gb300` | 151.4 | 620.0 | end to end: ssh, upload, model load, encode, rsync back |
| gb300 with the model already loaded | 280.7 / 368.4 | 654.9 / 743.9 | encode only, two runs each |

- **gb300 against the m5.** With the model already loaded, gb300's GPU is 2.4–5× faster. Through relic5's real path it also reloads the model on every call, which makes it a tie at 2,252 chunks.
- **ane2's ANE share.** Ten split runs were measured: 0.3 gave 134.6; 0.5 gave 101.0 / 137.3 / 191.9; 0.6 gave 174.6 / 137.9; 0.7 gave 151.6 / 151.9 / 151.1; 0.8 gave 131.5 / 132.1. 0.7 has the best mean and is the steadiest, so it is the default (`RELIC5_ANE2_SHARE` overrides it).

## Same vectors?

| comparison | n | min | p05 | mean |
|---|---|---|---|---|
| `ane2` split vs the hub's stored vectors (made on gb300) | 140 | 0.9979 | 0.9984 | 0.9995 |
| `ane2` ANE share alone vs stored | 140 | 0.9974 | 0.9980 | 0.9990 |
| `ane2` GPU share alone vs stored | 140 | 0.9949 | 0.9999 | 0.9999 |
| `ane2` vs `gb300` on the 2,252 chunks | 2,252 | 0.9972 | 0.9984 | 0.9992 |
| `relic5 embed --probe --engine ane2` on merged main | 68 | 0.9971 | 0.9974 | |
| `relic5 embed --probe --engine mps` on merged main | 68 | | 0.9982 | |

Every engine clears the parity gate (p05 > 0.99), so all of them write into the same `model@hash`.

## Queries: one text at a time (measured 2026-12-08)

Since 2026-12-26 (#538, #541) the first query engine is `running`: the embedder that is up on this Mac and has the model in
memory. The helper loads a model of its own only when none answers. What follows is about the engines after it.

A semantic `relic_search` embeds its query inside the `relic5-core mcp` process, one text per call, with the `query`
engines of the policy in order. Before this change the first one was `ane`, the ANEEmbedBar app on 11435, which has not
run since 2026-10-26, so every query ran on `mps`. The engine `ane2-ane` runs ANEEmbedBar's packages in that process
instead. A query is one short text, and the 32-token package has 64 rows, so it pays for 64 texts. A batch-1 package of
the same model (same int8 recipe, one row) is what makes the Neural Engine worth it:

| one query on | p50 ms | p95 ms | what runs |
|---|---|---|---|
| `ane2-ane` + batch-1 packages | 2.7 | 5.4 | 1 row on the Neural Engine |
| `ane2-ane`, no batch-1 packages | 94.8 | 103.9 | 1 of the 64 rows of the 32-token package |
| `ane2-gpu` | 23.8 | 79.8 | ane2's torch module on the GPU |
| `mps` (sentence-transformers) | 37.3 | 84.6 | the path every query took before |

- **Next to an LLM on the GPU** (MLX Qwen3-4B 4-bit, both for the same 30 s): one query took 3.7 ms on the
  batch-1 package and 80.8 ms on `mps`; the LLM made 73.9 and 69.4 tokens/s.
- **Nearly the same results, not identical.** relic5's eval sets (`tests/eval`: semantic.json, 6 queries, and the
  paraphrase and known sets `generate.py` builds from the local hub, 20 and 200 queries) find the wanted session in the
  top 10 for 121 of 226 queries with an `mps` query vector and 118 with an ANE one, one fewer in each set, MRR lower in
  each set; `ane2-gpu` matches `mps` on every number. The ANE vector is 0.9978–0.9995 cosine from the `mps` one (the
  packages are int8 weights, 16-bit activations; the GPU half of ane2 is float32), enough to move a few hits out of the
  top 10. The batch-1 package gives the 64-row package's vector (cosine 1.0000). Query by query, each engine run twice on the same 226 queries: every rank repeated
  exactly; mps found 7 queries the ANE vector missed and the ANE vector 4 that mps missed; of the 114 both found, 104
  kept the same rank, 4 ranked better on the ANE and 6 worse.
  If that is too many, put `mps` first: `[embed] query = ["mps"]` in `~/.config/relic5/config.toml`.
- **An ANE service on another port or machine:** `[embed] ane_url = "http://127.0.0.1:11445"` in the same file (the default is
  `http://127.0.0.1:11435`). `RELIC5_ANE_URL` wins over it, but only in a shell that has it.
- **Memory of one MCP process:** with `mps`, every MCP process that has embedded a query holds the model on the GPU,
  1,193 MB of GPU memory each (on m5 at one moment: 4 of 24 relic5 MCP processes, 4,772 MB together). The batch-1 ANE
  package holds none.
- **The first query of a fresh process** (a probe run several times in a row): building the `ane2` engine (tokenizer,
  `import coremltools`) took 26.3 s in the first process and 5.5–5.8 s in the next ones (the first one's extra 20 s was
  not traced); loading the 32-token batch-1 package and embedding the query then took 0.17–0.37 s. Process start to
  first vector after the first process: 5.8 s on the ANE, 6.3–6.5 s on `mps` (which loads the model onto the GPU). A
  package's first load ever compiles it for the Neural Engine: 12.1 s for the 64-token and 16.2 s for the 128-token
  batch-1 package on m5. A later process loaded all three and embedded one text with each in 0.9 s, consistent with
  macOS keeping the compiled program between processes.
- **Without the batch-1 packages** a lone query in mode `ane` refuses at once (`RuntimeError`), so the policy goes on to
  `ane` and then `mps`: a Mac without them is never slower than before.

### Build the batch-1 packages

ane-oracle's converter, the same recipe as ANEEmbedBar's packages, one row:

```
cd /tmp && uv run --no-project --python 3.12 --with sentence-transformers==6.2.0 --with torch==2.14.1 \
  --with transformers==5.20.2 --with coremltools==9.0 --with pillow \
  python <ane-oracle>/tools/ane-embed/convert_gemma1.py --model unsloth/embeddinggemma-300m \
  convert --buckets 32x1,64x1,128x1 --out <dir>
Q=~/Library/Application\ Support/ANEEmbed/embeddinggemma-w16/query; mkdir -p "$Q"
for s in 32 64 128; do
  xcrun coremlcompiler compile <dir>/eg1-w16-${s}x1.mlpackage <dir>
  mv <dir>/eg1-w16-${s}x1.mlmodelc "$Q/${s}x1.mlmodelc"
done
```

Each package is 98 MB; on m5 the 32- and 64-token ones took 66 s and 88 s to convert. `RELIC5_ANE2_QUERY=<dir>`
points ane2 at another folder. A query longer than 128 tokens uses the 2,048-slot packages, as before.

## Indexing while the GPU serves an LLM, and mode `queue` (measured 2026-12-08)

m5's hub indexes with `ane2` split 0.7 (`small = big = "ane2"`). Two things changed since 2026-10-29: the two engines
now run at about the same speed on this machine, and the GPU may be serving an LLM while relic5 embeds. Measured with
ane2's own code on 2,048 book chunks of ~400 characters, in 30 s windows, three rounds in rotated order, median; the
GPU was about 91 % busy with other work throughout, so read ratios, not peaks. Two ways:

- **Whole calls** (`encode()` with 1,024 texts at a time, again and again, as `relic5 embed` calls it with its backlog;
  only calls that ended inside the window count). `split`, `ane` and `gpu` ran alpha's code, `queue` this branch's.
- **Batch by batch** (an earlier run that timed ane2's engines one batch at a time; its `split` called `encode()` on
  256-text slices, and its shared queue was a harness of the same design as mode `queue`, not this branch's code).

| embeddings, texts/s (median of 3) | whole calls, alone | whole calls, beside an LLM on the GPU (texts/s · LLM tok/s) | batch by batch, alone |
|---|---|---|---|
| ANE only (`ane2-ane`) | 127.5 | 107.2 · 50.4 | 123.3 |
| GPU only (`ane2-gpu`) | 103.5 | not run | 106.6 |
| split 0.7 (`ane2`, today) | 174.6 | 121.9 · 26.5 | 134.1 |
| queue (`ane2-queue`) | 196.1 | 154.0 · 54.2 | 194.6 |

The LLM is Qwen3-4B (MLX 4-bit; 100.5 tok/s alone in the same rounds, 61.1 / 101.8 / 100.5).

- **Alone, the queue was ahead of split**: whole calls 214.4 / 196.1 / 178.1 against 171.3 / 174.6 / 177.8 (1.12x on the medians; the
  third round a tie), batch by batch 194.6 / 188.4 / 213.0 against 107.1 / 158.6 / 134.1 (1.45x, every round).
- **Why split loses when the GPU is free.** A call ends when both shares are done. With the engines at about the same
  speed, 70 % of the batches on the ANE take about twice as long as 30 % on the GPU, so the GPU finishes and waits. In
  the 2026-12-08 02:15 refresh (36,203 chunks), a `sample` of the GPU process found its main thread in `far.result()`
  in all 7,191 samples. Mode `queue` needs no share: each engine takes the next batch when it is free, longest first.
- **Beside an LLM on the GPU no order held in every round.** Whole calls, embeddings · LLM tok/s per round:
  split 148.2 · 57.6, 91.5 · 25.0, 121.9 · 26.5; queue 99.0 · 22.9, 154.0 · 54.2, 167.4 · 60.1; ANE only
  110.9 · 69.8, 72.2 · 43.7, 107.2 · 50.4. The queue was ahead of split on both counts in rounds 2 and 3 and behind on
  both in round 1, and the batch-by-batch run showed the same pattern. The GPU LLM alone swung 61.1 / 101.8 / 100.5 tok/s with
  the other work on the GPU, so measure on your own machine before picking.
- **With the LLM on the ANE** (anemll ctx1024, 16.5 tok/s alone, batch by batch): embeddings on the GPU kept it at
  14.9 tok/s, embeddings on the ANE cut it to 4.5, in every round.
- These calls held 1,024 texts so that a 30 s window fits several; the 02:15 refresh made one call of 36,203.
- **Again after a reboot (06:16 to 06:37), with the load recorded.** The same script; load1 at each run fell from a
  median of 29.4 to 9.9, while the GPU stayed about 90 % active with other work (87.6 / 96.3 / 89.8 % during the
  ANE-only runs, 93.0 / 94.7 / 91.7 % before). Alone: queue 245.0 (253.4 / 245.0 / 221.4), split 190.4
  (191.4 / 190.4 / 181.8), ANE only 134.4, GPU only 131.3; the queue led in every round (1.29x), and split sat at its
  ceiling, min(134.4 / 0.7, 131.3 / 0.3) = 192. The GPU LLM alone held 119.2 / 129.1 / 123.0 tok/s. Beside it, ANE only
  kept the LLM at 114.5 tok/s (93 %; 114.5 / 142.7 / 105.8, the most in every round) at 120.9 texts/s; split 179.9 · 76.1
  (62 %), queue 183.6 · 62.1 (50 %), and those two still alternated (split ahead in rounds 1 and 2, the queue in round
  3, when load1 rose to 19 to 24). So with a low CPU load and an LLM on the GPU, `ane2-ane` leaves the LLM the most;
  at load ~29 no mode did. Record the load with every timing.

The default stays `split`; `RELIC5_ANE2_MODE=queue` or `small`/`big = "ane2-queue"` in `~/.config/relic5/config.toml`
selects the queue.

## Things found on the way

- **Plain Gemma does not run in float16.** The residual stream peaks at 161,809 in layer 23, above float16's maximum of 65,504. In float16 all 152 test texts came out NaN.
- **An exact fp16 fix works on CPU and GPU but not on the ANE.**
  - The fix runs the residual stream at 1/16 and pre-scales each RMSNorm by its input's max, with eps scaled to match. In float16 on CPU and GPU that gives cos p05 0.99965.
  - On the ANE hardware the same graph reached only p05 0.9886. Rescale size, the norm patch and where pooling runs were each ruled out.
  - ANEEmbedBar's ANE-native graph (1×1 conv, per-head einsum) gives p05 0.99928 on the same texts, so `ane2` loads those packages.
- **`--engine gb300` had never completed.** relic4 rsyncs each shard into `RELIC4_ROOT/vec/_cache/<model@hash>/`, and relic5 never created that folder, so every run failed at the rsync after gb300 had done the work. Fixed in #265.

## Reproduce

```
relic5 embed --probe --engine ane2          # parity against stored vectors (reads the hub only)
relic5 embed --engine ane2 --limit 5000     # m5: ANE + GPU, ANE share 0.7
relic5 embed --engine gb300                 # gb300 over ssh
```

PRs: #259 (engine `ane2`), #265 (gb300 fix), #266 (policy threshold + this report), and the branch
`ane2-query-in-process` (the Queries and `queue` sections).
