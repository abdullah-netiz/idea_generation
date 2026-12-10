# Knowledge Base, Scouting, Analyst & Retrieval (M4–M7)

## 1. Sources and Ingestion

All fetches go through M5 (domain allow-list, `robots.txt`, Redis token-bucket rate limits, response cache, injection sanitiser); scouts hold no credentials.

| Source | Access | Cards (2026-12-10) |
|---|---|---:|
| dev.to | Forem API, keyless; 7 tags, up to 3 pages each, daily CronJob | 4,617 |
| Hacker News | Algolia search API (stories and "why is there no…" comments) | 3,025 |
| GitHub | REST search API; `6.5 s` between requests (no token = 10 requests/min) | 2,802 |
| Product Hunt | GraphQL API v2 (`POST`; M5 allows GraphQL only for hosts marked `graphql: true`; token stays in M5) | 1,744 |
| YC company index | `yc-oss.github.io` JSON (`11 MB`, per-domain size limit) | 1,475 |
| Reddit | official Data API via M5-held OAuth credentials: coded and unit-tested, **not run** (no credentials) | 0 |

Scraping `www.reddit.com` directly was refused by M5 (`403 robots_disallowed`), as intended. Ingestion (M6i) normalises, drops non-English and too-short items, de-duplicates by URL, name and embedding, chunks (350 words, 50 overlap), embeds with `BAAI/bge-small-en-v1.5` and upserts idempotently: re-running on the same files gives `added=0, updated=0`.

**Growth:** `3,835` cards (2026-12-04) → `6,605` (12-07, dev.to and Product Hunt added) → `11,002` (scheduled jobs 12-08/09) → **`13,663`** after the 2026-12-10 refresh (last ingestion: `4,837` items, `2,437` added, `12` updated, `212` dropped, `0` errors), `13,844` chunks; `13,661` after deleting two test cards. Snapshot `data/snapshots/kb.sql.gz` (`30 MB`, SHA-256 `eb1af2d3…`), release asset. `8,001` cards are dated 2026-12, because scouts ask for the newest posts.

## 2. Niches, Trends and Gaps (M7)

`analyst-cluster` on `13,663` cards: HDBSCAN found 2 clusters and 80% noise, so it fell back to K-Means: **17 niches, 49 gaps** (33 min on one CPU core). Largest niches: `topics / windows / automation` (1,430), `agent / ai / agents` (1,204), `time / claude / people` (966), `ssh / server / rust` (954), `app / free / iphone` (904); also `finance / trading / fintech` (576), `game / games / play` (572), `video / audio` (558). **All 17 are labelled `rising`, which is an artefact:** most cards were collected in the last weeks, so every niche's monthly count jumps at the end. Three niches are near-duplicates (`ai / agent(s)`) and many gaps are Hacker News comment fragments. Trends need back-filled history or per-month normalisation before they mean anything (Limits). Example of `POST /features` (2026-12-04 KB): *"automatic overdue invoice reminders for freelancers"* matched a live card at cosine `0.78`, with `40` sources on `3` platforms.

## 3. Retrieval (M6)

Hybrid search: pgvector HNSW and Postgres `tsvector` candidates fused by RRF (`k=60`), optionally reranked by `cross-encoder/ms-marco-MiniLM-L-6-v2` over the top 30. Live testing found that `websearch_to_tsquery` (all words must match) gave `0` keyword hits on every natural query; a stemmed OR query with length-normalised `ts_rank` fixed it.

**Fixture set** (60 synthetic cards, all 20 hand-written queries; CI gate baseline): Recall@5 / MRR / nDCG@10 = vector `0.975 / 1.000 / 0.992`, keyword `1.000 / 1.000 / 0.993`, hybrid `1.000 / 1.000 / 0.994`, hybrid+rerank `0.975 / 1.000 / 0.990`. This checks the ranking logic, not real recall.

**Live KB** (`3,835` cards, 2026-12-04; `qA01`–`qA10`, judged by pooling the top 10 of every mode, `211` cards read; 3 queries had no true match and are left empty):

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 | Server latency, cold mean (ms) |
|---|---:|---:|---:|---:|---:|
| vector | 0.612 | 0.736 | 0.719 | 0.635 | 331 |
| keyword | 0.602 | 0.650 | 0.675 | 0.591 | 125 |
| hybrid | 0.669 | 0.821 | 0.929 | 0.792 | 230 |
| hybrid + rerank | **0.793** | **0.924** | **0.929** | **0.844** | 15,795 (CPU) |

Rerank gives the best ranking but costs ~16 s on CPU, so internal agent searches use `hybrid` (~1.1 s) and only the challenge path reranks. `qB01`–`qB10` still need live relevance judgements by a person. Full tables and every ingestion run: `docs/report/details/kb.md`.
