# Knowledge Base, Scouting, Analyst & Retrieval (M4–M7)

## 1. Live Scouting & Ingestion (`M4` → `M5` → `M6i` → `kb-db`)

All public fetches run exclusively through `services/tools` (M5), enforcing domain allow-lists, `robots.txt`, Redis token-bucket rate limits, response caching, and prompt-injection sanitisation. During live scraping (`2026-12-04`):

- **Allowed & collected sources:** Hacker News (`hn.algolia.com`), Y Combinator company index (`yc-oss.github.io`, `~11.0 MB` payload supported via per-domain `max_bytes: 25000000`, `timeout_s: 30` in `config/tools.yaml`), and GitHub public repositories (`api.github.com`, `--limit 400`).
- **Compliance block verified:** `reddit` (`www.reddit.com`) returned HTTP `403` (`robots_disallowed`) because `www.reddit.com/robots.txt` disallows automated scraping of those endpoints, demonstrating M5 enforcement without bypasses.
- **Reddit and Product Hunt through their official APIs (code changed 2026-12-07, not yet run live):** the Reddit scout now calls the official Data API (`oauth.reddit.com/r/<sub>/new`); M5 alone holds `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET`, gets an app-only OAuth token (client-credentials grant, cached in Redis) and attaches it. The Product Hunt scout was never switched on in Kubernetes, because it checked for `PRODUCTHUNT_TOKEN` in the scouts pod, which never receives that secret; both CronJobs now set a non-secret `*_ENABLED=1` flag instead. Covered by unit tests in `services/tools` and `services/scouts`; no live cards from either source yet (no API credentials were available when this was written).

| Source | Raw Fetched | Raw Written | Ingested (`added`) | Merged | Dropped | Errors | Drop Reasons |
|--------|-------------|-------------|--------------------|--------|---------|--------|--------------|
| `github` | 400 | 400 | 354 | 2 | 44 | 0 | `non_english: 44` |
| `yc` | 1,491 | 1,491 | 1,475 | 0 | 16 | 0 | `too_short: 16` |
| `hackernews` (`hn`) | 2,060 | 2,056 | 2,006 | 4 | 26 | 0 | `too_short: 26`, `duplicate_in_file: 19` |
| **Total / Re-run** | **3,951** | **3,947** | **3,835** | **6** | **86** | **0** | Idempotency pass: `added=0, updated=0, errors=0` |

Live `GET /stats/coverage` and `kb-db` table counts after ingestion:
- `cards_total`: **`3,835`** (`hackernews: 2,006`, `yc: 1,475`, `github: 354`). The drift report of 2026-12-05 (AgenticOps section) counts `3,994`: `159` cards were added between the two dates; which run added them is not recorded.
- `chunks_total`: **`3,954`** (350-word chunks with 50-word overlap, embedded with `BAAI/bge-small-en-v1.5`, 384-d)
- `card_sources`: **`4,901`** (tracks deduplicated/merged cross-source provenance)
- `freshness_30d_share`: **`1.0`**
- Snapshot artifact: `data/snapshots/kb.sql.gz` (`8.9M`, SHA-256 `6103c37cbd18e0c8852f04fc87ae0bbca0bc2c4dc9868d4f9eac3b9c4fe7e2dd`).

## 2. Niche Clustering, Trends & Gaps (`M7`)

Running `python -m src.cluster` against the `3,835` live cards logged `hdbscan: 0 clusters, 100% noise -> kmeans` and partitioned the corpus cleanly into **`9` niches (`noise: 0`)** and **`6` unmet-need gaps**:

