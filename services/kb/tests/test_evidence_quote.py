"""/evidence quotes: with a query, the quote is the part of the chunk that matches it.

The critic checks a claim against /evidence/{id}. Without the query it saw whichever sentences
fitted best in 300 characters, not the part the claim came from (live, 2026-12-10: a Skeptic
objection about Shire's staff scheduling was judged against Shire's camera sentences and
rejected).
"""

from kb_fakes import _card, card_id
from src.repo import InMemoryRepo

URL = "https://shire.example.com"
LONG_TEXT = (
    "Shire is building the operating system for self-driving restaurants. "
    "It connects to the cameras a restaurant already has to see what is happening in real time. "
    "Owners get a live view of the dining room and the kitchen on one screen. "
    "Shire is also the POS, with agents that handle scheduling staff, managing inventory and "
    "ordering supplies for each shift."
)


def _repo() -> InMemoryRepo:
    card = _card(
        URL, "Shire", "Restaurant operating system", "yc", ["restaurants"], "2026-11-01", LONG_TEXT
    )
    return InMemoryRepo([card], index_version="v-test")


async def test_evidence_quote_follows_query() -> None:
    repo = _repo()
    eid = f"{card_id(URL)}#c0"
    staff = await repo.get_evidence(eid, "Shire already does staff scheduling and inventory")
    cams = await repo.get_evidence(eid, "restaurant cameras dining room live view")
    assert staff is not None and cams is not None
    assert "scheduling staff" in staff.quote
    assert "cameras" in cams.quote and "scheduling staff" not in cams.quote
    assert len(staff.quote) <= 300 and len(cams.quote) <= 300


async def test_evidence_without_query_is_unchanged() -> None:
    repo = _repo()
    eid = f"{card_id(URL)}#c0"
    a, b = await repo.get_evidence(eid), await repo.get_evidence(eid, "")
    assert a is not None and b is not None and a.quote == b.quote
