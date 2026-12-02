"""Clustering and c-TF-IDF naming on toy data (no DB)."""

import numpy as np

from src.cluster import choose_k, cluster_embeddings, ctfidf_top_terms, niche_ids, niche_name


def blobs(n_blobs: int, per_blob: int, dim: int = 16, noise: float = 0.02, seed: int = 0):
    rng = np.random.default_rng(seed)
    xs, ys = [], []
    for b in range(n_blobs):
        center = np.zeros(dim)
        center[b] = 1.0
        xs.append(center + noise * rng.standard_normal((per_blob, dim)))
        ys += [b] * per_blob
    return np.vstack(xs), np.array(ys)


def test_ctfidf_names_clusters_by_distinctive_terms():
    docs = [
        "cat cat cat dog kitten",
        "car car car engine wheel",
    ]
    terms = ctfidf_top_terms(docs, top_n=3)
    assert terms[0][0] == "cat"
    assert terms[1][0] == "car"
    assert "car" not in terms[0] and "cat" not in terms[1]


def test_ctfidf_drops_stop_words_and_shared_terms_rank_lower():
    docs = [
        "the students planner app planner exams planner",
        "the students budget app budget money budget",
    ]
    terms = ctfidf_top_terms(docs, top_n=4)
    assert "the" not in terms[0] + terms[1]
    assert terms[0][0] == "planner"
    assert terms[1][0] == "budget"
    # "students"/"app" appear in both clusters: ranked after the distinctive terms
    assert terms[0].index("planner") < terms[0].index("students")


def test_ctfidf_empty_vocabulary():
    assert ctfidf_top_terms(["the and of", "is a"]) == [[], []]
    assert ctfidf_top_terms([]) == []


def test_niche_names_and_ids():
    assert niche_name(["planner", "exam", "study", "notes"]) == "planner / exam / study"
    assert niche_name([]) == "misc"
    ids = niche_ids([["a", "b"], ["a", "b"], ["c"]])
    assert len(set(ids)) == 3
    assert all(i.startswith("niche_") and len(i) == 14 for i in ids)
    assert niche_ids([["a", "b"]]) == niche_ids([["a", "b"]])


def test_hdbscan_finds_separated_blobs():
    x, y = blobs(3, 25)
    labels, method = cluster_embeddings(x)
    assert method == "hdbscan"
    found = set(labels.tolist()) - {-1}
    assert len(found) == 3
    assert np.mean(labels == -1) <= 0.4
    for b in range(3):  # every blob maps to one cluster
        lab = set(labels[(y == b) & (labels != -1)].tolist())
        assert len(lab) == 1


def test_kmeans_fallback_when_too_noisy():
    x, _ = blobs(4, 20)
    labels, method = cluster_embeddings(x, max_noise=-1.0)  # force the fallback
    assert method == "kmeans"
    assert -1 not in labels.tolist()
    assert len(labels) == 80
    assert 8 <= len(set(labels.tolist())) <= 40


def test_choose_k_by_silhouette():
    x, _ = blobs(4, 20)
    k, labels = choose_k(x, 2, 6)
    assert k == 4
    assert len(set(labels.tolist())) == 4


def test_tiny_inputs():
    labels, method = cluster_embeddings(np.zeros((0, 4)))
    assert method == "none" and labels.size == 0
    labels, method = cluster_embeddings(np.eye(2))
    assert method == "single" and labels.tolist() == [0, 0]
