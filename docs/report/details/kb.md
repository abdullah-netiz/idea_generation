# Knowledge Base, Scouting, Analyst & Retrieval (M4–M7)

## 1. Live Scouting & Ingestion (`M4` → `M5` → `M6i` → `kb-db`)

All public fetches run exclusively through `services/tools` (M5), enforcing domain allow-lists, `robots.txt`, Redis token-bucket rate limits, response caching, and prompt-injection sanitisation. During live scraping (`2026-12-04`):

- **Allowed & collected sources:** Hacker News (`hn.algolia.com`), Y Combinator company index (`yc-oss.github.io`, `~11.0 MB` payload supported via per-domain `max_bytes: 25000000`, `timeout_s: 30` in `config/tools.yaml`), and GitHub public repositories (`api.github.com`, `--limit 400`).
- **Compliance block verified:** `reddit` (`www.reddit.com`) returned HTTP `403` (`robots_disallowed`) because `www.reddit.com/robots.txt` disallows automated scraping of those endpoints, demonstrating M5 enforcement without bypasses.
- **Reddit and Product Hunt through their official APIs (code changed 2026-12-07):** the Reddit scout calls the official Data API (`oauth.reddit.com/r/<sub>/new`); M5 alone holds `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET`, gets an app-only OAuth token (client-credentials grant, cached in Redis) and attaches it. The Product Hunt scout was never switched on in Kubernetes, because it checked for `PRODUCTHUNT_TOKEN` in the scouts pod, which never receives that secret; both CronJobs now set a non-secret `*_ENABLED=1` flag instead.
  - **Product Hunt: live since 2026-12-07.** The Product Hunt API v2 is GraphQL and only answers `POST` (a `GET` returned `404`), so M5 gained a GraphQL mode: `POST /fetch` accepts `graphql: {query, variables}` for `kind=json`, only for hosts marked `graphql: true` in `config/tools.yaml` (`api.producthunt.com` only; any other host gets `403 graphql_not_allowed`), caches on a hash of the query, and refuses a redirected GraphQL `POST`. The developer token stays in M5. First live run: `500` posts fetched, `493` written.
  - **Reddit: not run.** No Reddit API credentials were available (Reddit's Data API needs an approved app). The `scout-reddit` CronJob stays in the manifests and will fail until `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET` are set.
- **dev.to (new third public source, 2026-12-07):** `services/scouts/src/sources/devto.py` reads the free, keyless Forem API (`https://dev.to/api/articles?tag=<tag>&per_page=100&page=<n>`, `robots.txt` honoured, `dev.to` in the M5 allow-list) for the tags `startup, saas, sideprojects, productivity, webdev, showdev, discuss` (`config/sources_config.yaml`, up to 3 pages per tag), keeps articles newer than the `since` window, de-duplicates by id, and writes `kind="post"` cards with tags, comment count and reading time. CronJob `scout-devto` runs daily at `04:15`. `devto` was added to the `Card` source enum, the JSON schemas and the ingestion source list. First live run: `1,896` articles. The guide's "at least 3 sources" is now met by Hacker News, dev.to and Product Hunt (plus the YC index and GitHub).

| Source | Raw Fetched | Raw Written | Ingested (`added`) | Merged | Dropped | Errors | Drop Reasons |
|--------|-------------|-------------|--------------------|--------|---------|--------|--------------|
| `github` | 400 | 400 | 354 | 2 | 44 | 0 | `non_english: 44` |
| `yc` | 1,491 | 1,491 | 1,475 | 0 | 16 | 0 | `too_short: 16` |
| `hackernews` (`hn`) | 2,060 | 2,056 | 2,006 | 4 | 26 | 0 | `too_short: 26`, `duplicate_in_file: 19` |
| **Total / Re-run** | **3,951** | **3,947** | **3,835** | **6** | **86** | **0** | Idempotency pass: `added=0, updated=0, errors=0` |

**Second ingestion (2026-12-07, job `ingestion-now`, `ingest-20261207T135734-2b3378`):** 3 new raw files (dev.to, Product Hunt and the scheduled Hacker News run), `4,449` items: `2,770` added, `12` updated, `1,598` unchanged, `5` merged, `50` dropped (`non_english 24`, `too_short 26`; `13` duplicates inside a file), `0` errors. `GET /stats/coverage` afterwards:

| Source | Cards |
|---|---:|
| `hackernews` | 2,414 |
| `devto` | 1,874 |
| `yc` | 1,475 |
| `producthunt` | 488 |
| `github` | 354 |
| **Total** | **6,605** (`6,736` chunks, `freshness_30d_share 1.0`) |

The 2026-12-07 evaluation runs (Verdict §6) were made before this ingestion, on the `3,835`-card KB below, so they are comparable with each other (6,605 − 2,770 = 3,835). Of the 2026-12-07 UI checks (UI §2), the invoice-chaser runs started while this ingestion was finishing (13:59–14:00 UTC) and the textbook-marketplace run (U6–U8) after it. The KB snapshot file and the niche clustering in §2 have not been regenerated for the new cards. (Both were regenerated on 2026-12-10, see below.)

**Refresh on 2026-12-10.** The scheduled scouts and ingestion of 2026-12-08/09 had brought the KB to `11,002` cards (`devto 3,603`, `hackernews 2,800`, `github 1,875`, `yc 1,475`, `producthunt 1,249`) before the laptop restart stopped the node for about 18 hours. After recovery (Platform §6):

| Step | Run | Result |
|---|---|---|
| Ingestion | `ingest-20261210T061848-603593` | `224` added, `14` updated, `0` errors → `11,226` cards |
| Scouts (manual runs of the CronJobs) | `scout-*-manual-12100704` | dev.to `1,879` fetched / written; Product Hunt `500` / `500`; Hacker News `2,060` fetched, `0` new (already in that day's file); GitHub `2,457` / `2,457` (`0` errors, `6.5 s` between requests without a token) |
| Ingestion | `ingest-20261210T070816-ba8feb` | `4,837` items: `2,437` added, `12` updated, `2,148` unchanged, `12` merged, `212` dropped (`non_english 210`, `too_short 2`), `0` errors |
| Coverage | `GET /stats/coverage` | **`13,663` cards**, `13,844` chunks: `devto 4,617`, `hackernews 3,025`, `github 2,802`, `producthunt 1,744`, `yc 1,475` |
| Test cards removed | after the poisoned-page check (UI §2) | the two `example.com/poison-test-*` cards deleted → **`13,661` cards** |
| Snapshot | `scripts/snapshot_kb.sh` | `data/snapshots/kb.sql.gz`, `30 MB`, SHA-256 `eb1af2d3c576d3acc467fa6a5373f8013d7940af40cb45ab14e9d0ec9bd75c2e` (not in git; it still lists the two test files in `ingestion_files`, without their content) |

`8,001` of the `13,663` cards are dated 2026-12: the scouts ask for the newest posts, so the KB is heavily weighted to the collection month. Files: `eval/results/runs/2026-12-10/kb_coverage.json`, `drift_report.md`, `niches_gaps.json`.

First ingestion (2026-12-04): live `GET /stats/coverage` and `kb-db` table counts after ingestion:
- `cards_total`: **`3,835`** (`hackernews: 2,006`, `yc: 1,475`, `github: 354`). The drift report of 2026-12-05 (AgenticOps section) counts `3,994`: `159` cards were added between the two dates; which run added them is not recorded.
- `chunks_total`: **`3,954`** (350-word chunks with 50-word overlap, embedded with `BAAI/bge-small-en-v1.5`, 384-d)
- `card_sources`: **`4,901`** (tracks deduplicated/merged cross-source provenance)
- `freshness_30d_share`: **`1.0`**
- Snapshot artifact: `data/snapshots/kb.sql.gz` (`8.9M`, SHA-256 `6103c37cbd18e0c8852f04fc87ae0bbca0bc2c4dc9868d4f9eac3b9c4fe7e2dd`).

## 2. Niche Clustering, Trends & Gaps (`M7`)

### 2.1 Current clustering (2026-12-10, `13,663` cards)

`analyst-cluster` (manual run, `33 min` at one CPU core) logged `hdbscan: 2 clusters, 80% noise -> kmeans` and produced **`17` niches (`noise: 0`) and `49` gaps**:

| Niche ID | Top c-TF-IDF terms | Cards | 6-mo trend slope | Status |
|---|---|---:|---:|---|
| `niche_8cdd9ef6` | `topics / windows / automation` | 1,430 | `+0.491` | `rising` |
| `niche_b9c33d64` | `agent / ai / agents` | 1,204 | `+0.324` | `rising` |
| `niche_e811198c` | `time / claude / people` | 966 | `+0.829` | `rising` |
| `niche_6c61fb92` | `ssh / server / rust` | 954 | `+0.738` | `rising` |
| `niche_4a319f08` | `comment / like / just` | 917 | `+0.370` | `rising` |
| `niche_7f48f1ae` | `app / free / iphone` | 904 | `+0.798` | `rising` |
| `niche_ddd1f733` | `ai / agents / teams` | 838 | `+0.427` | `rising` |
| `niche_a781e3ff` | `ai / agent / agents` | 818 | `+0.809` | `rising` |
| `niche_324ca449` | `website / site / page` | 769 | `+0.819` | `rising` |
| `niche_52110771` | `ai / models / data` | 675 | `+0.112` | `rising` |
| `niche_16497f7f` | `price / free / pricing` | 667 | `+0.830` | `rising` |
| `niche_01e0e323` | `pdf / image / browser` | 657 | `+0.806` | `rising` |
| `niche_056eaa3f` | `startups / saas / startup` | 592 | `+0.839` | `rising` |
| `niche_164511c4` | `finance / trading / fintech` | 576 | `+0.618` | `rising` |
| `niche_f3b09b18` | `game / games / play` | 572 | `+0.754` | `rising` |
| `niche_2d58b35f` | `ai / open / agents` | 566 | `+0.769` | `rising` |
| `niche_f3b625e7` | `video / audio / videos` | 558 | `+0.779` | `rising` |

**These trend labels should not be read as market trends.** Every niche is `rising` because most cards were collected in the last weeks (see §1), so every niche's monthly count jumps at the end of the window. A fair trend needs either a back-filled history or counts normalised by the total collected per month. Several niches are near-duplicates (three `ai / agent(s)` clusters), and the gaps are noisy: many come from Hacker News comments (*"Comment on: Microplastics in household dust…"*), so the gap list needs filtering before it is shown as "unmet needs".

**Drift (`drift` job, 2026-12-10 07:11 UTC):** compared with the report of 06:30 the same day, niche coverage grew (e.g. `ai` `2,137 → 2,613`, `ai-agents` `390 → 529`). The verdict PSI is `n/a (insufficient_data)`: all `132` stored verdicts are from the last 7 days, so the 28-day baseline window is empty.

### 2.2 First clustering (2026-12-04, `3,835` cards)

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
