# ADR-001: Hybrid search with reranking for the knowledge base

| Field | Content |
|-------|---------|
| **Status** | Accepted |
| **Author** | Member A |
| **Context** | Every score and claim must cite evidence ids from M6. Idea text mixes exact product names ("Notion", "Zapier"), which embeddings handle poorly, with paraphrased problems ("exporting is painfully slow"), which keyword search misses. |
| **Options** | (1) vector only (pgvector), (2) keyword only (Postgres full-text `tsvector`), (3) hybrid: vector + keyword fused with Reciprocal Rank Fusion, then a cross-encoder reranker. |
| **Decision** | (3) Hybrid with reranking, in one Postgres instance (`pgvector` + generated `tsvector` column): top-50 from each retriever → RRF (k = 60) → `cross-encoder/ms-marco-MiniLM-L-6-v2` reranks the top 30. Embeddings: `BAAI/bge-small-en-v1.5` (384-d, CPU). |
| **Why** | Measured with `eval/retrieval/run_retrieval_eval.py` (Recall@5 / MRR per mode). Fixture set: vector `<fill>`, keyword `<fill>`, hybrid `<fill>`, hybrid+rerank `<fill>`. Live KB: `<fill>`. One database means no extra service to run and filters (source, niche, date) apply identically to both retrievers. |
| **Cost** | Reranking adds about `<fill>` ms per query on CPU. The kb image is larger because both models are baked in at build time so pods need no internet. |
| **AI use** | Drafted with an AI assistant; options, measurements and final numbers checked by us. |