| Niche ID | Top c-TF-IDF Name | Cards | 6-Mo Trend Slope | Status |
|----------|--------------------|-------|------------------|--------|
| `niche_f75c5083` | `ai / agents / agent` | 593 | `+0.151161` | `rising` |
| `niche_9c98e7ff` | `app / game / browser` | 512 | `+0.568199` | `rising` |
| `niche_0cbef5e8` | `ai / data / robots` | 468 | `-0.257143` | `saturated` |
| `niche_98cd565c` | `ai / native / agents` | 446 | `-0.114715` | `flat` |
| `niche_2a557621` | `comment / people / like` | 427 | `+0.258106` | `rising` |
| `niche_7cf5e9b9` | `comment / pay / just` | 406 | `+0.134400` | `rising` |
| `niche_b308d38d` | `code / github / rust` | 390 | `+0.533650` | `rising` |
| `niche_0adcd768` | `saas / topics / boilerplate` | 298 | `+0.429814` | `rising` |
| `niche_c28e5858` | `ai / local / open` | 295 | `+0.691493` | `rising` |

Sample `POST /features` for `"Automatic overdue invoice reminders for freelancers"` matched live card `card_afd6f3cb` (`"Free browser-only overdue invoice reminder generator (no signup)"`, cosine similarity `0.7796`), returning `n_sources: 40.0`, `n_platforms: 3.0`, `trend_growth: 0.691493`.

## 3. Retrieval Quality & Latency Comparison (`M6`)

Live testing exposed a PostgreSQL query defect in `services/kb/src/retrieval.py`: `PgRetriever.keyword_candidates` originally used `websearch_to_tsquery('english', :q)` which requires **all** non-stopword query words to match a single chunk (`AND`), yielding `0` keyword hits across all `10` queries (`qA01`–`qA10`) and causing `hybrid` to collapse into `vector`-only. Switching to stemmed `OR` matching (`replace(plainto_tsquery('english', :q)::text, ' & ', ' | ')::tsquery`) ranked with length-normalized `ts_rank(ch.tsv, ..., 1)` restored `10/10` lexical recall and distinct hybrid rankings.

### Fixture Set (`eval/results/retrieval_baseline.json`, all 20 hand-written queries `qA01`–`qA10`, `qB01`–`qB10`)

Re-run on 2026-12-07 (`python eval/retrieval/run_retrieval_eval.py --fixture --write-baseline`); the CI retrieval gate now compares against this 20-query baseline (the previous baseline had only the 10 `qA` queries).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 |
|------|----------|-----------|-----|---------|
| `vector` | 0.975 | 1.000 | 1.000 | 0.992 |
| `keyword` | 1.000 | 1.000 | 1.000 | 0.993 |
| `hybrid` | 1.000 | 1.000 | 1.000 | 0.994 |
| `hybrid_rerank` | 0.975 | 1.000 | 1.000 | 0.990 |

The only miss is `qA09` in `vector` and `hybrid_rerank` (one of its two relevant cards ranks 6–10). The fixture has 60 synthetic cards, so these numbers check ranking logic, not real-world recall.

### Live KB (`3,835` cards; `qA` queries only, 7 of 10 with true matches in the Dec 2026 snapshot)

The `qB01`–`qB10` queries have no live relevance judgements yet (`relevant_card_ids_live` is empty), so the live table still covers `qA` only; judging them needs a person and the running KB.

Pooled top-10 candidates per mode across `qA01`–`qA10` (`211` unique cards inspected via `GET /cards/{id}`): `qA02` (receipt photo scanner), `qA07` (at-home knee rehab), and `qA10` (async remote standups) had no direct product matches in the Dec 2026 HN/YC/GitHub crawl and remain `[]` without padding; the remaining `7` queries scored as follows:

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 | Server Cold Mean / Med (ms) | Wall Warm Mean (ms) |
|------|----------|-----------|-----|---------|-----------------------------|---------------------|
| `vector` | 0.612 | 0.736 | 0.719 | 0.635 | 331.4 / 287.0 | 16.8 |
| `keyword` | 0.602 | 0.650 | 0.675 | 0.591 | 125.1 / 112.5 | 14.5 |
| `hybrid` (RRF `k=60`) | 0.669 | 0.821 | 0.929 | 0.792 | 229.8 / 221.0 | 11.5 |
| `hybrid_rerank` (top-30 MiniLM) | **0.793** | **0.924** | **0.929** | **0.844** | 15,795.0 / 16,534.5 | 12.1 |
