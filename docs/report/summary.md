# Summary & Changes from the Architecture

**Idea Generator with Go / No-Go** helps a student developer find and check project ideas against real evidence. Scouts collect posts and products through official APIs into a knowledge base (KB); six rubric scorers rate an idea with cited evidence; a deterministic engine turns the scores into GO / PIVOT / NO-GO / INSUFFICIENT EVIDENCE with gates, a stability check and what-if changes; a Critic checks every claim against real KB cards. Everything runs as 14 services and 3 jobs on a local `kind` cluster, built and deployed by Jenkins.

**Where it stands (2026-12-10):** KB of `13,661` cards from Hacker News, dev.to, Product Hunt, GitHub and the YC index; fine-tuned scorer `v2b` (Qwen2.5-1.5B QLoRA, `MAE 1.179` vs `1.786` for v1); 40-idea evaluation accuracy `0.275` with `0/12` false GOs and `0/240` scorer failures; all acceptance rows pass live; Jenkins builds with unit tests (`21/21` suites) green. Full section texts with every run: `docs/report/details/`.

| Area | Planned | What we built, and why |
|---|---|---|
| Local cluster | `minikube` | `kind` + Calico + ingress-nginx: lower memory use and NetworkPolicy enforcement on a laptop |
| Hosted LLM | Groq free tier | Local Ollama `qwen2.5:7b-instruct` on the laptop GPU, reached through M5 like any provider: the Groq key was rejected (`401`) and free-tier limits had cost `171/240` scores. Priced at Groq's rate so budget gates still work; real spend `0` |
| Scorer serving | llama.cpp CPU sidecar | Same GGUF served by Ollama on the GPU: p50 `463 ms` per score instead of `4.7 s`; a 40-idea run takes ~5 min instead of ~30 |
| Scorer model | `model-v1` | `v2b` (rebalanced data, loss on the answer only), release `model-v2` |
| Sources | Reddit, Product Hunt, HN, GitHub | dev.to added (keyless API); Product Hunt via its GraphQL API (M5 gained a GraphQL `POST` mode); Reddit coded against the official Data API but not run (no credentials) |
| Clustering | HDBSCAN | Falls back to K-Means: HDBSCAN labels most of these embeddings as noise (80–100%) |
| Keyword search | `websearch_to_tsquery` (AND) | Stemmed OR query: AND returned `0` hits on natural multi-word queries |
| Validation agents | four scorers | six, one per dimension, because the verdict needs six scores and no listed scorer covers Learning (ADR-005) |
| Thresholds | `70 / 50 / 1.5` | `75 / 55 / 1.5` (`w4`) from CV tuning on a run without scorer failures; an earlier tuning (`w2`) was withdrawn because all candidates tied on a run of timeouts (ADR-005) |
| Evaluation gate | accuracy, false GO | also fails a run with more than 10% scorer failures |
| Caching | key by profile id + version | key also holds a fingerprint of the profile's contents: the evaluation reused one profile id, so one idea got another profile's verdict |
| Async resume | blocking `/answer`, `/approve` | background tasks, so long scoring never hits the gateway timeout |
