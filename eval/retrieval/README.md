# Retrieval evaluation and quality gate

Measures how well M6 (`services/kb`) finds the right idea cards, for every search mode
(`vector`, `keyword`, `hybrid`, `hybrid_rerank`), with Recall@5, Recall@10, MRR and nDCG@10.

| File | What it is |
|------|------------|
| `fixture_cards.jsonl` | 60 **synthetic** idea cards in 6 niches (fintech, edtech, devtools, health, restaurants, productivity), including near-miss distractors. Hand-written; not scraped. |
| `queries.jsonl` | Judged queries. `relevant_card_ids` refer to the fixture; `relevant_card_ids_live` refer to the real KB. |
| `metrics.py` | Pure metric functions (unit-tested in `test_metrics.py`). |
| `run_retrieval_eval.py` | Runs the evaluation and writes `eval/results/retrieval.json`. |
| `test_retrieval_gate.py` | CI gate: `hybrid_rerank` Recall@5 >= 0.70, and >= baseline - 0.03 when `eval/results/retrieval_baseline.json` exists. |

## Commands

```bash
pip install -r services/kb/requirements.txt -r requirements-dev.txt -e libs/contracts -e libs/common

# unit tests for the metrics (no models) + the gate (downloads the two models once)
pytest eval/retrieval -q

# full table over the fixture, in-process (kb's InMemoryRetriever + real models)
python eval/retrieval/run_retrieval_eval.py --fixture

# freeze the current numbers as the regression baseline (commit the file)
python eval/retrieval/run_retrieval_eval.py --fixture --write-baseline

# against the running KB (port-forward or compose: kb on 8106)
KB_URL=http://localhost:8106 python eval/retrieval/run_retrieval_eval.py --live
```

The CI `retrieval-gate` job should set `RETRIEVAL_GATE_REQUIRED=1`, so a missing
`sentence-transformers` install fails the job instead of skipping the gate.

## Query format

One JSON object per line:

```json
{"id": "qB01", "author": "B", "query": "…", "relevant_card_ids": ["card_xxxxxxxx"],
 "relevant_card_ids_live": [], "notes": "why the distractors are not relevant"}
```

* `id` — unique; Part A uses `qA01..qA10`, Part B uses `qB01..qB10`.
* `relevant_card_ids` — fixture card ids judged relevant (2–3 per query works best; Recall@5
  needs every relevant card in the top 5).
* `relevant_card_ids_live` — real KB card ids judged relevant (see below). Empty = query is
  skipped by `--live`.

## Part B: adding 10 more queries

1. If your queries need cards that are not in the fixture, add them to `fixture_cards.jsonl`
   (synthetic, realistic, with a unique `https://<name>.example.com` URL). The id must be
   `"card_" + sha1(url)[:8]`:
   `python -c "import hashlib,sys;print('card_'+hashlib.sha1(sys.argv[1].encode()).hexdigest()[:8])" https://foo.example.com`
   Add at least one near-miss distractor per query (same niche, different problem).
2. Append 10 lines `qB01..qB10` to `queries.jsonl`. Write the query the way a student would
   phrase the need — do not copy the card's wording.
3. Judge relevance **before** looking at system output: a card is relevant if a student asking
   the query would want to cite it as an existing solution or as evidence of the problem.
4. Run `pytest eval/retrieval -q`. If the gate still passes, refresh the baseline with
   `--write-baseline` and commit `eval/results/retrieval_baseline.json`.

## Judging live relevance (`relevant_card_ids_live`)

The live KB has thousands of scraped cards, so judge by pooling:

1. Run each query against the live KB in all four modes and pool the top 10 distinct cards:
   `curl -s localhost:8106/search -H 'content-type: application/json' -d '{"query":"…","k":20,"mode":"vector"}'`
   (repeat for `keyword`, `hybrid`, `hybrid_rerank`).
2. Open each pooled card (`GET /cards/{card_id}`) and mark it relevant or not, using the same
   rule as above. Two people should judge independently; resolve disagreements by discussion
   and note them in `notes`.
3. Put the relevant ids in `relevant_card_ids_live` and run
   `python eval/retrieval/run_retrieval_eval.py --live`.
4. Pooled judgements favour the systems that produced the pool; report this limitation next to
   the live numbers.

Note: the live KB changes after every ingestion (card ids are stable — they come from the
canonical URL — but new relevant cards may appear), so re-check the pool when the
`index_version` changes significantly.
