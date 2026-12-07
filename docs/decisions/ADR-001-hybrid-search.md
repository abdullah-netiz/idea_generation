# ADR-001: Hybrid search with reranking for the knowledge base

| Field | Content |
|-------|---------|
| **Status** | Accepted |
| **Author** | Member A |
| **Context** | Every score and claim must cite evidence ids from M6. Idea text mixes exact product names ("Notion", "Zapier"), which embeddings handle poorly, with paraphrased problems ("exporting is painfully slow"), which keyword search misses. |
| **Options** | (1) vector only (pgvector), (2) keyword only (Postgres full-text `tsvector`), (3) hybrid: vector + keyword fused with Reciprocal Rank Fusion, then a cross-encoder reranker. |
| **Decision** | (3) Hybrid with reranking, in one Postgres instance (`pgvector` + generated `tsvector` column): top-50 from each retriever → RRF (k = 60) → `cross-encoder/ms-marco-MiniLM-L-6-v2` reranks the top 30. Embeddings: `BAAI/bge-small-en-v1.5` (384-d, CPU). |
| **Why** | Measured with `eval/retrieval/run_retrieval_eval.py` (Recall@5 / MRR per mode). Fixture set (`retrieval_baseline.json`, 10 queries): vector `0.950 / 1.000`, keyword `1.000 / 1.000`, hybrid `1.000 / 1.000`, hybrid+rerank `0.950 / 1.000`. Live KB (`3,835` cards across HN/YC/GitHub, 7 judged queries with live matches): vector `0.612 / 0.719` (`nDCG@10 0.635`), keyword `0.602 / 0.675` (`nDCG@10 0.591`), hybrid `0.669 / 0.929` (`nDCG@10 0.792`), hybrid+rerank `0.793 / 0.929` (`R@10 0.924`, `nDCG@10 0.844`). One database means no extra service to run and filters (source, niche, date) apply identically to both retrievers. |
| **Cost** | Uncached CPU reranking over top-30 candidates adds ~`15.6 s` per query (`hybrid` `229.8 ms` mean vs `hybrid_rerank` `15,795 ms` mean across 10 cold queries; Redis caching keyed by `index_version` serves repeated queries in `11.5–12.1 ms`). The `kb` image (`2.33 GB`) is larger because both models and CPU PyTorch are baked in at build time so pods need no internet. |
| **AI use** | Drafted with an AI assistant; options, measurements and final numbers checked by us. |
