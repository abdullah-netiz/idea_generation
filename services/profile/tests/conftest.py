import os

# Unit tests never post traces over the network.
os.environ.setdefault("TRACE_SINK", "stdout")

import pytest  # noqa: E402

from fakes import Repos  # noqa: E402
from src.services.users_service import PasswordHasher  # noqa: E402

FAST_HASHER = PasswordHasher(rounds=4)  # bcrypt minimum cost: keeps tests fast


@pytest.fixture
def repos() -> Repos:
    return Repos()


@pytest.fixture
def hasher() -> PasswordHasher:
    return FAST_HASHER
