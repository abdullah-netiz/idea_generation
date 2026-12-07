"""Apply database migrations: `python -m src.migrate` (same as `alembic upgrade head`).

Kubernetes runs this as the `profile-migrate` Job before the Deployment rolls out:
    command: ["alembic", "-c", "/app/alembic.ini", "upgrade", "head"]
"""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def main(revision: str = "head") -> None:
    command.upgrade(Config(str(INI)), revision)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "head")
