import os

# Unit tests never post traces over the network.
os.environ.setdefault("TRACE_SINK", "stdout")

import math  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from src.features import (  # noqa: E402
    CardCandidate,
    ComplaintCandidate,
    GapCandidate,
    NicheTrend,
    cosine_similarities,
)

DIM = 16


def plane_vector(sim: float) -> np.ndarray:
    """Unit vector whose cosine similarity to e0 is exactly `sim`."""
    v = np.zeros(DIM)
    v[0] = sim
    v[1] = math.sqrt(max(0.0, 1.0 - sim * sim))
    return v


IDEA = plane_vector(1.0)

# (card_id, name, source, stage, funding_usd, niche, similarity to the idea)
CARDS = [
    ("card_01", "TaskPilot", "producthunt", "seed", 2_000_000, "niche_n1", 0.95),
    ("card_02", "PlanHub", "github", "launched", None, "niche_n1", 0.90),
    ("card_03", "StudyFlow", "yc", "series_a", 10_000_000, "niche_n1", 0.85),
    ("card_04", "Idea only", "hackernews", "idea", 0, "niche_n1", 0.88),
    ("card_05", "Calendr", "reddit", "launched", 0, "niche_n2", 0.81),
    ("card_06", "Notely", "hackernews", "launched", None, "niche_n2", 0.75),
    ("card_07", "Todoist clone", "github", "launched", None, "niche_n1", 0.70),
    ("card_08", "Focus app", "reddit", "unknown", None, "niche_n1", 0.65),
    ("card_09", "Habitz", "producthunt", "launched", 500_000, "niche_n2", 0.60),
    ("card_10", "Remind", "hackernews", "unknown", None, "niche_n1", 0.55),
] + [
    (
        f"card_{11 + i:02d}",
        f"Other {i}",
        ["github", "hackernews", "reddit"][i % 3],
        "launched",
        None,
        "niche_n3",
        round(0.49 - 0.05 * i, 2),
    )
    for i in range(20)
]

# (chunk_id, card_id, text, similarity)
COMPLAINTS = [
    ("card_04#c1", "card_04", "I wish there was a simple planner for students", 0.90),
    ("card_06#c1", "card_06", "This app is so slow and buggy", 0.70),
    ("card_08#c1", "card_08", "There's no way to sync tasks with my uni timetable", 0.60),
    ("card_10#c1", "card_10", "Pricing is too high for students", 0.56),
    ("card_12#c1", "card_12", "please add dark mode", 0.50),
    ("card_13#c1", "card_13", "I need a better calendar", 0.20),
]

TRENDS = {
    "niche_n1": NicheTrend("niche_n1", 0.25, "rising"),
    "niche_n2": NicheTrend("niche_n2", -0.2, "saturated"),
    "niche_n3": NicheTrend("niche_n3", 0.0, "flat"),
}

# (gap_id, niche, similarity)
GAPS = [("gap_a", "niche_n1", 0.70), ("gap_b", "niche_n1", 0.40), ("gap_c", "niche_n2", 0.90)]


@dataclass
class Fixture:
    idea: np.ndarray
    cards: list[CardCandidate]
    complaints: list[ComplaintCandidate]
    trends: dict[str, NicheTrend]
    gaps: list[GapCandidate]


def build_fixture() -> Fixture:
    """30 cards and 6 complaints; similarities come from real vectors via cosine_similarities."""
    card_m = np.vstack([plane_vector(c[6]) for c in CARDS])
    card_sims = cosine_similarities(IDEA, card_m)
    cards = [
        CardCandidate(
            cid, name, f"https://example.com/{cid}", src, stage, fund, niche, float(card_sims[i])
        )
        for i, (cid, name, src, stage, fund, niche, _) in enumerate(CARDS)
    ]
    comp_m = np.vstack([plane_vector(c[3]) for c in COMPLAINTS])
    comp_sims = cosine_similarities(IDEA, comp_m)
    complaints = [
        ComplaintCandidate(ch, card, txt, float(comp_sims[i]))
        for i, (ch, card, txt, _) in enumerate(COMPLAINTS)
    ]
    gaps = [GapCandidate(g, n, s) for g, n, s in GAPS]
    return Fixture(IDEA, cards, complaints, dict(TRENDS), gaps)


@pytest.fixture
def kb_fixture() -> Fixture:
    return build_fixture()
