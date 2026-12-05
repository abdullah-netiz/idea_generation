# ADR-002: A deterministic verdict engine with a sensitivity check

| Field | Content |
|-------|---------|
| **Status** | Accepted |
| **Author** | Member A |
| **Context** | The verdict (GO / PIVOT / NO-GO / INSUFFICIENT EVIDENCE) must be explainable, repeatable and testable. LLM judges drift, and close weighted totals flip under small weight changes. |
| **Options** | (1) ask an LLM for the verdict, (2) LLM produces scores and the LLM also aggregates them, (3) LLMs only produce evidence-backed dimension scores; plain code (M11) applies gates, weights, thresholds and confidence, then a sensitivity check. |
| **Decision** | (3). M11 is pure Python with no I/O inside the engine; rules live in `config/verdict.yaml` (a ConfigMap). Order: evidence → feasibility → risk → duplicate gates, weighted score (Σ w·s / 5), confidence (0.7·mean conf + 0.3·min(1, sources/5)), thresholds, then 14 sensitivity runs (each weight ±20 %, least-confident score ±1) → STABLE or BORDERLINE, then the smallest change that makes it GO. |
| **Why** | Same input → same output (property-tested). Every gate, threshold edge, sensitivity run and what-if is unit-tested, including the worked example from the project brief (70.5 GO → BORDERLINE because a −20 % feasibility weight gives ≈69.87). Tuning only edits YAML, versioned as `weights_version` and recorded on every verdict. |
| **Cost** | We must define and defend our own formula and weights; tuning needs a labelled set. |
| **AI use** | Drafted with an AI assistant; formula, tests and edge cases checked by us against the project brief. |
